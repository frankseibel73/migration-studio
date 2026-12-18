from fastapi import APIRouter, Depends, HTTPException, Response

from ..demo.sample_project import apply_sample_lookup_mappings
from ..projects.routes import get_studio
from . import repo

router = APIRouter(prefix="/api", tags=["lookups"])


def _nf(e: Exception):
    if isinstance(e, repo.ProjectNotFound):
        return HTTPException(404, "project not found")
    if isinstance(e, repo.LookupNotFound):
        return HTTPException(404, "lookup type not found")
    return HTTPException(404, "lookup value not found")


_NOT_FOUND = (repo.ProjectNotFound, repo.LookupNotFound, repo.ValueNotFound)


@router.get("/projects/{project_id}/lookups", response_model=list[repo.LookupType])
def list_lookups(project_id: int, db=Depends(get_studio)):
    try:
        return repo.list_lookup_types(db, project_id)
    except _NOT_FOUND as e:
        raise _nf(e)


@router.post("/projects/{project_id}/lookups", status_code=201, response_model=repo.LookupType)
def create_lookup(project_id: int, body: repo.LookupTypeIn, db=Depends(get_studio)):
    try:
        return repo.get_lookup_type(db, repo.create_lookup_type(db, project_id, body))
    except repo.DuplicateLookup:
        raise HTTPException(409, f"lookup '{body.name}' already exists in this project")
    except _NOT_FOUND as e:
        raise _nf(e)


@router.get("/lookups/{lid}", response_model=repo.LookupType)
def get_lookup(lid: int, db=Depends(get_studio)):
    try:
        return repo.get_lookup_type(db, lid)
    except _NOT_FOUND as e:
        raise _nf(e)


@router.put("/lookups/{lid}", response_model=repo.LookupType)
def update_lookup(lid: int, body: repo.LookupTypeIn, db=Depends(get_studio)):
    try:
        repo.update_lookup_type(db, lid, body)
        return repo.get_lookup_type(db, lid)
    except repo.DuplicateLookup:
        raise HTTPException(409, f"lookup '{body.name}' already exists in this project")
    except _NOT_FOUND as e:
        raise _nf(e)


@router.delete("/lookups/{lid}", status_code=204)
def delete_lookup(lid: int, db=Depends(get_studio)):
    try:
        repo.delete_lookup_type(db, lid)
    except _NOT_FOUND as e:
        raise _nf(e)
    return Response(status_code=204)


@router.post("/lookups/{lid}/refresh", response_model=repo.RefreshResult)
def refresh(lid: int, db=Depends(get_studio)):
    try:
        result = repo.refresh_source_values(db, lid)
        # Sample projects: fill in the YAML's mappings for values that are still unmapped.
        apply_sample_lookup_mappings(db, repo.get_lookup_type(db, lid).project_id, lid)
        return result
    except _NOT_FOUND as e:
        raise _nf(e)
    except repo.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except repo.SqlError as e:
        raise HTTPException(400, str(e))


@router.post("/projects/{project_id}/lookups/refresh", response_model=list[repo.TypeRefreshResult])
def refresh_all(project_id: int, db=Depends(get_studio)):
    """Refresh every lookup type of the project (name order); a failing query is reported per type."""
    try:
        types = repo.list_lookup_types(db, project_id)
    except _NOT_FOUND as e:
        raise _nf(e)
    if types and repo.get_conn_info(db, project_id, "destination") is None:
        raise HTTPException(409, "no destination connection configured for this project")
    out: list[repo.TypeRefreshResult] = []
    for lt in types:
        try:
            r = repo.refresh_source_values(db, lt.id)
            apply_sample_lookup_mappings(db, project_id, lt.id)
            out.append(repo.TypeRefreshResult(lookup_type_id=lt.id, name=lt.name, ok=True,
                                              added=r.added, total=r.total))
        except repo.SqlError as e:
            out.append(repo.TypeRefreshResult(lookup_type_id=lt.id, name=lt.name, ok=False, error=str(e)))
    return out


@router.get("/lookups/{lid}/values", response_model=list[repo.LookupValue])
def values(lid: int, db=Depends(get_studio)):
    try:
        return repo.list_values(db, lid)
    except _NOT_FOUND as e:
        raise _nf(e)


@router.get("/lookups/{lid}/targets", response_model=list[repo.TargetOption])
def targets(lid: int, db=Depends(get_studio)):
    try:
        return repo.list_target_options(db, lid)
    except _NOT_FOUND as e:
        raise _nf(e)
    except repo.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except repo.SqlError as e:
        raise HTTPException(400, str(e))


@router.put("/lookup-values/{vid}", response_model=repo.LookupValue)
def put_value(vid: int, body: repo.ValueIn, db=Depends(get_studio)):
    try:
        return repo.set_value(db, vid, body.target_key, body.status)
    except _NOT_FOUND as e:
        raise _nf(e)
    except repo.InvalidTarget as e:
        raise HTTPException(422, str(e))
    except repo.NoDestination:
        raise HTTPException(409, "no destination connection configured for this project")
    except repo.SqlError as e:
        raise HTTPException(400, str(e))
