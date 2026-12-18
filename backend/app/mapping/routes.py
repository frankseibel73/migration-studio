import pyodbc
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from ..projects.routes import get_studio
from ..source.introspect import ColumnInfo, list_tables
from . import repo

router = APIRouter(prefix="/api", tags=["mapping"])


def _entity_404():
    return HTTPException(404, "entity not found")


@router.get("/entities/{eid}/mappings", response_model=list[repo.ColumnMapping])
def get_mappings(eid: int, db=Depends(get_studio)):
    try:
        return repo.get_mappings(db, eid)
    except repo.EntityNotFound:
        raise _entity_404()


@router.put("/entities/{eid}/mappings", response_model=list[repo.ColumnMapping])
def put_mappings(eid: int, body: list[repo.ColumnMappingIn], db=Depends(get_studio)):
    try:
        return repo.replace_mappings(db, eid, body)
    except repo.EntityNotFound:
        raise _entity_404()
    except repo.MappingInvalid as e:
        return JSONResponse(status_code=422, content={"detail": e.message, "index": e.index})


@router.get("/entities/{eid}/mappings/scaffold", response_model=list[repo.ColumnMappingIn])
def scaffold(eid: int, db=Depends(get_studio)):
    try:
        return repo.scaffold_mappings(db, eid)
    except repo.EntityNotFound:
        raise _entity_404()
    except repo.NoTargetTable:
        raise HTTPException(409, "entity has no target table configured")
    except repo.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except repo.SqlError as e:
        raise HTTPException(400, str(e))


@router.get("/projects/{project_id}/destination/tables")
def destination_tables(project_id: int, db=Depends(get_studio)):
    try:
        info = repo.dest_info(db, project_id)
        return [t for t in list_tables(info) if t.schema != "etl"]
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    except repo.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except pyodbc.Error as e:
        raise HTTPException(400, str(e))


@router.get("/projects/{project_id}/destination/tables/{table}/columns", response_model=list[ColumnInfo])
def destination_columns(project_id: int, table: str, db=Depends(get_studio)):
    try:
        info = repo.dest_info(db, project_id)
        return repo.list_target_columns(info, table)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    except repo.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except repo.SqlError as e:
        raise HTTPException(400, str(e))
