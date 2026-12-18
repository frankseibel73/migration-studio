import re
from typing import Literal

import pyodbc
from pydantic import BaseModel

from ..projects.repo import ProjectNotFound, _require  # noqa: F401


class EntityNotFound(Exception):
    pass


class DuplicateEntity(Exception):
    pass


class StagingConflict(Exception):
    pass


class EntityIn(BaseModel):
    name: str
    run_order: int = 0
    source_kind: Literal["sql", "csv"] = "sql"
    csv_file_id: int | None = None
    extract_sql: str | None = None
    load_sql: str | None = None
    target_table: str = ""


class Entity(BaseModel):
    id: int
    project_id: int
    name: str
    run_order: int
    source_kind: str
    csv_file_id: int | None
    extract_sql: str | None
    load_sql: str | None
    staging_table: str
    target_table: str


def staging_name(name: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", name.strip())
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    return "stg_" + (s or "entity")


_COLS = ("id, project_id, name, run_order, source_kind, csv_file_id, extract_sql, load_sql, "
         "staging_table, target_table")


def _entity(r) -> Entity:
    return Entity(id=r[0], project_id=r[1], name=r[2], run_order=r[3], source_kind=r[4],
                  csv_file_id=r[5], extract_sql=r[6], load_sql=r[7], staging_table=r[8],
                  target_table=r[9])


def _check_conflict(conn, project_id: int, staging: str, exclude_entity: int | None = None,
                    destination: tuple[str, int, str] | None = None) -> None:
    """`destination` (server, port, database) overrides the project's saved destination."""
    cur = conn.cursor()
    me = destination or cur.execute(
        "SELECT server, port, database_name FROM [connection] WHERE project_id=? AND role='destination'",
        project_id,
    ).fetchone()
    # Other projects pointing at the same destination (case-insensitive) that own this staging table.
    if me is not None:
        hit = cur.execute(
            "SELECT TOP 1 p.name FROM entity e "
            "JOIN [connection] c ON c.project_id = e.project_id AND c.role='destination' "
            "JOIN project p ON p.id = e.project_id "
            "WHERE e.project_id <> ? AND LOWER(e.staging_table) = LOWER(?) "
            "AND LOWER(c.server) = LOWER(?) AND c.port = ? AND LOWER(c.database_name) = LOWER(?)",
            project_id, staging, me[0], me[1], me[2],
        ).fetchone()
        if hit is not None:
            raise StagingConflict(
                f"staging table etl.{staging} is already used by project '{hit[0]}' on the same "
                "destination database")
    own = cur.execute(
        "SELECT TOP 1 id FROM entity WHERE project_id=? AND LOWER(staging_table)=LOWER(?) "
        "AND id <> ISNULL(?, -1)", project_id, staging, exclude_entity,
    ).fetchone()
    if own is not None:
        raise StagingConflict(f"staging table etl.{staging} is already used by another entity in this project")


def check_destination_change(conn, project_id: int, server: str, port: int, database: str) -> None:
    """Raise StagingConflict if moving the project to this destination would share a staging table
    with another project already writing there."""
    for e in list_entities(conn, project_id):
        _check_conflict(conn, project_id, e.staging_table, exclude_entity=e.id,
                        destination=(server, port, database))


def create_entity(conn, project_id: int, e: EntityIn) -> int:
    _require(conn, project_id)
    staging = staging_name(e.name)
    _check_conflict(conn, project_id, staging)
    try:
        row = conn.cursor().execute(
            "INSERT INTO entity (project_id, name, run_order, source_kind, csv_file_id, extract_sql, "
            "load_sql, staging_table, target_table) OUTPUT INSERTED.id VALUES (?,?,?,?,?,?,?,?,?)",
            project_id, e.name, e.run_order, e.source_kind, e.csv_file_id, e.extract_sql, e.load_sql,
            staging, e.target_table,
        ).fetchone()
        conn.commit()
    except pyodbc.Error as ex:
        conn.rollback()
        if "2627" in str(ex) or "2601" in str(ex):
            raise DuplicateEntity(e.name) from ex
        raise
    return int(row[0])


def list_entities(conn, project_id: int) -> list[Entity]:
    _require(conn, project_id)
    rows = conn.cursor().execute(
        f"SELECT {_COLS} FROM entity WHERE project_id=? ORDER BY run_order, id", project_id
    ).fetchall()
    return [_entity(r) for r in rows]


def get_entity(conn, entity_id: int) -> Entity:
    r = conn.cursor().execute(f"SELECT {_COLS} FROM entity WHERE id=?", entity_id).fetchone()
    if r is None:
        raise EntityNotFound(entity_id)
    return _entity(r)


def update_entity(conn, entity_id: int, e: EntityIn) -> None:
    cur_e = get_entity(conn, entity_id)
    staging = cur_e.staging_table
    if e.name != cur_e.name:
        staging = staging_name(e.name)
        _check_conflict(conn, cur_e.project_id, staging, exclude_entity=entity_id)
    try:
        conn.cursor().execute(
            "UPDATE entity SET name=?, run_order=?, source_kind=?, csv_file_id=?, extract_sql=?, "
            "load_sql=?, staging_table=?, target_table=? WHERE id=?",
            e.name, e.run_order, e.source_kind, e.csv_file_id, e.extract_sql, e.load_sql, staging,
            e.target_table, entity_id,
        )
        conn.commit()
    except pyodbc.Error as ex:
        conn.rollback()
        if "2627" in str(ex) or "2601" in str(ex):
            raise DuplicateEntity(e.name) from ex
        raise


def delete_entity(conn, entity_id: int) -> None:
    get_entity(conn, entity_id)
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM column_mapping WHERE entity_id=?", entity_id)
        cur.execute("DELETE FROM run WHERE entity_id=?", entity_id)
        cur.execute("DELETE FROM entity WHERE id=?", entity_id)
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise

