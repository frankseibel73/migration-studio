from fastapi import APIRouter, Depends, HTTPException, Response

from ..projects.routes import get_studio
from . import repo

router = APIRouter(prefix="/api", tags=["entities"])


@router.get("/projects/{project_id}/entities", response_model=list[repo.Entity])
def list_entities(project_id: int, db=Depends(get_studio)):
    try:
        return repo.list_entities(db, project_id)
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")


@router.post("/projects/{project_id}/entities", status_code=201, response_model=repo.Entity)
def create_entity(project_id: int, body: repo.EntityIn, db=Depends(get_studio)):
    try:
        return repo.get_entity(db, repo.create_entity(db, project_id, body))
    except repo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    except repo.StagingConflict as e:
        raise HTTPException(409, str(e))
    except repo.DuplicateEntity:
        raise HTTPException(409, f"entity '{body.name}' already exists in this project")


@router.get("/entities/{eid}", response_model=repo.Entity)
def get_entity(eid: int, db=Depends(get_studio)):
    try:
        return repo.get_entity(db, eid)
    except repo.EntityNotFound:
        raise HTTPException(404, "entity not found")


@router.put("/entities/{eid}", response_model=repo.Entity)
def update_entity(eid: int, body: repo.EntityIn, db=Depends(get_studio)):
    try:
        repo.update_entity(db, eid, body)
        return repo.get_entity(db, eid)
    except repo.EntityNotFound:
        raise HTTPException(404, "entity not found")
    except repo.StagingConflict as e:
        raise HTTPException(409, str(e))
    except repo.DuplicateEntity:
        raise HTTPException(409, f"entity '{body.name}' already exists in this project")


@router.delete("/entities/{eid}", status_code=204)
def delete_entity(eid: int, db=Depends(get_studio)):
    try:
        repo.delete_entity(db, eid)
    except repo.EntityNotFound:
        raise HTTPException(404, "entity not found")
    return Response(status_code=204)
