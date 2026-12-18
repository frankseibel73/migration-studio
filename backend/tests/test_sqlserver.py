import pyodbc
import pytest

from app.sqlserver import quote_ident, run_script, split_batches
from app.studio import master_conn


def test_split_batches():
    out = split_batches("SELECT 1\nGO\n\ngo  \nSELECT 2\n")
    assert [b.strip() for b in out] == ["SELECT 1", "SELECT 2"]


def test_run_script_surfaces_late_error():
    conn = master_conn()
    try:
        with pytest.raises(pyodbc.Error):
            run_script(conn, "SELECT 1; SELECT 1/0;")
    finally:
        conn.close()


def test_quote_ident():
    assert quote_ident("a]b") == "[a]]b]"


def test_sanitize_column_name():
    from app.sqlserver import sanitize_column_name

    taken: set[str] = set()
    assert sanitize_column_name("Item #", taken) == "Item"
    assert sanitize_column_name("Item #", taken) == "Item_2"
    assert sanitize_column_name("", taken) == "col"
    assert sanitize_column_name("1st", taken) == "c_1st"
    assert sanitize_column_name(" On Hand Qty ", taken) == "On_Hand_Qty"


def test_sanitize_column_name_case_insensitive_unique():
    from app.sqlserver import sanitize_column_name

    taken: set[str] = set()
    assert sanitize_column_name("Item", taken) == "Item"
    assert sanitize_column_name("item", taken) == "item_2"


def test_strip_sql_terminators():
    from app.sqlserver import strip_sql_terminators
    assert strip_sql_terminators("SELECT 1 ;  ;\n") == "SELECT 1"
    assert strip_sql_terminators("SELECT 1") == "SELECT 1"
    assert strip_sql_terminators("  ;; ") == ""
