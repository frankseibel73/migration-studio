import pyodbc

from ..entities import repo as erepo
from ..etl import runs, validation
from ..lookups import repo as lrepo
from ..source import csvfiles
from . import repo as prepo
from ..sqlserver import connect


def _source_done(studio, project_id: int) -> bool:
    if csvfiles.list_csv_files(studio, project_id):
        return True
    info = prepo.get_conn_info(studio, project_id, "source")
    if info is None:
        return False
    try:
        connect(info, login_timeout=3).close()
        return True
    except Exception:
        return False


def _extraction(entities, studio) -> str:
    if not entities:
        return "todo"
    latest = [runs.latest_run(studio, e.id, "extract") for e in entities]
    if any(r is not None and r.status == "failed" for r in latest):
        return "warning"
    return "done" if all(r is not None and r.status == "succeeded" for r in latest) else "todo"


def _lookups(studio, project_id: int) -> str:
    types = lrepo.list_lookup_types(studio, project_id)
    if not types:
        return "todo"
    # a type that was never refreshed has no values yet: that blocks the load, so it is a warning
    if lrepo.unrefreshed_types(studio, project_id) or lrepo.unmapped_count(studio, project_id) > 0:
        return "warning"
    return "done"


def _load(entities, studio, project_id: int) -> str:
    if not entities:
        return "todo"
    rows = validation.validation_summary(studio, project_id, with_source_rows=False)
    if any(r.last_load is not None and (r.last_load.status == "failed"
                                         or (r.last_load.status == "succeeded" and not r.balanced))
           for r in rows):
        return "warning"
    return "done" if all(r.last_load is not None and r.balanced for r in rows) else "todo"


def _cleanup(studio, project_id: int, events) -> str:
    cleanups = [ev.at for ev in events if ev.kind == "cleanup"]
    if not cleanups:
        return "todo"
    r = studio.cursor().execute(
        "SELECT MAX(started_at) FROM run WHERE project_id=?", project_id).fetchone()
    newest_run = r[0]
    return "done" if newest_run is None or max(cleanups) > newest_run else "todo"


def step_status(studio, project_id: int) -> dict[str, str]:
    prepo.get_project(studio, project_id)  # raises ProjectNotFound
    entities = erepo.list_entities(studio, project_id)
    events = prepo.list_events(studio, project_id)
    return {
        "source": "done" if _source_done(studio, project_id) else "todo",
        "extraction": _extraction(entities, studio),
        "lookups": _lookups(studio, project_id),
        "load": _load(entities, studio, project_id),
        "report": "done" if any(ev.kind == "report_generated" for ev in events) else "todo",
        "cleanup": _cleanup(studio, project_id, events),
    }
