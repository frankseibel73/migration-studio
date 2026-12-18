def _conn_body(i):
    return {"server": i.server, "port": i.port, "database_name": i.database,
            "username": i.username, "password": i.password}


def _project(client, name, dest=None):
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    if dest is not None:
        r = client.put(f"/api/projects/{pid}/connections/destination", json=_conn_body(dest))
        assert r.status_code == 200
    return pid


def _entity(client, pid, target="dbo.Customer", name="Customer"):
    r = client.post(f"/api/projects/{pid}/entities", json={"name": name, "target_table": target})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _lookup(client, pid):
    r = client.post(f"/api/projects/{pid}/lookups", json={
        "name": "PaymentTerm", "source_query": "SELECT 1", "target_table": "dbo.PaymentTerm",
        "target_key_column": "PaymentTermId", "target_display_column": "Name"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _row(col, **kw):
    d = {"target_table": "dbo.Customer", "target_column": col, "kind": "column", "source_expression": col}
    d.update(kw)
    return d


def test_scaffold_lists_customer_columns(client, demo_dbs):
    pid = _project(client, "m1", demo_dbs["MeridianERP"])
    eid = _entity(client, pid)
    r = client.get(f"/api/entities/{eid}/mappings/scaffold")
    assert r.status_code == 200, r.text
    rows = r.json()
    cols = [x["target_column"] for x in rows]
    assert "Name" in cols and "PaymentTermId" in cols and "CustomerId" not in cols
    assert cols.index("CustomerNumber") < cols.index("Name") < cols.index("PaymentTermId")
    assert all(x["kind"] == "unmapped" and x["status"] == "suggested" and x["origin"] == "manual"
               and x["source_expression"] is None and x["target_table"] == "dbo.Customer" for x in rows)
    assert client.get(f"/api/entities/{eid}/mappings").json() == []  # nothing persisted


def test_destination_columns_route(client, demo_dbs):
    pid = _project(client, "m1b", demo_dbs["MeridianERP"])
    for t in ("dbo.Customer", "Customer"):
        r = client.get(f"/api/projects/{pid}/destination/tables/{t}/columns")
        assert r.status_code == 200, r.text
        names = [c["name"] for c in r.json()]
        assert "Name" in names and "CustomerId" not in names


def test_scaffold_conflicts(client, studio, demo_dbs):
    pid = _project(client, "m1c")
    eid = _entity(client, pid)
    studio.cursor().execute("DELETE FROM [connection] WHERE project_id=? AND role='destination'", pid)
    studio.commit()
    assert client.get(f"/api/entities/{eid}/mappings/scaffold").status_code == 409
    pid2 = _project(client, "m1d", demo_dbs["MeridianERP"])
    eid2 = _entity(client, pid2, target="")
    assert client.get(f"/api/entities/{eid2}/mappings/scaffold").status_code == 409


def test_replace_roundtrip_and_order(client, demo_dbs):
    pid = _project(client, "m2")
    eid = _entity(client, pid)
    lid = _lookup(client, pid)
    items = [_row("Name"), {"target_table": "dbo.Customer", "target_column": "PaymentTermId", "kind": "lookup",
                            "lookup_type_id": lid, "source_expression": "terms"},
             {"target_table": "dbo.Customer", "target_column": "Phone", "kind": "unmapped"},
             _row("IsActive", kind="constant", source_expression="1")]
    r = client.put(f"/api/entities/{eid}/mappings", json=items)
    assert r.status_code == 200, r.text
    got = client.get(f"/api/entities/{eid}/mappings").json()
    assert [g["target_column"] for g in got] == ["Name", "PaymentTermId", "Phone", "IsActive"]
    assert [g["position"] for g in got] == [0, 1, 2, 3]
    assert got[0]["status"] == "accepted" and got[0]["origin"] == "manual"
    # replace with reversed list
    r = client.put(f"/api/entities/{eid}/mappings", json=list(reversed(items)))
    assert [g["target_column"] for g in r.json()] == ["IsActive", "Phone", "PaymentTermId", "Name"]
    assert client.put(f"/api/entities/{eid}/mappings", json=[]).json() == []


def test_lookup_kind_requires_type(client):
    pid = _project(client, "m3")
    eid = _entity(client, pid)
    r = client.put(f"/api/entities/{eid}/mappings", json=[
        {"target_table": "dbo.Customer", "target_column": "PaymentTermId", "kind": "lookup"}])
    assert r.status_code == 422
    assert r.json()["index"] == 0 and r.json()["detail"]


def test_expression_requires_source_and_all_or_nothing(client):
    pid = _project(client, "m3b")
    eid = _entity(client, pid)
    assert client.put(f"/api/entities/{eid}/mappings", json=[_row("Name")]).status_code == 200
    r = client.put(f"/api/entities/{eid}/mappings", json=[_row("Phone"), _row("Email", source_expression="  ")])
    assert r.status_code == 422 and r.json()["index"] == 1
    got = client.get(f"/api/entities/{eid}/mappings").json()
    assert [g["target_column"] for g in got] == ["Name"]


def test_lookup_type_from_other_project_rejected(client):
    pa = _project(client, "m4a")
    pb = _project(client, "m4b")
    eid = _entity(client, pa)
    other = _lookup(client, pb)
    r = client.put(f"/api/entities/{eid}/mappings", json=[
        {"target_table": "dbo.Customer", "target_column": "PaymentTermId", "kind": "lookup",
         "lookup_type_id": other}])
    assert r.status_code == 422 and r.json()["index"] == 0


def test_unknown_entity_404(client):
    assert client.get("/api/entities/99999/mappings").status_code == 404
    assert client.put("/api/entities/99999/mappings", json=[]).status_code == 404


def test_destination_tables_route(client, studio, demo_dbs):
    pid = _project(client, "m1d", demo_dbs["MeridianERP"])
    r = client.get(f"/api/projects/{pid}/destination/tables")
    assert r.status_code == 200, r.text
    names = [f"{t['schema']}.{t['name']}" for t in r.json()]
    assert "dbo.Customer" in names and not any(n.startswith("etl.") for n in names)
    assert client.get("/api/projects/999999/destination/tables").status_code == 404
    pid2 = _project(client, "m1e")
    studio.cursor().execute("DELETE FROM [connection] WHERE project_id=? AND role='destination'", pid2)
    studio.commit()
    assert client.get(f"/api/projects/{pid2}/destination/tables").status_code == 409
