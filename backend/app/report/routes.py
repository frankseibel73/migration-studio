from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from ..projects import repo as prepo
from ..projects.routes import get_studio
from . import builder

router = APIRouter(prefix="/api/projects", tags=["report"])


def _project(db, project_id: int):
    try:
        return prepo.get_project(db, project_id)
    except prepo.ProjectNotFound:
        raise HTTPException(404, "project not found")


@router.get("/{project_id}/report/notes", response_model=builder.ReportNotes)
def get_notes(project_id: int, db=Depends(get_studio)):
    _project(db, project_id)
    return builder.get_notes(db, project_id)


@router.put("/{project_id}/report/notes", response_model=builder.ReportNotes)
def put_notes(project_id: int, body: builder.ReportNotes, db=Depends(get_studio)):
    _project(db, project_id)
    builder.put_notes(db, project_id, body)
    return builder.get_notes(db, project_id)


@router.get("/{project_id}/report.html", response_class=HTMLResponse)
def download_report(project_id: int, db=Depends(get_studio)):
    project = _project(db, project_id)
    now = datetime.now(timezone.utc)
    html = builder.build_report_html(db, project_id, now)
    filename = builder.report_filename(project.name, now)
    prepo.log_event(db, project_id, "report_generated", {"filename": filename})
    return HTMLResponse(html, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/{project_id}/report/preview", response_class=HTMLResponse)
def preview_report(project_id: int, db=Depends(get_studio)):
    _project(db, project_id)
    return HTMLResponse(builder.build_report_html(db, project_id, datetime.now(timezone.utc)))
