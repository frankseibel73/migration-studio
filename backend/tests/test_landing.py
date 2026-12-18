import datetime as dt
from decimal import Decimal

import pytest

from app.etl.landing import land_rows, sql_type_for
from app.sqlserver import connect


@pytest.mark.parametrize("args,expected", [
    ((str, 50, 0, 0), "NVARCHAR(50)"),
    ((str, 0, 0, 0), "NVARCHAR(MAX)"),
    ((str, 4000, 0, 0), "NVARCHAR(4000)"),
    ((str, 4001, 0, 0), "NVARCHAR(MAX)"),
    ((str, 8000, 0, 0), "NVARCHAR(MAX)"),
    ((int, 4, 10, 0), "BIGINT"),
    ((bool, 1, 1, 0), "BIT"),
    ((Decimal, 9, 12, 3), "DECIMAL(12,3)"),
    ((float, 8, 53, 0), "FLOAT"),
    ((dt.date, 10, 10, 0), "DATE"),
    ((dt.datetime, 27, 27, 7), "DATETIME2"),
    ((dt.time, 16, 16, 7), "TIME"),
    ((bytes, 10, 0, 0), "VARBINARY(MAX)"),
    ((bytearray, 10, 0, 0), "VARBINARY(MAX)"),
    ((object, 0, 0, 0), "NVARCHAR(MAX)"),
])
def test_sql_type_for(args, expected):
    assert sql_type_for(*args) == expected


def test_land_rows_creates_and_replaces(make_db):
    dest = make_db("land")
    from app.etl.schema import ensure_etl_schema
    ensure_etl_schema(dest)
    ensure_etl_schema(dest)  # idempotent
    n = land_rows(dest, "stg_x", [("a", "BIGINT"), ("b", "NVARCHAR(20)")], [(1, "x"), (2, None), (3, "z")])
    assert n == 3
    n = land_rows(dest, "stg_x", [("c", "NVARCHAR(10)")], [("only",)])
    assert n == 1
    conn = connect(dest)
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM etl.stg_x")
        assert [d[0] for d in cur.description] == ["_stg_row_id", "c"]
        assert len(cur.fetchall()) == 1
        assert cur.execute("SELECT COUNT(*) FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id "
                           "WHERE s.name='etl'").fetchone()[0] == 4
    finally:
        conn.close()
