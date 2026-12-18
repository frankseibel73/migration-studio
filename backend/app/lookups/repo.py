from typing import Literal

import pyodbc
from pydantic import BaseModel

from ..etl.schema import ensure_etl_schema
from ..projects.repo import ProjectNotFound, _require, get_conn_info
from ..sqlserver import connect, quote_ident, strip_sql_terminators


class LookupNotFound(Exception):
    pass


class ValueNotFound(Exception):
    pass


class DuplicateLookup(Exception):
    pass


class InvalidTarget(Exception):
    pass


class NoDestination(Exception):
    pass


class SqlError(Exception):
    """A user-supplied query/table failed on the destination."""


class LookupTypeIn(BaseModel):
    name: str
    source_query: str
    target_table: str
    target_key_column: str
    target_display_column: str


class LookupType(LookupTypeIn):
    id: int
    project_id: int
    unmapped_count: int = 0
    value_count: int = 0  # 0 means never refreshed: the load is blocked until it is


class LookupValue(BaseModel):
    id: int
    lookup_type_id: int
    source_value: str
    target_key: str | None
    target_display: str | None
    status: str
    origin: str
    confidence: float | None = None
    rationale: str | None = None


class TargetOption(BaseModel):
    key: str
    display: str


class RefreshResult(BaseModel):
    added: int
    total: int


class TypeRefreshResult(BaseModel):
    lookup_type_id: int
    name: str
    ok: bool
    added: int = 0
    total: int = 0
    error: str | None = None


class ValueIn(BaseModel):
    target_key: str | None = None
    status: Literal["mapped", "unmapped", "ignored"]


def _is_unique_violation(e: pyodbc.Error) -> bool:
    return "2627" in str(e) or "2601" in str(e)


def _qualified(name: str) -> str:
    return ".".join(quote_ident(p) for p in name.split(".", 1))


_TCOLS = ("t.id, t.project_id, t.name, t.source_query, t.target_table, t.target_key_column, "
          "t.target_display_column, (SELECT COUNT(*) FROM lookup_value v WHERE v.lookup_type_id=t.id "
          "AND v.status='unmapped'), (SELECT COUNT(*) FROM lookup_value v WHERE v.lookup_type_id=t.id)")


def _type(r) -> LookupType:
    return LookupType(id=r[0], project_id=r[1], name=r[2], source_query=r[3], target_table=r[4],
                      target_key_column=r[5], target_display_column=r[6], unmapped_count=r[7], value_count=r[8])


def get_lookup_type(conn, lid: int) -> LookupType:
    r = conn.cursor().execute(f"SELECT {_TCOLS} FROM lookup_type t WHERE t.id=?", lid).fetchone()
    if r is None:
        raise LookupNotFound(lid)
    return _type(r)


def create_lookup_type(conn, project_id: int, body: LookupTypeIn) -> int:
    _require(conn, project_id)
    try:
        cur = conn.cursor()
        row = cur.execute(
            "INSERT INTO lookup_type (project_id, name, source_query, target_table, target_key_column, "
            "target_display_column) OUTPUT INSERTED.id VALUES (?,?,?,?,?,?)",
            project_id, body.name, body.source_query, body.target_table, body.target_key_column,
            body.target_display_column).fetchone()
        conn.commit()
        return int(row[0])
    except pyodbc.Error as e:
        conn.rollback()
        if _is_unique_violation(e):
            raise DuplicateLookup(body.name) from e
        raise


def list_lookup_types(conn, project_id: int) -> list[LookupType]:
    _require(conn, project_id)
    rows = conn.cursor().execute(
        f"SELECT {_TCOLS} FROM lookup_type t WHERE t.project_id=? ORDER BY t.name", project_id).fetchall()
    return [_type(r) for r in rows]


def update_lookup_type(conn, lid: int, body: LookupTypeIn) -> None:
    get_lookup_type(conn, lid)
    try:
        conn.cursor().execute(
            "UPDATE lookup_type SET name=?, source_query=?, target_table=?, target_key_column=?, "
            "target_display_column=? WHERE id=?",
            body.name, body.source_query, body.target_table, body.target_key_column,
            body.target_display_column, lid)
        conn.commit()
    except pyodbc.Error as e:
        conn.rollback()
        if _is_unique_violation(e):
            raise DuplicateLookup(body.name) from e
        raise


def delete_lookup_type(conn, lid: int) -> None:
    get_lookup_type(conn, lid)
    try:
        conn.cursor().execute("DELETE FROM lookup_value WHERE lookup_type_id=?", lid)
        conn.cursor().execute("DELETE FROM lookup_type WHERE id=?", lid)
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise


def _dest(studio, project_id: int):
    info = get_conn_info(studio, project_id, "destination")
    if info is None:
        raise NoDestination(project_id)
    return info


def _value(r) -> LookupValue:
    return LookupValue(id=r[0], lookup_type_id=r[1], source_value=r[2], target_key=r[3],
                       target_display=r[4], status=r[5], origin=r[6],
                       confidence=float(r[7]) if r[7] is not None else None, rationale=r[8])


_VCOLS = "id, lookup_type_id, source_value, target_key, target_display, status, origin, confidence, rationale"


def list_values(conn, lookup_type_id: int) -> list[LookupValue]:
    get_lookup_type(conn, lookup_type_id)
    rows = conn.cursor().execute(
        f"SELECT {_VCOLS} FROM lookup_value WHERE lookup_type_id=? ORDER BY source_value", lookup_type_id
    ).fetchall()
    return [_value(r) for r in rows]


def refresh_source_values(studio, lookup_type_id: int) -> RefreshResult:
    lt = get_lookup_type(studio, lookup_type_id)
    info = _dest(studio, lt.project_id)
    sql = ("SELECT DISTINCT LTRIM(RTRIM(CAST(v AS nvarchar(400)))) FROM (" + strip_sql_terminators(lt.source_query) +
           "\n) q(v) WHERE v IS NOT NULL AND LTRIM(RTRIM(v)) <> ''")
    dest = connect(info)
    try:
        try:
            found = [r[0] for r in dest.cursor().execute(sql).fetchall()]
        except pyodbc.Error as e:
            raise SqlError(f"{e} (query must be a single SELECT returning one column, "
                           "without ORDER BY or WITH)") from e
    finally:
        dest.close()
    cur = studio.cursor()
    try:
        existing = {r[0].casefold() for r in cur.execute(
            "SELECT source_value FROM lookup_value WHERE lookup_type_id=?", lookup_type_id).fetchall()}
        added = 0
        for v in found:
            if v.casefold() in existing:
                continue
            existing.add(v.casefold())
            cur.execute("INSERT INTO lookup_value (lookup_type_id, source_value, status, origin) "
                        "VALUES (?, ?, 'unmapped', 'manual')", lookup_type_id, v)
            added += 1
        total = cur.execute("SELECT COUNT(*) FROM lookup_value WHERE lookup_type_id=?",
                            lookup_type_id).fetchone()[0]
        studio.commit()
    except pyodbc.Error:
        studio.rollback()
        raise
    return RefreshResult(added=added, total=total)


def list_target_options(studio, lookup_type_id: int) -> list[TargetOption]:
    lt = get_lookup_type(studio, lookup_type_id)
    info = _dest(studio, lt.project_id)
    sql = (f"SELECT CAST({quote_ident(lt.target_key_column)} AS nvarchar(400)), "
           f"CAST({quote_ident(lt.target_display_column)} AS nvarchar(400)) "
           f"FROM {_qualified(lt.target_table)} ORDER BY 2")
    dest = connect(info)
    try:
        try:
            rows = dest.cursor().execute(sql).fetchall()
        except pyodbc.Error as e:
            raise SqlError(str(e)) from e
    finally:
        dest.close()
    return [TargetOption(key=r[0], display=r[1] if r[1] is not None else "") for r in rows]


def set_value(conn, value_id: int, target_key: str | None,
              status: Literal["mapped", "unmapped", "ignored"], origin: str = "manual") -> LookupValue:
    row = conn.cursor().execute("SELECT lookup_type_id FROM lookup_value WHERE id=?", value_id).fetchone()
    if row is None:
        raise ValueNotFound(value_id)
    display = None
    if status == "mapped":
        if not target_key:
            raise InvalidTarget("target_key is required when status is 'mapped'")
        match = [o for o in list_target_options(conn, row[0]) if o.key == str(target_key)]
        if not match:
            raise InvalidTarget(f"target key '{target_key}' is not in the target table")
        target_key, display = match[0].key, match[0].display
    else:
        target_key = None
    try:
        conn.cursor().execute(
            "UPDATE lookup_value SET target_key=?, target_display=?, status=?, origin=? WHERE id=?",
            target_key, display, status, origin, value_id)
        conn.commit()
    except pyodbc.Error:
        conn.rollback()
        raise
    return _value(conn.cursor().execute(
        f"SELECT {_VCOLS} FROM lookup_value WHERE id=?", value_id).fetchone())


def unmapped_count(conn, project_id: int) -> int:
    return int(conn.cursor().execute(
        "SELECT COUNT(*) FROM lookup_value v JOIN lookup_type t ON t.id=v.lookup_type_id "
        "WHERE t.project_id=? AND v.status='unmapped'", project_id).fetchone()[0])


def unrefreshed_types(conn, project_id: int) -> list[str]:
    """Names of lookup types with no collected values yet (never refreshed), in name order."""
    return [r[0] for r in conn.cursor().execute(
        "SELECT t.name FROM lookup_type t WHERE t.project_id=? AND NOT EXISTS "
        "(SELECT 1 FROM lookup_value v WHERE v.lookup_type_id=t.id) ORDER BY t.name", project_id).fetchall()]


def materialize_lookup_map(studio, project_id: int) -> int:
    _require(studio, project_id)
    info = _dest(studio, project_id)
    rows = studio.cursor().execute(
        "SELECT t.name, v.source_value, v.target_key FROM lookup_value v "
        "JOIN lookup_type t ON t.id=v.lookup_type_id "
        "WHERE t.project_id=? AND v.status='mapped'", project_id).fetchall()
    ensure_etl_schema(info)
    dest = connect(info)
    try:
        cur = dest.cursor()
        cur.execute("DELETE FROM etl.lookup_map WHERE project_id=?", project_id)
        for r in rows:
            cur.execute("INSERT INTO etl.lookup_map (project_id, lookup_type, source_value, target_value) "
                        "VALUES (?,?,?,?)", project_id, r[0], r[1], r[2])
        dest.commit()
    except pyodbc.Error:
        dest.rollback()
        raise
    finally:
        dest.close()
    return len(rows)
