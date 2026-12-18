from ..entities import repo as erepo
from ..projects import repo as prepo
from ..source.csvfiles import load_csv_file
from ..sqlserver import connect, sanitize_column_name
from . import runs
from .landing import land_rows, sql_type_for
from .schema import ensure_etl_schema


def _extract(studio, e) -> int:
    dest = prepo.get_conn_info(studio, e.project_id, "destination")
    if dest is None:
        raise ValueError("no destination connection configured for this project")
    taken = {"_stg_row_id"}
    if e.source_kind == "csv":
        if e.csv_file_id is None:
            raise ValueError("csv entity has no csv file selected")
        data = load_csv_file(studio, e.csv_file_id)
        cols = [(sanitize_column_name(c, taken), "NVARCHAR(4000)") for c in data.columns]
        ensure_etl_schema(dest)
        return land_rows(dest, e.staging_table, cols, data.rows)
    if not (e.extract_sql or "").strip():
        raise ValueError("entity has no extract SQL")
    src = prepo.get_conn_info(studio, e.project_id, "source")
    if src is None:
        raise ValueError("no source connection configured for this project")
    sconn = connect(src)
    try:
        cur = sconn.cursor()
        cur.execute(e.extract_sql)
        if cur.description is None:
            raise ValueError("extract SQL did not return a result set")
        cols = [(sanitize_column_name(d[0], taken), sql_type_for(d[1], d[3], d[4], d[5]))
                for d in cur.description]
        rows = cur.fetchall()
    finally:
        sconn.close()
    ensure_etl_schema(dest)
    return land_rows(dest, e.staging_table, cols, rows)


def extract_entity(studio, entity_id: int) -> runs.Run:
    e = erepo.get_entity(studio, entity_id)
    run_id = runs.start_run(studio, e.project_id, e.id, "extract")
    try:
        n = _extract(studio, e)
        runs.finish_run(studio, run_id, "succeeded", rows_staged=n)
    except Exception as ex:
        try:
            studio.rollback()
        except Exception:
            pass
        runs.finish_run(studio, run_id, "failed", error_text=str(ex) or ex.__class__.__name__)
    return runs.get_run(studio, run_id)


def extract_all(studio, project_id: int) -> list[runs.Run]:
    return [extract_entity(studio, e.id) for e in erepo.list_entities(studio, project_id)]
