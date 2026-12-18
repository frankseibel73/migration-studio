import subprocess
import sys

import pytest

from app.config import get_settings
from app.demo.init_dbs import init_demo_databases
from app.sqlserver import connect


def q1(info, sql):
    conn = connect(info)
    try:
        return conn.cursor().execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_trident_counts_match_manifest(demo_dbs):
    t, m = demo_dbs["TridentERP"], demo_dbs["manifest"]
    assert q1(t, "SELECT COUNT(*) FROM CUSTMAST") == m["customers_total"]
    assert q1(t, "SELECT COUNT(*) FROM VENDMAST") == m["vendors_total"]
    assert q1(t, "SELECT COUNT(*) FROM ITEMMAST") == m["items_total"]
    assert q1(t, "SELECT COUNT(*) FROM SOHDR") == m["so_headers_total"]
    assert q1(t, "SELECT COUNT(*) FROM SODTL") == m["so_lines_total"]
    assert q1(t, "SELECT COUNT(*) FROM POHDR") == m["po_headers_total"]
    assert q1(t, "SELECT COUNT(*) FROM PODTL") == m["po_lines_total"]


def test_trident_quality_issues_present(demo_dbs):
    t, m = demo_dbs["TridentERP"], demo_dbs["manifest"]
    assert q1(t, "SELECT COUNT(*) FROM CUSTMAST WHERE RTRIM(CM_TERMS)='N90'") == m["customers_unmapped_terms"]
    assert q1(
        t, "SELECT COUNT(*) FROM SODTL d WHERE NOT EXISTS (SELECT 1 FROM SOHDR h WHERE h.SH_ORDNO=d.SD_ORDNO)"
    ) == m["so_lines_orphan"]
    assert q1(
        t, "SELECT COUNT(*) FROM SOHDR WHERE TRY_CONVERT(date, SH_ORDDT, 112) IS NULL"
    ) == m["so_headers_bad_date"]
    assert q1(
        t, "SELECT COUNT(*) FROM CUSTMAST WHERE CM_EMAIL IS NOT NULL AND CM_EMAIL NOT LIKE '%_@_%._%'"
    ) == m["customers_bad_email"]
    assert q1(t, "SELECT COUNT(*) FROM SOHDR WHERE RTRIM(SH_STAT)='H'") == m["so_headers_unmapped_status"]
    assert q1(t, "SELECT COUNT(*) FROM ITEMMAST WHERE RTRIM(IM_UOM)='PK6'") == m["items_unmapped_uom"]
    assert q1(
        t,
        "SELECT COUNT(*) FROM CUSTMAST c WHERE EXISTS (SELECT 1 FROM CUSTMAST e WHERE e.CM_CUSTNO < c.CM_CUSTNO "
        "AND LTRIM(RTRIM(e.CM_NAME))=LTRIM(RTRIM(c.CM_NAME)) AND LTRIM(RTRIM(e.CM_ZIP))=LTRIM(RTRIM(c.CM_ZIP)))",
    ) == m["customers_duplicate"]


def test_meridian_reference_and_empty_masters(demo_dbs):
    d = demo_dbs["MeridianERP"]
    assert q1(d, "SELECT COUNT(*) FROM PaymentTerm") == 6
    assert q1(d, "SELECT COUNT(*) FROM UnitOfMeasure") == 6
    assert q1(d, "SELECT COUNT(*) FROM Warehouse") == 3
    assert q1(d, "SELECT COUNT(*) FROM Customer") == 0
    assert q1(d, "SELECT COUNT(*) FROM SalesOrder") == 0


def test_seed_is_deterministic(tmp_path):
    script = get_settings().db_dir / "seedgen" / "generate.py"
    outs = []
    for i in range(2):
        out = tmp_path / f"run{i}"
        subprocess.run([sys.executable, str(script), "--out", str(out)], check=True)
        outs.append(out)
    for rel in ("trident/02_seed.sql", "trident/seed_manifest.json", "csv/warehouse_counts.csv"):
        assert (outs[0] / rel).read_bytes() == (outs[1] / rel).read_bytes()
        assert (outs[0] / rel).stat().st_size > 0


def test_csv_shape():
    raw = (get_settings().db_dir / "csv" / "warehouse_counts.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8-sig").splitlines()[0] == "Warehouse,Item #,On Hand Qty,Last Count Date"


@pytest.fixture
def temp_names():
    import uuid

    from app.sqlserver import quote_ident
    from app.demo.init_dbs import DEMO_DATABASES
    from app.studio import master_conn

    suffix = uuid.uuid4().hex[:8]
    names = {d: f"t_{d.lower()}_{suffix}" for d in DEMO_DATABASES}
    yield names, f"t_studio_{suffix}"
    conn = master_conn()
    try:
        for n in [*names.values(), f"t_studio_{suffix}"]:
            if conn.cursor().execute("SELECT DB_ID(?)", n).fetchone()[0] is not None:
                conn.execute(f"ALTER DATABASE {quote_ident(n)} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                conn.execute(f"DROP DATABASE {quote_ident(n)}")
    finally:
        conn.close()


def _info(name):
    from app.sqlserver import ConnInfo

    s = get_settings()
    return ConnInfo(s.sql_host, s.sql_port, name, s.sql_user, s.sql_password)


def test_init_if_missing_is_idempotent(temp_names):
    names, studio = temp_names
    first = init_demo_databases(if_missing=True, names=names, studio_name=studio)
    assert set(names.values()) <= set(first)
    assert studio in first
    assert q1(_info(studio), "SELECT COUNT(*) FROM sys.tables WHERE name IN ('project','connection','run')") == 3
    t = _info(names["TridentERP"])
    before = q1(t, "SELECT COUNT(*) FROM CUSTMAST")
    assert before > 0
    assert init_demo_databases(if_missing=True, names=names, studio_name=studio) == []
    assert q1(t, "SELECT COUNT(*) FROM CUSTMAST") == before


def test_reset_demo_databases_restores_seed(temp_names, demo_dbs):
    from app.demo.init_dbs import reset_demo_databases

    names, studio = temp_names
    init_demo_databases(if_missing=True, names=names, studio_name=studio)
    m = _info(names["MeridianERP"])
    conn = connect(m, autocommit=True)
    try:
        conn.execute("INSERT INTO PaymentTerm (Name, DueDays) VALUES (N'Extra', 1)")
        conn.execute(
            "INSERT INTO Customer (CustomerNumber, Name, PaymentTermId) "
            "SELECT 'X1', N'Temp', MIN(PaymentTermId) FROM PaymentTerm"
        )
    finally:
        conn.close()
    assert q1(m, "SELECT COUNT(*) FROM Customer") == 1
    t = _info(names["TridentERP"])
    conn = connect(t, autocommit=True)
    conn.execute("DELETE FROM SODTL")
    conn.close()
    reset_demo_databases(names=names)
    assert q1(m, "SELECT COUNT(*) FROM Customer") == 0
    assert q1(m, "SELECT COUNT(*) FROM PaymentTerm") == 6
    assert q1(t, "SELECT COUNT(*) FROM SODTL") == demo_dbs["manifest"]["so_lines_total"]


def test_demo_reset_restores_seed(make_db):
    """Reset runs against temp copies via `names`; the real demo DBs are never touched."""
    from app.demo.init_dbs import reset_demo_databases

    t, m = make_db("reset_t"), make_db("reset_m")
    names = {"TridentERP": t.database, "MeridianERP": m.database}
    reset_demo_databases(names=names)
    assert q1(m, "SELECT COUNT(*) FROM Customer") == 0
    assert q1(m, "SELECT COUNT(*) FROM PaymentTerm") == 6
    conn = connect(m, autocommit=True)
    try:
        conn.execute("DELETE FROM PaymentTerm")
    finally:
        conn.close()
    reset_demo_databases(names=names)
    assert q1(m, "SELECT COUNT(*) FROM PaymentTerm") == 6
    assert q1(m, "SELECT COUNT(*) FROM Customer") == 0
    assert q1(t, "SELECT COUNT(*) FROM CUSTMAST") > 0


def test_demo_reset_route(client, monkeypatch):
    from app.demo import routes

    calls = []
    monkeypatch.setattr(routes, "reset_demo_databases", lambda names=None: calls.append(names))
    assert client.post("/api/demo/reset", json={"confirm": "reset"}).status_code == 422
    assert client.post("/api/demo/reset", json={}).status_code == 422
    assert calls == []
    r = client.post("/api/demo/reset", json={"confirm": "RESET"})
    assert r.status_code == 200, r.text
    assert calls == [None]


def test_failed_script_drops_partial_database(tmp_path, monkeypatch):
    """A script failing after CREATE DATABASE must not leave a half-seeded database behind."""
    import uuid

    from app.demo import init_dbs
    from app.studio import master_conn

    (tmp_path / "ok.sql").write_text("CREATE TABLE dbo.T (x int)\nGO\nINSERT INTO dbo.T VALUES (1)\n")
    (tmp_path / "bad.sql").write_text("SELECT * FROM dbo.DoesNotExist\n")
    monkeypatch.setenv("DB_DIR", str(tmp_path))
    get_settings.cache_clear()
    name = f"t_partial_{uuid.uuid4().hex[:8]}"

    def exists():
        conn = master_conn()
        try:
            return conn.cursor().execute("SELECT DB_ID(?)", name).fetchone()[0] is not None
        finally:
            conn.close()

    try:
        with pytest.raises(Exception):
            init_dbs.create_database_from_files(name, ["ok.sql", "bad.sql"], drop_existing=False)
        assert not exists()
        # a retry (the next --if-missing start) builds it cleanly
        init_dbs.create_database_from_files(name, ["ok.sql"], drop_existing=False)
        assert exists()
    finally:
        if exists():
            conn = master_conn()
            try:
                init_dbs._drop(conn, name)
            finally:
                conn.close()
