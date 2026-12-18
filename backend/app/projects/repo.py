import json
import logging

import pyodbc

from .. import crypto
from ..config import get_settings
from ..models import ConnectionIn, ConnectionOut, Event, ProjectDetail, ProjectSummary
from ..sqlserver import ConnInfo, connect, quote_ident

log = logging.getLogger(__name__)


class ProjectNotFound(Exception):
    pass


class DuplicateProject(Exception):
    pass


ROLES = ("source", "destination")


def _is_unique_violation(e: pyodbc.Error) -> bool:
    return "2627" in str(e) or "2601" in str(e)


def _require(conn, project_id: int) -> None:
    if conn.cursor().execute("SELECT 1 FROM project WHERE id=?", project_id).fetchone() is None:
        raise ProjectNotFound(project_id)


def create_project(conn, name: str, description: str = "", with_demo_connections: bool = True) -> int:
    cur = conn.cursor()
    try:
        row = cur.execute(
            "INSERT INTO project (name, description) OUTPUT INSERTED.id VALUES (?, ?)", name, description
        ).fetchone()
        pid = int(row[0])
        if with_demo_connections:
            s = get_settings()
            for role, db in (("source", "TridentERP"), ("destination", "MeridianERP")):
                _upsert_connection(
                    cur, pid, role,
                    ConnectionIn(server=s.sql_host, port=s.sql_port, database_name=db,
                                 username=s.sql_user, password=s.sql_password),
                )
        conn.commit()
    except pyodbc.Error as e:
        conn.rollback()
        if _is_unique_violation(e):
            raise DuplicateProject(name) from e
        raise
    return pid


def list_projects(conn) -> list[ProjectSummary]:
    rows = conn.cursor().execute(
        "SELECT id, name, description, updated_at FROM project ORDER BY name"
    ).fetchall()
    return [ProjectSummary(id=r[0], name=r[1], description=r[2], updated_at=r[3]) for r in rows]


def _conn_out(conn, project_id: int, role: str) -> ConnectionOut | None:
    r = conn.cursor().execute(
        "SELECT server, port, database_name, username, trust_cert, password_enc "
        "FROM [connection] WHERE project_id=? AND role=?", project_id, role,
    ).fetchone()
    if r is None:
        return None
    return ConnectionOut(server=r[0], port=r[1], database_name=r[2], username=r[3],
                         trust_cert=bool(r[4]), has_password=bool(r[5]))


def get_project(conn, project_id: int) -> ProjectDetail:
    r = conn.cursor().execute(
        "SELECT id, name, description, created_at, updated_at FROM project WHERE id=?", project_id
    ).fetchone()
    if r is None:
        raise ProjectNotFound(project_id)
    return ProjectDetail(
        id=r[0], name=r[1], description=r[2], created_at=r[3], updated_at=r[4],
        source=_conn_out(conn, project_id, "source"),
        destination=_conn_out(conn, project_id, "destination"),
    )


def update_project(conn, project_id: int, name: str, description: str = "") -> None:
    _require(conn, project_id)
    try:
        conn.cursor().execute(
            "UPDATE project SET name=?, description=?, updated_at=SYSUTCDATETIME() WHERE id=?",
            name, description, project_id,
        )
        conn.commit()
    except pyodbc.Error as e:
        conn.rollback()
        if _is_unique_violation(e):
            raise DuplicateProject(name) from e
        raise


ETL_PROJECT_TABLES = ("lookup_map", "rejects", "run_log")


def _purge_destination(conn, project_id: int) -> None:
    """Best effort: drop the project's staging tables and delete its rows from the etl tables on
    its destination. Never raises; an unreachable destination is logged and skipped."""
    try:
        info = get_conn_info(conn, project_id, "destination")
        if info is None:
            return
        # Staging tables another project on the same destination also uses are left alone.
        staging = [r[0] for r in conn.cursor().execute(
            "SELECT e.staging_table FROM entity e WHERE e.project_id=? AND NOT EXISTS ("
            " SELECT 1 FROM entity o JOIN [connection] c ON c.project_id=o.project_id AND c.role='destination'"
            " WHERE o.project_id<>e.project_id AND LOWER(o.staging_table)=LOWER(e.staging_table)"
            " AND LOWER(c.server)=LOWER(?) AND c.port=? AND LOWER(c.database_name)=LOWER(?))",
            project_id, info.server, info.port, info.database).fetchall()]
        dest = connect(info, autocommit=True, login_timeout=5)
        try:
            cur = dest.cursor()
            for t in staging:
                q = f"etl.{quote_ident(t)}"
                cur.execute(f"IF OBJECT_ID(?, N'U') IS NOT NULL DROP TABLE {q}", q)
            for t in ETL_PROJECT_TABLES:
                q = f"etl.{quote_ident(t)}"
                cur.execute(f"IF OBJECT_ID(?, N'U') IS NOT NULL DELETE FROM {q} WHERE project_id=?", q, project_id)
        finally:
            dest.close()
    except Exception as e:  # noqa: BLE001 - deleting the project must not depend on the destination
        log.warning("project %s: could not purge destination etl objects: %s", project_id, e)


def delete_project(conn, project_id: int) -> None:
    _require(conn, project_id)
    _purge_destination(conn, project_id)
    try:
        conn.cursor().execute("DELETE FROM project WHERE id=?", project_id)
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise


def _upsert_connection(cur, project_id: int, role: str, c: ConnectionIn) -> None:
    existing = cur.execute(
        "SELECT password_enc FROM [connection] WHERE project_id=? AND role=?", project_id, role
    ).fetchone()
    if c.password is not None:
        enc = crypto.encrypt(c.password)
    elif existing is not None:
        enc = existing[0]
    else:
        enc = crypto.encrypt("")
    if existing is None:
        cur.execute(
            "INSERT INTO [connection] (project_id, role, server, port, database_name, username, "
            "password_enc, trust_cert) VALUES (?,?,?,?,?,?,?,?)",
            project_id, role, c.server, c.port, c.database_name, c.username, enc, int(c.trust_cert),
        )
    else:
        cur.execute(
            "UPDATE [connection] SET server=?, port=?, database_name=?, username=?, password_enc=?, "
            "trust_cert=? WHERE project_id=? AND role=?",
            c.server, c.port, c.database_name, c.username, enc, int(c.trust_cert), project_id, role,
        )


def set_connection(conn, project_id: int, role: str, c: ConnectionIn) -> None:
    if role not in ROLES:
        raise ValueError(f"bad role {role!r}")
    _require(conn, project_id)
    try:
        cur = conn.cursor()
        _upsert_connection(cur, project_id, role, c)
        cur.execute("UPDATE project SET updated_at=SYSUTCDATETIME() WHERE id=?", project_id)
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise


def get_conn_info(conn, project_id: int, role: str) -> ConnInfo | None:
    r = conn.cursor().execute(
        "SELECT server, port, database_name, username, password_enc, trust_cert "
        "FROM [connection] WHERE project_id=? AND role=?", project_id, role,
    ).fetchone()
    if r is None:
        return None
    return ConnInfo(r[0], r[1], r[2], r[3], crypto.decrypt(r[4]), bool(r[5]))


def log_event(conn, project_id: int, kind: str, detail: dict) -> None:
    conn.cursor().execute(
        "INSERT INTO project_event (project_id, kind, detail_json) VALUES (?,?,?)",
        project_id, kind, json.dumps(detail, default=str),
    )
    conn.commit()


def list_events(conn, project_id: int) -> list[Event]:
    rows = conn.cursor().execute(
        "SELECT id, at, kind, detail_json FROM project_event WHERE project_id=? ORDER BY id DESC",
        project_id,
    ).fetchall()
    return [Event(id=r[0], at=r[1], kind=r[2], detail=json.loads(r[3] or "{}")) for r in rows]
