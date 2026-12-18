import pyodbc
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile

from ..projects import repo
from ..projects.routes import get_studio
from . import csvfiles, introspect

router = APIRouter(prefix="/api", tags=["source"])


class PreviewQuery(BaseModel):
    sql: str


def _source_info(db, project_id: int):
    try:
        repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    info = repo.get_conn_info(db, project_id, "source")
    if info is None:
        raise HTTPException(409, "no source connection configured for this project")
    return info


def _sql_error(e: Exception) -> HTTPException:
    return HTTPException(400, str(e) or e.__class__.__name__)


@router.get("/projects/{project_id}/source/tables")
def list_tables(project_id: int, db=Depends(get_studio)):
    info = _source_info(db, project_id)
    try:
        return introspect.list_tables(info)
    except pyodbc.Error as e:
        raise _sql_error(e)


@router.get("/projects/{project_id}/source/tables/{schema}/{table}/preview")
def preview_table(project_id: int, schema: str, table: str, limit: int = Query(50, ge=1, le=1000),
                  db=Depends(get_studio)):
    info = _source_info(db, project_id)
    try:
        return introspect.preview_table(info, schema, table, limit)
    except pyodbc.Error as e:
        raise _sql_error(e)


@router.post("/projects/{project_id}/source/preview")
def preview_sql(project_id: int, body: PreviewQuery, db=Depends(get_studio)):
    info = _source_info(db, project_id)
    try:
        return introspect.preview_query(info, body.sql)
    except pyodbc.Error as e:
        raise _sql_error(e)


@router.post("/projects/{project_id}/csv", status_code=201, response_model=csvfiles.CsvFileRecord)
async def upload_csv(project_id: int, file: UploadFile, db=Depends(get_studio)):
    try:
        repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    data = await file.read()
    try:
        return csvfiles.save_upload(db, project_id, file.filename or "upload.csv", data)
    except csvfiles.CsvError as e:
        raise HTTPException(400, str(e))


@router.get("/projects/{project_id}/csv", response_model=list[csvfiles.CsvFileRecord])
def list_csv(project_id: int, db=Depends(get_studio)):
    try:
        repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    return csvfiles.list_csv_files(db, project_id)


@router.get("/csv/{file_id}/preview")
def preview_csv(file_id: int, limit: int = Query(50, ge=1, le=1000), db=Depends(get_studio)):
    try:
        rec = csvfiles.get_csv_file(db, file_id)
        data = csvfiles.load_csv_file(db, file_id)
    except (csvfiles.CsvFileNotFound, FileNotFoundError):
        raise HTTPException(404, "csv file not found")
    return introspect.Preview(columns=rec.columns, rows=data.rows[:limit])


@router.delete("/csv/{file_id}", status_code=204)
def delete_csv(file_id: int, db=Depends(get_studio)):
    try:
        csvfiles.delete_csv_file(db, file_id)
    except csvfiles.CsvFileNotFound:
        raise HTTPException(404, "csv file not found")
    except csvfiles.CsvFileInUse:
        raise HTTPException(409, "csv file is used by an entity")
    return Response(status_code=204)
