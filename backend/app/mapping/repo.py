from typing import Literal

import pyodbc
from pydantic import BaseModel

from ..entities.repo import EntityNotFound, get_entity  # noqa: F401
from ..projects.repo import ProjectNotFound, _require, get_conn_info  # noqa: F401
from ..source.introspect import ColumnInfo
from ..sqlserver import ConnInfo, connect

Kind = Literal["column", "expression", "lookup", "constant", "unmapped"]


class MappingInvalid(Exception):
    def __init__(self, index: int, message: str):
        super().__init__(message)
        self.index = index
        self.message = message


class NoDestination(Exception):
    pass


class NoTargetTable(Exception):
    pass


class SqlError(Exception):
    pass


class ColumnMappingIn(BaseModel):
    target_table: str
    target_column: str
    kind: Kind
    source_expression: str | None = None
    lookup_type_id: int | None = None
    status: Literal["suggested", "accepted", "rejected"] = "accepted"
    origin: Literal["manual", "ai", "sample"] = "manual"
    confidence: float | None = None
    rationale: str | None = None


class ColumnMapping(ColumnMappingIn):
    id: int
    entity_id: int
    position: int


_COLS = ("id, entity_id, position, target_table, target_column, kind, source_expression, "
         "lookup_type_id, status, origin, confidence, rationale")


def _row(r) -> ColumnMapping:
    return ColumnMapping(id=r[0], entity_id=r[1], position=r[2], target_table=r[3], target_column=r[4],
                         kind=r[5], source_expression=r[6], lookup_type_id=r[7], status=r[8], origin=r[9],
                         confidence=float(r[10]) if r[10] is not None else None, rationale=r[11])


def get_mappings(conn, entity_id: int) -> list[ColumnMapping]:
    get_entity(conn, entity_id)
    rows = conn.cursor().execute(
        f"SELECT {_COLS} FROM column_mapping WHERE entity_id=? ORDER BY position, id", entity_id).fetchall()
    return [_row(r) for r in rows]


def replace_mappings(conn, entity_id: int, items: list[ColumnMappingIn]) -> list[ColumnMapping]:
    ent = get_entity(conn, entity_id)
    cur = conn.cursor()
    project_lookups = {r[0] for r in cur.execute(
        "SELECT id FROM lookup_type WHERE project_id=?", ent.project_id).fetchall()}
    for i, it in enumerate(items):
        if it.kind == "lookup" and (it.lookup_type_id is None or it.lookup_type_id not in project_lookups):
            raise MappingInvalid(i, "kind 'lookup' requires a lookup_type_id from this project")
        if it.kind in ("column", "expression", "constant") and not (it.source_expression or "").strip():
            raise MappingInvalid(i, f"kind '{it.kind}' requires a non-empty source_expression")
    try:
        cur.execute("DELETE FROM column_mapping WHERE entity_id=?", entity_id)
        for i, it in enumerate(items):
            cur.execute(
                "INSERT INTO column_mapping (entity_id, position, target_table, target_column, kind, "
                "source_expression, lookup_type_id, status, origin, confidence, rationale) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                entity_id, i, it.target_table, it.target_column, it.kind, it.source_expression,
                it.lookup_type_id, it.status, it.origin, it.confidence, it.rationale)
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise
    return get_mappings(conn, entity_id)


def list_target_columns(dest: ConnInfo, table: str) -> list[ColumnInfo]:
    schema, _, name = table.partition(".")
    if not name:
        schema, name = "dbo", table
    conn = connect(dest)
    try:
        rows = conn.cursor().execute(
            "SELECT c.name, ty.name, c.max_length, c.is_nullable "
            "FROM sys.columns c JOIN sys.types ty ON ty.user_type_id = c.user_type_id "
            "WHERE c.object_id = OBJECT_ID(QUOTENAME(?) + N'.' + QUOTENAME(?)) "
            "AND c.is_identity = 0 AND c.is_computed = 0 ORDER BY c.column_id",
            schema, name).fetchall()
    except pyodbc.Error as e:
        raise SqlError(str(e)) from e
    finally:
        conn.close()
    out = []
    for n, t, ml, nul in rows:
        if ml is not None and ml > 0 and t in ("nvarchar", "nchar"):
            ml //= 2
        out.append(ColumnInfo(name=n, data_type=t, max_length=ml if ml and ml > 0 else None,
                              nullable=bool(nul)))
    return out


def dest_info(studio, project_id: int) -> ConnInfo:
    _require(studio, project_id)
    info = get_conn_info(studio, project_id, "destination")
    if info is None:
        raise NoDestination(project_id)
    return info


def scaffold_mappings(studio, entity_id: int) -> list[ColumnMappingIn]:
    ent = get_entity(studio, entity_id)
    if not ent.target_table.strip():
        raise NoTargetTable(entity_id)
    info = dest_info(studio, ent.project_id)
    return [ColumnMappingIn(target_table=ent.target_table, target_column=c.name, kind="unmapped",
                            status="suggested", origin="manual")
            for c in list_target_columns(info, ent.target_table)]
