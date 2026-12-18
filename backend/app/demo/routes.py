from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..projects.routes import get_studio
from . import sample_project
from .init_dbs import reset_demo_databases

router = APIRouter(prefix="/api/demo", tags=["demo"])


@router.post("/sample-project", status_code=201)
def create_sample_project(db=Depends(get_studio)):
    try:
        return {"project_id": sample_project.create_sample_project(db)}
    except sample_project.SampleConflict as e:
        raise HTTPException(409, str(e))


class ResetIn(BaseModel):
    confirm: str


@router.post("/reset")
def reset_demo(body: ResetIn):
    """Drop and recreate TridentERP and MeridianERP. Project metadata (the studio DB) is kept."""
    if body.confirm != "RESET":
        raise HTTPException(422, "type RESET to confirm")
    reset_demo_databases()
    return {"status": "reset", "databases": ["TridentERP", "MeridianERP"]}
