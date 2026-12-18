from datetime import datetime

from pydantic import BaseModel


class Run(BaseModel):
    id: int
    project_id: int
    entity_id: int | None
    phase: str
    status: str
    started_at: datetime
    ended_at: datetime | None
    rows_staged: int | None
    rows_loaded: int | None
    rows_rejected: int | None
    error_text: str | None


_COLS = ("id, project_id, entity_id, phase, status, started_at, ended_at, rows_staged, "
         "rows_loaded, rows_rejected, error_text")


def _run(r) -> Run:
    return Run(id=r[0], project_id=r[1], entity_id=r[2], phase=r[3], status=r[4], started_at=r[5],
               ended_at=r[6], rows_staged=r[7], rows_loaded=r[8], rows_rejected=r[9], error_text=r[10])


def start_run(conn, project_id: int, entity_id: int | None, phase: str) -> int:
    row = conn.cursor().execute(
        "INSERT INTO run (project_id, entity_id, phase, status) OUTPUT INSERTED.id "
        "VALUES (?,?,?, 'running')", project_id, entity_id, phase,
    ).fetchone()
    conn.commit()
    return int(row[0])


def finish_run(conn, run_id: int, status: str, *, rows_staged=None, rows_loaded=None,
               rows_rejected=None, error_text=None) -> None:
    conn.cursor().execute(
        "UPDATE run SET status=?, ended_at=SYSUTCDATETIME(), rows_staged=?, rows_loaded=?, "
        "rows_rejected=?, error_text=? WHERE id=?",
        status, rows_staged, rows_loaded, rows_rejected, error_text, run_id,
    )
    conn.commit()


def get_run(conn, run_id: int) -> Run:
    return _run(conn.cursor().execute(f"SELECT {_COLS} FROM run WHERE id=?", run_id).fetchone())


def list_runs(conn, project_id: int) -> list[Run]:
    rows = conn.cursor().execute(
        f"SELECT {_COLS} FROM run WHERE project_id=? ORDER BY id DESC", project_id).fetchall()
    return [_run(r) for r in rows]


def latest_run(conn, entity_id: int, phase: str) -> Run | None:
    r = conn.cursor().execute(
        f"SELECT TOP 1 {_COLS} FROM run WHERE entity_id=? AND phase=? ORDER BY id DESC",
        entity_id, phase).fetchone()
    return _run(r) if r else None
