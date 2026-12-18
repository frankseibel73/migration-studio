import pytest

from app.config import get_settings
from app.sqlserver import connect


def _conn_body(i):
    return {"server": i.server, "port": i.port, "database_name": i.database,
            "username": i.username, "password": i.password}


def _project(client, name, src, dest):
    from app.studio import studio_conn
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    if src is None:  # project creation seeds demo connections; drop the source one
        c = studio_conn()
        c.cursor().execute("DELETE FROM [connection] WHERE project_id=? AND role='source'", pid)
        c.commit(); c.close()
    else:
        assert client.put(f"/api/projects/{pid}/connections/source", json=_conn_body(src)).status_code == 200
    assert client.put(f"/api/projects/{pid}/connections/destination", json=_conn_body(dest)).status_code == 200
    return pid


def _entity(client, pid, **kw):
    body = {"name": "Customers", "source_kind": "sql", "extract_sql": "SELECT * FROM CUSTMAST"}
    body.update(kw)
    r = client.post(f"/api/projects/{pid}/entities", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _count(dest, table):
    c = connect(dest)
    try:
        return c.cursor().execute(f"SELECT COUNT(*) FROM etl.{table}").fetchone()[0]
    finally:
        c.close()


def test_extract_sql_entity(client, demo_dbs, make_db):
    dest = make_db("dst")
    pid = _project(client, "ex1", demo_dbs["TridentERP"], dest)
    e = _entity(client, pid)
    assert e["staging_table"] == "stg_customers"
    run = client.post(f"/api/entities/{e['id']}/extract").json()
    assert run["status"] == "succeeded", run
    assert run["rows_staged"] == demo_dbs["manifest"]["customers_total"]
    assert _count(dest, "stg_customers") == run["rows_staged"]
    pv = client.get(f"/api/entities/{e['id']}/staging/preview").json()
    assert len(pv["rows"]) == 50 and pv["columns"][0] == "_stg_row_id"
    assert client.get(f"/api/projects/{pid}/runs").json()[0]["id"] == run["id"]


def test_rerun_with_changed_columns_rebuilds(client, demo_dbs, make_db):
    dest = make_db("dst")
    pid = _project(client, "ex2", demo_dbs["TridentERP"], dest)
    e = _entity(client, pid)
    client.post(f"/api/entities/{e['id']}/extract")
    e["extract_sql"] = "SELECT TOP 5 CM_TERMS FROM CUSTMAST"
    assert client.put(f"/api/entities/{e['id']}", json=e).status_code == 200
    run = client.post(f"/api/entities/{e['id']}/extract").json()
    assert run["rows_staged"] == 5
    pv = client.get(f"/api/entities/{e['id']}/staging/preview").json()
    assert pv["columns"] == ["_stg_row_id", "CM_TERMS"] and len(pv["rows"]) == 5


def test_extract_failure_recorded(client, demo_dbs, make_db):
    pid = _project(client, "ex3", demo_dbs["TridentERP"], make_db("dst"))
    e = _entity(client, pid, extract_sql="SELECT * FROM NOPE")
    run = client.post(f"/api/entities/{e['id']}/extract").json()
    assert run["status"] == "failed" and "NOPE" in run["error_text"]
    assert client.get(f"/api/entities/{e['id']}/staging/preview").status_code == 404
    assert "not extracted yet" in client.get(f"/api/entities/{e['id']}/staging/preview").text


def test_missing_inputs_fail_cleanly(client, demo_dbs, make_db):
    pid = _project(client, "ex4", None, make_db("dst"))
    e1 = _entity(client, pid, name="NoSource")
    r1 = client.post(f"/api/entities/{e1['id']}/extract").json()
    assert r1["status"] == "failed" and "source" in r1["error_text"]
    e2 = _entity(client, pid, name="Empty", extract_sql="  ")
    assert client.post(f"/api/entities/{e2['id']}/extract").json()["status"] == "failed"
    e3 = _entity(client, pid, name="Csvless", source_kind="csv", extract_sql=None)
    r3 = client.post(f"/api/entities/{e3['id']}/extract").json()
    assert r3["status"] == "failed" and "csv" in r3["error_text"]


def test_extract_csv_entity(client, demo_dbs, make_db, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    dest = make_db("dst")
    pid = _project(client, "ex5", None, dest)
    raw = (get_settings().db_dir / "csv" / "warehouse_counts.csv").read_bytes()
    f = client.post(f"/api/projects/{pid}/csv", files={"file": ("w.csv", raw, "text/csv")}).json()
    e = _entity(client, pid, name="Inventory Balances", source_kind="csv", csv_file_id=f["id"], extract_sql=None)
    assert e["staging_table"] == "stg_inventory_balances"
    run = client.post(f"/api/entities/{e['id']}/extract").json()
    assert run["status"] == "succeeded", run
    assert run["rows_staged"] == demo_dbs["manifest"]["csv_inventory_rows"]
    pv = client.get(f"/api/entities/{e['id']}/staging/preview").json()
    assert "Item" in pv["columns"]


def test_extract_all_continues_after_failure(client, demo_dbs, make_db):
    pid = _project(client, "ex6", demo_dbs["TridentERP"], make_db("dst"))
    _entity(client, pid, name="Bad", run_order=1, extract_sql="SELECT * FROM NOPE")
    _entity(client, pid, name="Good", run_order=2, extract_sql="SELECT TOP 3 * FROM CUSTMAST")
    runs = client.post(f"/api/projects/{pid}/extract").json()
    assert [r["status"] for r in runs] == ["failed", "succeeded"]


def test_staging_conflict_across_projects(client, demo_dbs, make_db):
    dest = make_db("shared")
    a = _project(client, "A", demo_dbs["TridentERP"], dest)
    b = _project(client, "B", demo_dbs["TridentERP"], dest)
    _entity(client, a)
    r = client.post(f"/api/projects/{b}/entities", json={"name": "Customers", "source_kind": "sql"})
    assert r.status_code == 409
    # case-insensitive database name match
    c = _project(client, "C", demo_dbs["TridentERP"], dest)
    client.put(f"/api/projects/{c}/connections/destination",
               json={**_conn_body(dest), "database_name": dest.database.upper()})
    assert client.post(f"/api/projects/{c}/entities",
                       json={"name": "customers", "source_kind": "sql"}).status_code == 409
    # different name is fine; renaming into a conflict is refused
    ok = client.post(f"/api/projects/{b}/entities", json={"name": "Vendors", "source_kind": "sql"})
    assert ok.status_code == 201
    v = ok.json(); v["name"] = "Customers"
    assert client.put(f"/api/entities/{v['id']}", json=v).status_code == 409


def test_template_and_crud(client, demo_dbs, make_db):
    pid = _project(client, "crud", None, make_db("dst"))
    e = _entity(client, pid, name="SalesOrderLines")
    assert e["staging_table"] == "stg_sales_order_lines"
    t = client.get(f"/api/entities/{e['id']}/template?kind=extract").json()
    assert "SELECT" in t["sql"]
    assert client.get(f"/api/entities/{e['id']}/template?kind=bogus").status_code == 400
    assert [x["id"] for x in client.get(f"/api/projects/{pid}/entities").json()] == [e["id"]]
    assert client.delete(f"/api/entities/{e['id']}").status_code == 204
    assert client.get(f"/api/entities/{e['id']}").status_code == 404


def test_source_sql_preview_route(client, demo_dbs):
    pid = client.post("/api/projects", json={"name": "sqlpv"}).json()["id"]
    r = client.post(f"/api/projects/{pid}/source/preview", json={"sql": "SELECT CM_TERMS FROM dbo.CUSTMAST"})
    assert r.status_code == 200, r.text
    assert r.json()["columns"] == ["CM_TERMS"] and 0 < len(r.json()["rows"]) <= 50
    bad = client.post(f"/api/projects/{pid}/source/preview", json={"sql": "SELECT * FROM dbo.NoSuchTable"})
    assert bad.status_code == 400 and bad.json()["detail"]
    assert client.post("/api/projects/999999/source/preview", json={"sql": "SELECT 1"}).status_code == 404
