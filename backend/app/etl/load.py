from ..entities import repo as erepo
from ..entities.repo import Entity
from ..lookups.repo import materialize_lookup_map, unmapped_count, unrefreshed_types
from ..projects import repo as prepo
from ..sqlserver import connect, quote_ident, run_script
from . import runs
from .schema import ensure_etl_schema

LOAD_TEMPLATE = """-- Entity: {entity}  |  Staging: etl.{staging}  |  Target: {target}
-- Migration Studio runs this whole script in ONE transaction.
-- @run_id and @project_id come from SESSION_CONTEXT, set by the tool.
DECLARE @run_id int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

-- 1) Reject invalid staging rows (one INSERT per rule)
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'{entity}', CAST(s._stg_row_id AS nvarchar(100)), N'<reason>'
FROM etl.{staging} s
WHERE 1 = 0; -- replace with a validation rule

-- 2) Insert or MERGE rows that were not rejected in this run
--    (match on LegacyCode so re-runs are idempotent; translate codes via etl.lookup_map)

-- 3) Record rows affected for the primary target (immediately after step 2)
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'{entity}', N'{target}', @@ROWCOUNT);
"""


class UnmappedLookups(Exception):
    """The load gate: lookup types never refreshed, or (unless allowed) values still unmapped."""

    def __init__(self, count: int, unrefreshed: list[str] | None = None):
        self.count = count
        self.unrefreshed = list(unrefreshed or [])
        if self.unrefreshed:
            msg = (f"lookup values haven't been collected for: {', '.join(self.unrefreshed)}; "
                   "refresh them on the Lookups step before loading")
        else:
            msg = (f"{count} lookup value(s) are still unmapped; map or ignore them, "
                   "or load with allow_unmapped=true")
        super().__init__(msg)


class LoadError(Exception):
    pass


def render_load_template(entity: Entity) -> str:
    return LOAD_TEMPLATE.format(entity=entity.name, staging=entity.staging_table,
                                target=entity.target_table)


def _norm_table(name: str | None) -> str:
    n = (name or "").strip().replace("[", "").replace("]", "").lower()
    return n[4:] if n.startswith("dbo.") else n


def _staging_count(cur, staging: str) -> int | None:
    qualified = f"etl.{quote_ident(staging)}"
    if cur.execute("SELECT OBJECT_ID(?, N'U')", qualified).fetchone()[0] is None:
        return None
    return int(cur.execute(f"SELECT COUNT(*) FROM {qualified}").fetchone()[0])


def _check_lookups(studio, project_id: int, allow_unmapped: bool) -> None:
    """Never-refreshed lookup types always block; unmapped values block unless allowed."""
    unrefreshed = unrefreshed_types(studio, project_id)
    n = unmapped_count(studio, project_id)
    if unrefreshed or (n > 0 and not allow_unmapped):
        raise UnmappedLookups(n, unrefreshed)


def _run_load(studio, e: Entity, run_id: int) -> tuple[int, int, int]:
    """Run the load script in one transaction and return (staged, loaded, rejected).

    On failure the exception is re-raised; script errors carry the staging count as `_failed_staged`.
    """
    if not (e.load_sql or "").strip():
        raise LoadError("entity has no load SQL")
    dest = prepo.get_conn_info(studio, e.project_id, "destination")
    if dest is None:
        raise LoadError("no destination connection configured for this project")
    ensure_etl_schema(dest)
    materialize_lookup_map(studio, e.project_id)
    conn = connect(dest, autocommit=False)
    try:
        cur = conn.cursor()
        staged = _staging_count(cur, e.staging_table)
        conn.commit()
        if staged is None:
            raise LoadError(f"staging table etl.{e.staging_table} not found — run extraction first")
        try:
            cur.execute("SET XACT_ABORT ON")
            cur.execute("EXEC sp_set_session_context @key=N'run_id', @value=?", int(run_id))
            cur.execute("EXEC sp_set_session_context @key=N'project_id', @value=?", int(e.project_id))
            run_script(conn, e.load_sql)
            # The tool owns the transaction; commit every open level (user may have nested BEGIN TRAN).
            cur.execute("WHILE @@TRANCOUNT > 0 COMMIT TRAN")
            conn.commit()
        except Exception as ex:
            try:
                conn.cursor().execute("IF @@TRANCOUNT > 0 ROLLBACK TRAN")
            except Exception:
                pass
            try:
                conn.rollback()
            except Exception:
                pass
            try:
                ex._failed_staged = _staging_count(conn.cursor(), e.staging_table)
                conn.rollback()
            except Exception:
                ex._failed_staged = staged
            raise
        cur = conn.cursor()
        staged = _staging_count(cur, e.staging_table) or 0
        logs = cur.execute(
            "SELECT target_table, rows_affected FROM etl.run_log WHERE run_id=? AND project_id=?",
            run_id, e.project_id).fetchall()
        target = _norm_table(e.target_table)
        loaded = sum(int(r[1] or 0) for r in logs if _norm_table(r[0]) == target)
        rejected = int(cur.execute(
            "SELECT COUNT(*) FROM etl.rejects WHERE run_id=? AND project_id=?",
            run_id, e.project_id).fetchone()[0])
        conn.rollback()
        return staged, loaded, rejected
    finally:
        conn.close()


def _load(studio, e: Entity) -> runs.Run:
    run_id = runs.start_run(studio, e.project_id, e.id, "load")
    try:
        staged, loaded, rejected = _run_load(studio, e, run_id)
        runs.finish_run(studio, run_id, "succeeded", rows_staged=staged, rows_loaded=loaded,
                        rows_rejected=rejected)
    except Exception as ex:
        try:
            studio.rollback()
        except Exception:
            pass
        runs.finish_run(studio, run_id, "failed", rows_staged=getattr(ex, "_failed_staged", None),
                        rows_loaded=0, rows_rejected=0, error_text=str(ex) or ex.__class__.__name__)
    return runs.get_run(studio, run_id)


def load_entity(studio, entity_id: int, allow_unmapped: bool = False) -> runs.Run:
    e = erepo.get_entity(studio, entity_id)
    _check_lookups(studio, e.project_id, allow_unmapped)
    return _load(studio, e)


def load_all(studio, project_id: int, allow_unmapped: bool = False) -> list[runs.Run]:
    entities = erepo.list_entities(studio, project_id)
    _check_lookups(studio, project_id, allow_unmapped)
    out: list[runs.Run] = []
    for e in entities:
        run = _load(studio, e)
        out.append(run)
        if run.status != "succeeded":
            break
    return out
