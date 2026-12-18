from app.etl.schema import ensure_etl_schema
from app.sqlserver import connect, run_script

_SETUP = """
CREATE TABLE dbo.PaymentTerm (PaymentTermId int IDENTITY(1,1) PRIMARY KEY, Name nvarchar(50) NOT NULL UNIQUE)
GO
INSERT INTO dbo.PaymentTerm (Name) VALUES (N'Net 30 Days'),(N'Net 45 Days'),(N'Net 60 Days'),
 (N'Cash on Delivery'),(N'2% 10, Net 30'),(N'Prepaid')
GO
CREATE TABLE etl.stg_t (code nvarchar(10) NULL)
GO
INSERT INTO etl.stg_t VALUES (N'N30  '),(N'N30'),(N'n45'),(NULL),(N''),(N'N90')
"""


def _conn_body(i):
    return {"server": i.server, "port": i.port, "database_name": i.database,
            "username": i.username, "password": i.password}


def _dest(make_db):
    d = make_db("dst")
    ensure_etl_schema(d)
    c = connect(d, autocommit=True)
    try:
        run_script(c, _SETUP)
    finally:
        c.close()
    return d


def _project(client, name, dest):
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    assert client.put(f"/api/projects/{pid}/connections/destination", json=_conn_body(dest)).status_code == 200
    return pid


def _lookup(client, pid, **kw):
    body = {"name": "PaymentTerm", "source_query": "SELECT code FROM etl.stg_t",
            "target_table": "dbo.PaymentTerm", "target_key_column": "PaymentTermId",
            "target_display_column": "Name"}
    body.update(kw)
    r = client.post(f"/api/projects/{pid}/lookups", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _setup(client, make_db, name="lk"):
    dest = _dest(make_db)
    pid = _project(client, name, dest)
    return dest, pid, _lookup(client, pid)


def _values(client, lid):
    return client.get(f"/api/lookups/{lid}/values").json()


def test_refresh_trims_and_skips_null(client, make_db):
    _, _, lk = _setup(client, make_db)
    r = client.post(f"/api/lookups/{lk['id']}/refresh").json()
    assert r == {"added": 3, "total": 3}
    assert {v["source_value"] for v in _values(client, lk["id"])} == {"N30", "n45", "N90"}
    assert all(v["status"] == "unmapped" for v in _values(client, lk["id"]))
    assert client.post(f"/api/lookups/{lk['id']}/refresh").json()["added"] == 0


def test_refresh_keeps_existing_mapping(client, make_db):
    dest, _, lk = _setup(client, make_db)
    client.post(f"/api/lookups/{lk['id']}/refresh")
    vals = {v["source_value"]: v for v in _values(client, lk["id"])}
    opts = client.get(f"/api/lookups/{lk['id']}/targets").json()
    assert len(opts) == 6 and opts[0]["display"] == "2% 10, Net 30"
    key = next(o["key"] for o in opts if o["display"] == "Net 30 Days")
    r = client.put(f"/api/lookup-values/{vals['N30']['id']}", json={"target_key": key, "status": "mapped"})
    assert r.status_code == 200 and r.json()["target_display"] == "Net 30 Days"
    c = connect(dest, autocommit=True)
    c.cursor().execute("INSERT INTO etl.stg_t VALUES (N'N120')")
    c.close()
    assert client.post(f"/api/lookups/{lk['id']}/refresh").json() == {"added": 1, "total": 4}
    again = {v["source_value"]: v for v in _values(client, lk["id"])}
    assert again["N30"]["status"] == "mapped" and again["N30"]["target_key"] == key


def test_set_value_validates_target(client, make_db):
    _, _, lk = _setup(client, make_db)
    client.post(f"/api/lookups/{lk['id']}/refresh")
    vid = _values(client, lk["id"])[0]["id"]
    assert client.put(f"/api/lookup-values/{vid}", json={"target_key": "999999", "status": "mapped"}).status_code == 422
    assert client.put(f"/api/lookup-values/{vid}", json={"status": "mapped"}).status_code == 422
    r = client.put(f"/api/lookup-values/{vid}", json={"status": "ignored"})
    assert r.status_code == 200 and r.json()["target_key"] is None


def test_materialize_scoped_to_project(client, make_db):
    from app.lookups import repo
    from app.projects.repo import get_conn_info
    from app.studio import studio_conn
    dest, pid, lk = _setup(client, make_db)
    client.post(f"/api/lookups/{lk['id']}/refresh")
    vals = {v["source_value"]: v for v in _values(client, lk["id"])}
    key = client.get(f"/api/lookups/{lk['id']}/targets").json()[0]["key"]
    client.put(f"/api/lookup-values/{vals['N30']['id']}", json={"target_key": key, "status": "mapped"})
    client.put(f"/api/lookup-values/{vals['N90']['id']}", json={"status": "ignored"})
    c = connect(dest, autocommit=True)
    c.cursor().execute("INSERT INTO etl.lookup_map VALUES (9999, N'PaymentTerm', N'X', N'1')")
    c.close()
    s = studio_conn()
    try:
        assert repo.materialize_lookup_map(s, pid) == 1
        assert repo.materialize_lookup_map(s, pid) == 1
    finally:
        s.close()
    c = connect(dest)
    rows = c.cursor().execute("SELECT project_id, lookup_type, source_value, target_value "
                              "FROM etl.lookup_map ORDER BY project_id").fetchall()
    c.close()
    assert [tuple(r) for r in rows] == [(pid, "PaymentTerm", "N30", key), (9999, "PaymentTerm", "X", "1")]


def test_unmapped_count(client, make_db):
    from app.lookups import repo
    from app.studio import studio_conn
    _, pid, lk = _setup(client, make_db)
    client.post(f"/api/lookups/{lk['id']}/refresh")
    s = studio_conn()
    try:
        assert repo.unmapped_count(s, pid) == 3
        vals = _values(client, lk["id"])
        client.put(f"/api/lookup-values/{vals[0]['id']}", json={"status": "ignored"})
        assert repo.unmapped_count(s, pid) == 2
    finally:
        s.close()
    assert client.get(f"/api/projects/{pid}/lookups").json()[0]["unmapped_count"] == 2


def test_errors(client, make_db):
    dest, pid, lk = _setup(client, make_db)
    bad = _lookup(client, pid, name="Bad", source_query="SELECT nope FROM etl.stg_t")
    assert client.post(f"/api/lookups/{bad['id']}/refresh").status_code == 400
    bt = _lookup(client, pid, name="BadT", target_table="dbo.Missing")
    assert client.get(f"/api/lookups/{bt['id']}/targets").status_code == 400
    assert client.get("/api/lookups/99999/values").status_code == 404
    p2 = client.post("/api/projects", json={"name": "nodest"}).json()["id"]
    from app.studio import studio_conn
    c = studio_conn(); c.cursor().execute("DELETE FROM [connection] WHERE project_id=? AND role='destination'", p2); c.commit(); c.close()
    l2 = _lookup(client, p2)
    assert client.post(f"/api/lookups/{l2['id']}/refresh").status_code == 409
    assert client.put(f"/api/lookups/{lk['id']}", json={**lk, "name": "Renamed"}).json()["name"] == "Renamed"
    assert client.delete(f"/api/lookups/{lk['id']}").status_code == 204


def test_refresh_trailing_semicolon_and_order_by_hint(client, make_db):
    _, pid, _ = _setup(client, make_db)
    ok = _lookup(client, pid, name="Semi", source_query="SELECT code FROM etl.stg_t ;\n")
    r = client.post(f"/api/lookups/{ok['id']}/refresh")
    assert r.status_code == 200 and r.json()["total"] == 3
    ob = _lookup(client, pid, name="Ord", source_query="SELECT code FROM etl.stg_t ORDER BY code")
    r = client.post(f"/api/lookups/{ob['id']}/refresh")
    assert r.status_code == 400 and "ORDER BY" in r.json()["detail"]


def test_refresh_all(client, make_db):
    dest, pid, lk = _setup(client, make_db)
    bad = _lookup(client, pid, name="Bad", source_query="SELECT nope FROM etl.stg_t")
    second = _lookup(client, pid, name="Terms2")
    r = client.post(f"/api/projects/{pid}/lookups/refresh")
    assert r.status_code == 200, r.text
    res = r.json()
    assert [x["name"] for x in res] == ["Bad", "PaymentTerm", "Terms2"]
    assert res[0]["ok"] is False and res[0]["error"] and res[0]["lookup_type_id"] == bad["id"]
    assert res[1] == {"lookup_type_id": lk["id"], "name": "PaymentTerm", "ok": True, "added": 3,
                      "total": 3, "error": None}
    assert res[2]["ok"] is True and res[2]["lookup_type_id"] == second["id"]
    assert len(_values(client, second["id"])) == 3
    again = client.post(f"/api/projects/{pid}/lookups/refresh").json()
    assert [x["added"] for x in again if x["ok"]] == [0, 0]
    assert client.post("/api/projects/99999/lookups/refresh").status_code == 404


def test_refresh_all_applies_sample_mappings(client, make_db, tmp_path, monkeypatch):
    """Refresh all on a sample project maps the YAML's values, like the per-type refresh."""
    from app.config import get_settings
    from app.demo.init_dbs import DEMO_DATABASES, create_database_from_files

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    src, dst = make_db("ra_src"), make_db("ra_dst")
    create_database_from_files(src.database, DEMO_DATABASES["TridentERP"], drop_existing=True)
    create_database_from_files(dst.database, DEMO_DATABASES["MeridianERP"], drop_existing=True)
    pid = client.post("/api/demo/sample-project").json()["project_id"]
    for role, info in (("source", src), ("destination", dst)):
        assert client.put(f"/api/projects/{pid}/connections/{role}", json=_conn_body(info)).status_code == 200
    assert all(x["status"] == "succeeded" for x in client.post(f"/api/projects/{pid}/extract").json())
    res = client.post(f"/api/projects/{pid}/lookups/refresh").json()
    assert len(res) == 5 and all(x["ok"] and x["total"] > 0 for x in res), res
    lookups = client.get(f"/api/projects/{pid}/lookups").json()
    assert sum(x["unmapped_count"] for x in lookups) == 3
    assert client.get(f"/api/projects/{pid}/status").json()["lookups"] == "warning"
