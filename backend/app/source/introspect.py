from dataclasses import dataclass

import pyodbc

from ..sqlserver import ConnInfo, connect, quote_ident, strip_sql_terminators


@dataclass
class ColumnInfo:
    name: str
    data_type: str
    max_length: int | None
    nullable: bool


@dataclass
class TableInfo:
    schema: str
    name: str
    row_count: int
    columns: list[ColumnInfo]


@dataclass
class Preview:
    columns: list[str]
    rows: list[list]


def list_tables(info: ConnInfo) -> list[TableInfo]:
    conn = connect(info)
    try:
        cur = conn.cursor()
        tables = cur.execute(
            "SELECT s.name, t.name, ISNULL(SUM(p.rows), 0) "
            "FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id "
            "LEFT JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0,1) "
            "WHERE t.is_ms_shipped = 0 GROUP BY s.name, t.name, t.object_id ORDER BY s.name, t.name"
        ).fetchall()
        cols: dict[tuple[str, str], list[ColumnInfo]] = {}
        for r in cur.execute(
            "SELECT s.name, t.name, c.name, ty.name, c.max_length, c.is_nullable "
            "FROM sys.columns c JOIN sys.tables t ON t.object_id = c.object_id "
            "JOIN sys.schemas s ON s.schema_id = t.schema_id "
            "JOIN sys.types ty ON ty.user_type_id = c.user_type_id "
            "WHERE t.is_ms_shipped = 0 ORDER BY s.name, t.name, c.column_id"
        ).fetchall():
            ml = int(r[4])
            cols.setdefault((r[0], r[1]), []).append(
                ColumnInfo(r[2], r[3], None if ml == -1 else ml, bool(r[5]))
            )
        return [TableInfo(t[0], t[1], int(t[2]), cols.get((t[0], t[1]), [])) for t in tables]
    finally:
        conn.close()


def preview_query(info: ConnInfo, sql: str, limit: int = 50) -> Preview:
    conn = connect(info)
    try:
        cur = conn.cursor()
        try:
            cur.execute(f"SELECT TOP ({int(limit)}) * FROM ({strip_sql_terminators(sql)}) q")
        except pyodbc.Error as e:
            raise pyodbc.Error(f"{e} (query must be a single SELECT without ORDER BY or WITH)") from e
        columns = [d[0] for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
        return Preview(columns, rows)
    finally:
        conn.close()


def preview_table(info: ConnInfo, schema: str, table: str, limit: int = 50) -> Preview:
    return preview_query(info, f"SELECT * FROM {quote_ident(schema)}.{quote_ident(table)}", limit)
