from app.sqlserver import connect


def _count(studio, sql, *p):
    return studio.cursor().execute(sql, *p).fetchone()[0]


def _no_password_key(obj):
    if isinstance(obj, dict):
        assert "password" not in obj and "password_enc" not in obj
        for v in obj.values():
            _no_password_key(v)
    elif isinstance(obj, list):
        for v in obj:
            _no_password_key(v)


def test_create_list_get(client):
    r = client.post("/api/projects", json={"name": "Acme"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert any(p["id"] == pid for p in client.get("/api/projects").json())
    body = client.get(f"/api/projects/{pid}").json()
    assert body["source"]["database_name"] == "TridentERP"
    assert body["destination"]["database_name"] == "MeridianERP"
    assert body["source"]["has_password"] is True
    _no_password_key(body)
    _no_password_key(client.get("/api/projects").json())


def test_get_update_missing_404(client):
    assert client.get("/api/projects/999999").status_code == 404
    assert client.put("/api/projects/999999", json={"name": "x"}).status_code == 404
    assert client.delete("/api/projects/999999").status_code == 404


def test_update_project(client):
    pid = client.post("/api/projects", json={"name": "Old"}).json()["id"]
    r = client.put(f"/api/projects/{pid}", json={"name": "New", "description": "d"})
    assert r.status_code == 200
    assert client.get(f"/api/projects/{pid}").json()["name"] == "New"


def test_duplicate_name_409(client):
    assert client.post("/api/projects", json={"name": "Dup"}).status_code == 201
    assert client.post("/api/projects", json={"name": "Dup"}).status_code == 409


def test_delete_cascades(client, studio):
    pid = client.post("/api/projects", json={"name": "Gone"}).json()["id"]
    cur = studio.cursor()

    def one(sql, *p):
        return cur.execute(sql, *p).fetchone()[0]

    csv_id = one("INSERT INTO csv_file (project_id, original_name, stored_path, encoding, delimiter, columns_json) "
                 "OUTPUT INSERTED.id VALUES (?, N'a.csv', N'/x', N'utf-8', N',', N'[]')", pid)
    ent_id = one("INSERT INTO entity (project_id, name, source_kind, csv_file_id, staging_table, target_table) "
                 "OUTPUT INSERTED.id VALUES (?, N'e', 'csv', ?, N'stg_e', N'T')", pid, csv_id)
    lt_id = one("INSERT INTO lookup_type (project_id, name, source_query, target_table, target_key_column, "
                "target_display_column) OUTPUT INSERTED.id VALUES (?, N'l', N'select 1', N'T', N'k', N'd')", pid)
    cur.execute("INSERT INTO lookup_value (lookup_type_id, source_value, status, origin) "
                "VALUES (?, N'v', 'unmapped', 'manual')", lt_id)
    cur.execute("INSERT INTO column_mapping (entity_id, target_table, target_column, kind, lookup_type_id, status, origin) "
                "VALUES (?, N'T', N'c', 'lookup', ?, 'suggested', 'manual')", ent_id, lt_id)
    cur.execute("INSERT INTO run (project_id, entity_id, phase, status) VALUES (?, ?, 'load', 'running')", pid, ent_id)
    cur.execute("INSERT INTO report_notes (project_id) VALUES (?)", pid)
    studio.commit()
    from app.projects import repo

    repo.log_event(studio, pid, "x", {"a": 1})
    tables = ["[connection]", "csv_file", "entity", "lookup_type", "lookup_value", "column_mapping",
              "run", "report_notes", "project_event"]
    for t in tables:
        assert _count(studio, f"SELECT COUNT(*) FROM {t}") >= 1, t
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert _count(studio, "SELECT COUNT(*) FROM project WHERE id=?", pid) == 0
    for t in tables:
        assert _count(studio, f"SELECT COUNT(*) FROM {t}") == 0, t
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_connection_test_reports_failure(client, demo_dbs):
    pid = client.post("/api/projects", json={"name": "Conn"}).json()["id"]
    t = demo_dbs["TridentERP"]
    payload = {"server": t.server, "port": t.port, "database_name": t.database,
               "username": t.username, "password": "definitely-wrong", "trust_cert": True}
    assert client.put(f"/api/projects/{pid}/connections/source", json=payload).status_code == 200
    r = client.post(f"/api/projects/{pid}/connections/source/test")
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert r.json()["message"]
    # good password succeeds against temp copy
    payload["password"] = t.password
    client.put(f"/api/projects/{pid}/connections/source", json=payload)
    r = client.post(f"/api/projects/{pid}/connections/source/test")
    assert r.json()["ok"] is True, r.json()


def test_connection_bad_role_404(client):
    pid = client.post("/api/projects", json={"name": "Role"}).json()["id"]
    assert client.post(f"/api/projects/{pid}/connections/bogus/test").status_code in (404, 422)


def test_password_kept_when_omitted(client, studio):
    from app import crypto
    from app.projects import repo

    pid = client.post("/api/projects", json={"name": "Keep"}).json()["id"]
    before = repo.get_conn_info(studio, pid, "source")
    r = client.put(
        f"/api/projects/{pid}/connections/source",
        json={"server": "other", "port": 1444, "database_name": "Foo", "username": "u"},
    )
    assert r.status_code == 200
    after = repo.get_conn_info(studio, pid, "source")
    assert after.password == before.password
    assert (after.server, after.port, after.database, after.username) == ("other", 1444, "Foo", "u")
    assert crypto.decrypt(
        studio.cursor().execute(
            "SELECT password_enc FROM [connection] WHERE project_id=? AND role='source'", pid
        ).fetchone()[0]
    ) == before.password


def test_events(client, studio):
    from app.projects import repo

    pid = client.post("/api/projects", json={"name": "Ev"}).json()["id"]
    repo.log_event(studio, pid, "thing", {"k": "v"})
    evs = repo.list_events(studio, pid)
    assert evs[0].kind == "thing" and evs[0].detail == {"k": "v"}


def test_destination_change_checks_staging_ownership(client):
    def dest(db):
        return {"server": "sqlserver", "port": 1433, "database_name": db, "username": "sa", "password": "x"}

    a = client.post("/api/projects", json={"name": "Owner"}).json()["id"]
    assert client.put(f"/api/projects/{a}/connections/destination", json=dest("t_shared_dest")).status_code == 200
    assert client.post(f"/api/projects/{a}/entities", json={"name": "Customers"}).status_code == 201
    b = client.post("/api/projects", json={"name": "Mover"}).json()["id"]
    assert client.put(f"/api/projects/{b}/connections/destination", json=dest("t_other_dest")).status_code == 200
    assert client.post(f"/api/projects/{b}/entities", json={"name": "Customers"}).status_code == 201

    # moving B onto A's destination would make both write etl.stg_customers: refused, not saved
    r = client.put(f"/api/projects/{b}/connections/destination", json=dest("T_SHARED_DEST"))
    assert r.status_code == 409, r.text
    assert "stg_customers" in r.json()["detail"] and "Owner" in r.json()["detail"]
    assert client.get(f"/api/projects/{b}").json()["destination"]["database_name"] == "t_other_dest"
    # the source role is never checked, and other destinations are fine
    assert client.put(f"/api/projects/{b}/connections/source", json=dest("t_shared_dest")).status_code == 200
    assert client.put(f"/api/projects/{b}/connections/destination", json=dest("t_third")).status_code == 200
    # re-saving A's own destination (e.g. a new password) is not a conflict with itself
    assert client.put(f"/api/projects/{a}/connections/destination", json=dest("t_shared_dest")).status_code == 200
