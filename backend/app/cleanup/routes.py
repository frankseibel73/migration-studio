from typing import Literal

import pyodbc
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..projects import repo as prepo
from ..projects.routes import get_studio
from . import service

router = APIRouter(prefix="/api/projects", tags=["cleanup"])


class CleanupIn(BaseModel):
    mode: Literal["truncate", "drop"]
    confirm: str


@router.post("/{project_id}/cleanup", response_model=service.CleanupResult)
def cleanup(project_id: int, body: CleanupIn, db=Depends(get_studio)):
    try:
        prepo.get_project(db, project_id)
    except prepo.ProjectNotFound:
        raise HTTPException(404, "project not found")
    try:
        return service.cleanup_project(db, project_id, body.mode, body.confirm)
    except service.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except service.ConfirmationMismatch:
        raise HTTPException(422, "confirmation does not match destination database name")
    except pyodbc.Error as e:
        raise HTTPException(400, str(e))
