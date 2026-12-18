import pytest

from app.source import introspect


def test_list_tables_trident(demo_dbs):
    tables = introspect.list_tables(demo_dbs["TridentERP"])
    by = {(t.schema, t.name): t for t in tables}
    cm = by[("dbo", "CUSTMAST")]
    assert cm.row_count == demo_dbs["manifest"]["customers_total"]
    assert "CM_TERMS" in [c.name for c in cm.columns]


def test_preview_limit(demo_dbs):
    p = introspect.preview_table(demo_dbs["TridentERP"], "dbo", "CUSTMAST")
    assert len(p.rows) == 50
    assert "CM_TERMS" in p.columns
    q = introspect.preview_query(demo_dbs["TridentERP"], "SELECT CM_TERMS FROM dbo.CUSTMAST", limit=5)
    assert len(q.rows) == 5 and q.columns == ["CM_TERMS"]


@pytest.fixture
def src_project(client, demo_dbs):
    pid = client.post("/api/projects", json={"name": "intro"}).json()["id"]
    i = demo_dbs["TridentERP"]
    client.put(f"/api/projects/{pid}/connections/source", json={
        "server": i.server, "port": i.port, "database_name": i.database,
        "username": i.username, "password": i.password})
    return pid


def test_routes(client, src_project):
    pid = src_project
    t = client.get(f"/api/projects/{pid}/source/tables").json()
    assert any(x["name"] == "CUSTMAST" and x["schema"] == "dbo" for x in t)
    p = client.get(f"/api/projects/{pid}/source/tables/dbo/CUSTMAST/preview?limit=3").json()
    assert len(p["rows"]) == 3
    assert client.get(f"/api/projects/{pid}/source/tables/dbo/NOPE/preview").status_code == 400


def test_missing_source_is_409(client):
    pid = client.post("/api/projects", json={"name": "nosrc"}).json()["id"]
    client.put(f"/api/projects/{pid}/connections/source", json={
        "server": "x", "database_name": "d", "username": "u"})
    # connection exists but unreachable -> 400; delete row for the 409 case
    from app.studio import studio_conn
    c = studio_conn()
    c.cursor().execute("DELETE FROM [connection] WHERE project_id=? AND role='source'", pid)
    c.commit(); c.close()
    assert client.get(f"/api/projects/{pid}/source/tables").status_code == 409


def test_preview_query_trailing_semicolon(demo_dbs):
    q = introspect.preview_query(demo_dbs["TridentERP"], "SELECT CM_TERMS FROM dbo.CUSTMAST ; ;\n", limit=3)
    assert len(q.rows) == 3
