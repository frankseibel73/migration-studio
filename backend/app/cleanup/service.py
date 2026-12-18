from typing import Literal

from pydantic import BaseModel

from ..entities import repo as erepo
from ..projects import repo as prepo
from ..sqlserver import connect, quote_ident

FIXED_TABLES = ("lookup_map", "rejects", "run_log")


class ConfirmationMismatch(Exception):
    pass


class NoDestination(Exception):
    pass


class CleanupResult(BaseModel):
    truncated: list[str]
    dropped: list[str]
    schema_dropped: bool
    schema_kept_reason: str | None = None


def _exists(cur, table: str) -> bool:
    return cur.execute("SELECT OBJECT_ID(?, N'U')", f"etl.{quote_ident(table)}").fetchone()[0] is not None


def _project_name(studio, project_id: int) -> str | None:
    r = studio.cursor().execute("SELECT name FROM project WHERE id=?", project_id).fetchone()
    return r[0] if r else None


def _kept_reason(studio, cur, project_id: int) -> str | None:
    """None if nothing else lives in the etl schema; otherwise why it must stay."""
    others = [r[0] for r in cur.execute(
        "SELECT name FROM sys.tables WHERE schema_id = SCHEMA_ID(N'etl')").fetchall()
        if r[0].lower() not in FIXED_TABLES]
    owners: list[str] = []
    for t in others:
        r = studio.cursor().execute(
            "SELECT TOP 1 p.name FROM entity e JOIN project p ON p.id = e.project_id "
            "WHERE e.project_id <> ? AND LOWER(e.staging_table) = LOWER(?)", project_id, t).fetchone()
        if r:
            owners.append(r[0])
    pids: set[int] = set()
    for t in FIXED_TABLES:
        if _exists(cur, t):
            pids.update(int(r[0]) for r in cur.execute(
                f"SELECT DISTINCT project_id FROM etl.{quote_ident(t)}").fetchall())
    for pid in sorted(pids):
        name = _project_name(studio, pid)
        if name:
            owners.append(name)
        else:
            # rows left behind by a project that no longer exists in the studio: remove them
            for t in FIXED_TABLES:
                if _exists(cur, t):
                    cur.execute(f"DELETE FROM etl.{quote_ident(t)} WHERE project_id=?", pid)
    pids = {pid for pid in pids if _project_name(studio, pid)}
    if owners:
        return f"etl schema still used by project '{owners[0]}'"
    if others or pids:
        return "etl schema still contains other objects"
    return None


def cleanup_project(studio, project_id: int, mode: Literal["truncate", "drop"], confirm: str) -> CleanupResult:
    info = prepo.get_conn_info(studio, project_id, "destination")
    if info is None:
        raise NoDestination(project_id)
    if confirm != info.database:
        raise ConfirmationMismatch("confirmation does not match destination database name")
    if mode not in ("truncate", "drop"):
        raise ValueError(f"unknown mode {mode!r}")
    staging = [e.staging_table for e in erepo.list_entities(studio, project_id)]
    truncated: list[str] = []
    dropped: list[str] = []
    schema_dropped = False
    reason: str | None = None
    conn = connect(info)
    try:
        cur = conn.cursor()
        for t in staging:
            if not _exists(cur, t):
                continue
            if mode == "truncate":
                cur.execute(f"TRUNCATE TABLE etl.{quote_ident(t)}")
                truncated.append(t)
            else:
                cur.execute(f"DROP TABLE etl.{quote_ident(t)}")
                dropped.append(t)
        for t in FIXED_TABLES:
            if _exists(cur, t):
                cur.execute(f"DELETE FROM etl.{quote_ident(t)} WHERE project_id=?", project_id)
        if mode == "drop" and cur.execute("SELECT SCHEMA_ID(N'etl')").fetchone()[0] is not None:
            reason = _kept_reason(studio, cur, project_id)
            if reason is None:
                for t in FIXED_TABLES:
                    if _exists(cur, t):
                        cur.execute(f"DROP TABLE etl.{quote_ident(t)}")
                cur.execute("DROP SCHEMA etl")
                schema_dropped = True
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    prepo.log_event(studio, project_id, "cleanup", {
        "mode": mode, "truncated": truncated, "dropped": dropped, "schema_dropped": schema_dropped})
    return CleanupResult(truncated=truncated, dropped=dropped, schema_dropped=schema_dropped,
                         schema_kept_reason=reason)
