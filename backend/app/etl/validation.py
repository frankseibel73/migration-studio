from datetime import datetime

from pydantic import BaseModel

from ..entities import repo as erepo
from ..projects import repo as prepo
from ..sqlserver import connect, quote_ident, strip_sql_terminators
from . import runs


class EntityCounts(BaseModel):
    entity_id: int
    entity: str
    source_rows: int | None
    staged: int
    loaded: int
    rejected: int
    last_extract: runs.Run | None
    last_load: runs.Run | None
    balanced: bool


class Reject(BaseModel):
    id: int
    entity: str
    staging_key: str | None
    reason: str
    at: datetime


def _latest_succeeded_load(studio, entity_id: int) -> runs.Run | None:
    r = studio.cursor().execute(
        f"SELECT TOP 1 {runs._COLS} FROM run WHERE entity_id=? AND phase='load' AND status='succeeded' "
        "ORDER BY id DESC", entity_id).fetchone()
    return runs._run(r) if r else None


def _source_rows(studio, e, src_info) -> int | None:
    if e.source_kind == "csv":
        if e.csv_file_id is None:
            return None
        r = studio.cursor().execute("SELECT row_count FROM csv_file WHERE id=?", e.csv_file_id).fetchone()
        return int(r[0]) if r else None
    if src_info is None or not (e.extract_sql or "").strip():
        return None
    try:
        conn = connect(src_info, login_timeout=5)
        try:
            return int(conn.cursor().execute(
                "SELECT COUNT(*) FROM (" + strip_sql_terminators(e.extract_sql) + "\n) q").fetchone()[0])
        finally:
            conn.close()
    except Exception:
        return None


def _staged(dest_conn, staging: str) -> int:
    if dest_conn is None:
        return 0
    try:
        cur = dest_conn.cursor()
        qualified = f"etl.{quote_ident(staging)}"
        if cur.execute("SELECT OBJECT_ID(?, N'U')", qualified).fetchone()[0] is None:
            return 0
        return int(cur.execute(f"SELECT COUNT(*) FROM {qualified}").fetchone()[0])
    except Exception:
        return 0


def _dest_conn(studio, project_id: int):
    info = prepo.get_conn_info(studio, project_id, "destination")
    if info is None:
        return None
    try:
        return connect(info, autocommit=True)
    except Exception:
        return None


def validation_summary(studio, project_id: int, with_source_rows: bool = True) -> list[EntityCounts]:
    entities = erepo.list_entities(studio, project_id)
    src = prepo.get_conn_info(studio, project_id, "source")
    dest = _dest_conn(studio, project_id)
    out: list[EntityCounts] = []
    try:
        for e in entities:
            ok = _latest_succeeded_load(studio, e.id)
            # The load run's rows_staged is the reconciliation snapshot taken at load time, so
            # the result stays stable after cleanup truncates/drops the staging tables.
            staged = ok.rows_staged if ok is not None and ok.rows_staged is not None \
                else _staged(dest, e.staging_table)
            last_load = runs.latest_run(studio, e.id, "load")
            loaded = (ok.rows_loaded or 0) if ok else 0
            rejected = (ok.rows_rejected or 0) if ok else 0
            balanced = (last_load is not None and last_load.status == "succeeded"
                        and staged == loaded + rejected)
            out.append(EntityCounts(
                entity_id=e.id, entity=e.name,
                source_rows=_source_rows(studio, e, src) if with_source_rows else None,
                staged=staged, loaded=loaded, rejected=rejected,
                last_extract=runs.latest_run(studio, e.id, "extract"), last_load=last_load,
                balanced=balanced))
    finally:
        if dest is not None:
            dest.close()
    return out


def _has_rejects_table(cur) -> bool:
    return cur.execute("SELECT OBJECT_ID(N'etl.rejects', N'U')").fetchone()[0] is not None


def rejects_for(studio, project_id: int, entity_id: int, limit: int = 200) -> list[Reject]:
    last = runs.latest_run(studio, entity_id, "load")
    if last is None:
        return []
    dest = _dest_conn(studio, project_id)
    if dest is None:
        return []
    try:
        cur = dest.cursor()
        if not _has_rejects_table(cur):
            return []
        rows = cur.execute(
            "SELECT TOP (?) id, entity, staging_key, reason, at FROM etl.rejects "
            "WHERE project_id=? AND run_id=? ORDER BY id", int(limit), project_id, last.id).fetchall()
    finally:
        dest.close()
    return [Reject(id=r[0], entity=r[1], staging_key=r[2], reason=r[3], at=r[4]) for r in rows]


def reject_reasons(studio, project_id: int) -> list[tuple[str, str, int]]:
    by_run: dict[int, str] = {}
    for e in erepo.list_entities(studio, project_id):
        last = runs.latest_run(studio, e.id, "load")
        if last is not None:
            by_run[last.id] = e.name
    if not by_run:
        return []
    dest = _dest_conn(studio, project_id)
    if dest is None:
        return []
    try:
        cur = dest.cursor()
        if not _has_rejects_table(cur):
            return []
        ids = list(by_run)
        marks = ",".join("?" for _ in ids)
        rows = cur.execute(
            f"SELECT run_id, reason, COUNT(*) FROM etl.rejects WHERE project_id=? AND run_id IN ({marks}) "
            "GROUP BY run_id, reason", project_id, *ids).fetchall()
    finally:
        dest.close()
    out = [(by_run[r[0]], r[1], int(r[2])) for r in rows]
    out.sort(key=lambda t: (-t[2], t[0], t[1]))
    return out
