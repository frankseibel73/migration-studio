import pyodbc
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from ..entities import repo as erepo
from ..projects import repo as prepo
from ..projects.routes import get_studio
from ..sqlserver import connect, quote_ident
from . import extract, load, runs, validation

router = APIRouter(prefix="/api", tags=["etl"])


def _entity(db, eid: int):
    try:
        return erepo.get_entity(db, eid)
    except erepo.EntityNotFound:
        raise HTTPException(404, "entity not found")


@router.post("/entities/{eid}/extract")
def extract_one(eid: int, db=Depends(get_studio)):
    _entity(db, eid)
    return extract.extract_entity(db, eid)


@router.post("/projects/{project_id}/extract")
def extract_project(project_id: int, db=Depends(get_studio)):
    try:
        prepo.get_project(db, project_id)
    except prepo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    return extract.extract_all(db, project_id)


@router.get("/entities/{eid}/staging/preview")
def staging_preview(eid: int, db=Depends(get_studio)):
    e = _entity(db, eid)
    dest = prepo.get_conn_info(db, e.project_id, "destination")
    if dest is None:
        raise HTTPException(409, "no destination connection configured for this project")
    try:
        conn = connect(dest)
    except pyodbc.Error as ex:
        raise HTTPException(400, str(ex))
    try:
        cur = conn.cursor()
        if cur.execute("SELECT OBJECT_ID(?, N'U')", f"etl.{quote_ident(e.staging_table)}").fetchone()[0] is None:
            raise HTTPException(404, "not extracted yet")
        cur.execute(f"SELECT TOP (50) * FROM etl.{quote_ident(e.staging_table)} ORDER BY _stg_row_id")
        return {"columns": [d[0] for d in cur.description], "rows": [list(r) for r in cur.fetchall()]}
    finally:
        conn.close()


@router.get("/projects/{project_id}/runs")
def project_runs(project_id: int, db=Depends(get_studio)):
    try:
        prepo.get_project(db, project_id)
    except prepo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    return runs.list_runs(db, project_id)


_EXTRACT_TEMPLATE = """-- Extract query for {name}.
-- Select every source column this entity needs; staging column names are derived from the
-- result set (sanitized, unique), so alias columns here to control them.
SELECT
    -- col1 AS Col1,
    -- col2 AS Col2
    *
FROM dbo.SourceTable
-- WHERE <filter>
"""


@router.get("/entities/{eid}/template")
def template(eid: int, kind: str = Query("extract"), db=Depends(get_studio)):
    e = _entity(db, eid)
    if kind == "extract":
        return {"sql": _EXTRACT_TEMPLATE.format(name=e.name)}
    if kind == "load":
        return {"sql": load.render_load_template(e)}
    raise HTTPException(400, f"unknown template kind '{kind}'")


def _project(db, project_id: int) -> None:
    try:
        prepo.get_project(db, project_id)
    except prepo.ProjectNotFound:
        raise HTTPException(404, "project not found")


def _unmapped(ex: load.UnmappedLookups) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(ex), "unmapped_count": ex.count,
                                                      "unrefreshed_types": ex.unrefreshed})


@router.post("/entities/{eid}/load")
def load_one(eid: int, allow_unmapped: bool = False, db=Depends(get_studio)):
    _entity(db, eid)
    try:
        return load.load_entity(db, eid, allow_unmapped=allow_unmapped)
    except load.UnmappedLookups as ex:
        return _unmapped(ex)


@router.post("/projects/{project_id}/load")
def load_project(project_id: int, allow_unmapped: bool = False, db=Depends(get_studio)):
    _project(db, project_id)
    try:
        return load.load_all(db, project_id, allow_unmapped=allow_unmapped)
    except load.UnmappedLookups as ex:
        return _unmapped(ex)


@router.get("/projects/{project_id}/validation", response_model=list[validation.EntityCounts])
def project_validation(project_id: int, db=Depends(get_studio)):
    _project(db, project_id)
    return validation.validation_summary(db, project_id)


@router.get("/entities/{eid}/rejects", response_model=list[validation.Reject])
def entity_rejects(eid: int, limit: int = Query(200, ge=1, le=5000), db=Depends(get_studio)):
    e = _entity(db, eid)
    return validation.rejects_for(db, e.project_id, eid, limit=limit)
