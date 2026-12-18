from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, Response

from ..models import ConnectionIn, ProjectDetail, ProjectIn, ProjectSummary, TestResult
from ..sqlserver import connect
from ..studio import studio_conn
from . import repo

router = APIRouter(prefix="/api/projects", tags=["projects"])


def get_studio() -> Iterator:
    conn = studio_conn()
    try:
        yield conn
    finally:
        conn.close()


def _role(role: str) -> str:
    if role not in repo.ROLES:
        raise HTTPException(404, f"unknown connection role '{role}'")
    return role


@router.get("", response_model=list[ProjectSummary])
def list_projects(db=Depends(get_studio)):
    return repo.list_projects(db)


@router.post("", status_code=201)
def create_project(body: ProjectIn, db=Depends(get_studio)):
    try:
        return {"id": repo.create_project(db, body.name, body.description)}
    except repo.DuplicateProject:
        raise HTTPException(409, f"project '{body.name}' already exists")


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(project_id: int, db=Depends(get_studio)):
    try:
        return repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")


@router.put("/{project_id}", response_model=ProjectDetail)
def update_project(project_id: int, body: ProjectIn, db=Depends(get_studio)):
    try:
        repo.update_project(db, project_id, body.name, body.description)
        return repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    except repo.DuplicateProject:
        raise HTTPException(409, f"project '{body.name}' already exists")


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: int, db=Depends(get_studio)):
    try:
        repo.delete_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    return Response(status_code=204)


@router.put("/{project_id}/connections/{role}", response_model=ProjectDetail)
def put_connection(project_id: int, role: str, body: ConnectionIn, db=Depends(get_studio)):
    from ..entities import repo as erepo

    _role(role)
    try:
        if role == "destination":
            erepo.check_destination_change(db, project_id, body.server, body.port, body.database_name)
        repo.set_connection(db, project_id, role, body)
        return repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    except erepo.StagingConflict as e:
        raise HTTPException(409, f"{e}; choose another destination or rename the entity first")


@router.post("/{project_id}/connections/{role}/test", response_model=TestResult)
def test_connection(project_id: int, role: str, db=Depends(get_studio)):
    _role(role)
    try:
        repo.get_project(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    try:
        info = repo.get_conn_info(db, project_id, role)
    except Exception as e:  # undecryptable etc.
        return TestResult(ok=False, message=f"could not read stored connection: {e}")
    if info is None:
        return TestResult(ok=False, message=f"no {role} connection configured")
    try:
        c = connect(info)
        try:
            c.cursor().execute("SELECT 1").fetchone()
        finally:
            c.close()
    except Exception as e:
        return TestResult(ok=False, message=str(e) or e.__class__.__name__)
    return TestResult(ok=True, message=f"connected to {info.database} on {info.server}")


@router.get("/{project_id}/status")
def project_status(project_id: int, db=Depends(get_studio)):
    from . import status

    try:
        return status.step_status(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
