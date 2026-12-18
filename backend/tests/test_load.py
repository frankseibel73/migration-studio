from app.etl.schema import ensure_etl_schema
from app.sqlserver import connect, run_script

_SETUP = """
CREATE TABLE dbo.Target (Code nvarchar(10) PRIMARY KEY, Qty int CHECK (Qty > 0))
GO
CREATE TABLE etl.stg_t (_stg_row_id int IDENTITY(1,1) PRIMARY KEY, Code nvarchar(10) NULL, Qty int NULL)
GO
INSERT INTO etl.stg_t (Code, Qty) VALUES (N'A', 1), (N'B', 0), (N'C', 2)
"""

REJECT_AND_INSERT = """
DECLARE @run_id int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'T', CAST(s._stg_row_id AS nvarchar(100)), N'Qty must be positive'
FROM etl.stg_t s WHERE s.Qty <= 0;
INSERT INTO dbo.Target (Code, Qty)
SELECT s.Code, s.Qty FROM etl.stg_t s
WHERE NOT EXISTS (SELECT 1 FROM etl.rejects r WHERE r.run_id = @run_id
                  AND r.staging_key = CAST(s._stg_row_id AS nvarchar(100)));
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'T', N'dbo.Target', @@ROWCOUNT);
"""

FAILING = """
DECLARE @run_id int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'T', CAST(s._stg_row_id AS nvarchar(100)), N'Qty must be positive'
FROM etl.stg_t s WHERE s.Qty <= 0;
INSERT INTO dbo.Target (Code, Qty) SELECT s.Code, s.Qty FROM etl.stg_t s;
"""

MERGE = """
DECLARE @run_id int = CAST(SESSION_CONTEXT(N'run_id') AS int);
DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);
INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
SELECT @project_id, @run_id, N'T', CAST(s._stg_row_id AS nvarchar(100)), N'Qty must be positive'
FROM etl.stg_t s WHERE s.Qty <= 0;
MERGE dbo.Target AS t
USING (SELECT s.Code, s.Qty FROM etl.stg_t s WHERE s.Qty > 0) AS src
ON t.Code = src.Code
WHEN MATCHED THEN UPDATE SET Qty = src.Qty
WHEN NOT MATCHED THEN INSERT (Code, Qty) VALUES (src.Code, src.Qty);
INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
VALUES (@project_id, @run_id, N'T', N'Target', @@ROWCOUNT);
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


def _project(client, make_db, name="ld"):
    dest = _dest(make_db)
    pid = client.post("/api/projects", json={"name": name}).json()["id"]
    # source also points at the temp destination: never touch the real demo DBs
    for role in ("source", "destination"):
        assert client.put(f"/api/projects/{pid}/connections/{role}", json=_conn_body(dest)).status_code == 200
    return dest, pid


def _entity(client, pid, load_sql, name="T", run_order=0):
    r = client.post(f"/api/projects/{pid}/entities", json={
        "name": name, "run_order": run_order, "source_kind": "sql",
        "extract_sql": "SELECT Code, Qty FROM etl.stg_t;", "load_sql": load_sql,
        "target_table": "dbo.Target"})
    assert r.status_code == 201, r.text
    return r.json()


def _scalar(dest, sql, *args):
    c = connect(dest)
    try:
        return c.cursor().execute(sql, *args).fetchone()[0]
    finally:
        c.close()


def test_load_rejects_and_counts(client, make_db):
    dest, pid = _project(client, make_db)
    e = _entity(client, pid, REJECT_AND_INSERT)
    run = client.post(f"/api/entities/{e['id']}/load").json()
    assert run["status"] == "succeeded", run
    assert (run["rows_loaded"], run["rows_rejected"], run["rows_staged"]) == (2, 1, 3)
    assert run["phase"] == "load"
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 2
    v = client.get(f"/api/projects/{pid}/validation").json()
    assert len(v) == 1
    row = v[0]
    assert row["entity_id"] == e["id"] and row["entity"] == "T"
    assert (row["source_rows"], row["staged"], row["loaded"], row["rejected"]) == (3, 3, 2, 1)
    assert row["balanced"] is True
    assert row["last_load"]["id"] == run["id"] and row["last_extract"] is None
    rej = client.get(f"/api/entities/{e['id']}/rejects").json()
    assert len(rej) == 1 and rej[0]["staging_key"] == "2" and rej[0]["reason"] == "Qty must be positive"


def test_failed_script_rolls_back_everything(client, make_db):
    dest, pid = _project(client, make_db)
    e = _entity(client, pid, FAILING)
    run = client.post(f"/api/entities/{e['id']}/load").json()
    assert run["status"] == "failed"
    assert "CHECK" in run["error_text"]
    assert run["rows_staged"] == 3 and run["rows_loaded"] == 0 and run["rows_rejected"] == 0
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 0
    assert _scalar(dest, "SELECT COUNT(*) FROM etl.rejects WHERE run_id=?", run["id"]) == 0
    v = client.get(f"/api/projects/{pid}/validation").json()[0]
    assert v["balanced"] is False and v["loaded"] == 0 and v["last_load"]["status"] == "failed"
    # no transaction left open on the destination: a fresh connection can read without blocking
    assert _scalar(dest, "SELECT COUNT(*) FROM etl.stg_t") == 3


def test_unmapped_blocks_load(client, make_db):
    dest, pid = _project(client, make_db)
    r = client.post(f"/api/projects/{pid}/lookups", json={
        "name": "Codes", "source_query": "SELECT Code FROM etl.stg_t", "target_table": "dbo.Target",
        "target_key_column": "Code", "target_display_column": "Code"})
    assert r.status_code == 201, r.text
    assert client.post(f"/api/lookups/{r.json()['id']}/refresh").status_code == 200
    e = _entity(client, pid, REJECT_AND_INSERT)
    r = client.post(f"/api/entities/{e['id']}/load")
    assert r.status_code == 409
    assert r.json()["unmapped_count"] == 3 and "detail" in r.json()
    r = client.post(f"/api/projects/{pid}/load")
    assert r.status_code == 409 and r.json()["unmapped_count"] == 3
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 0
    run = client.post(f"/api/entities/{e['id']}/load?allow_unmapped=true").json()
    assert run["status"] == "succeeded", run


def test_unrefreshed_lookup_blocks_load_even_with_allow_unmapped(client, make_db):
    dest, pid = _project(client, make_db)
    for name in ("Zeta", "Alpha"):
        r = client.post(f"/api/projects/{pid}/lookups", json={
            "name": name, "source_query": "SELECT Code FROM etl.stg_t", "target_table": "dbo.Target",
            "target_key_column": "Code", "target_display_column": "Code"})
        assert r.status_code == 201, r.text
    e = _entity(client, pid, REJECT_AND_INSERT)
    for url in (f"/api/entities/{e['id']}/load", f"/api/projects/{pid}/load"):
        for allow in ("false", "true"):
            r = client.post(url, params={"allow_unmapped": allow})
            assert r.status_code == 409, (url, allow, r.text)
            body = r.json()
            assert body["unrefreshed_types"] == ["Alpha", "Zeta"] and body["unmapped_count"] == 0
            assert "Alpha, Zeta" in body["detail"]
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 0
    assert client.get(f"/api/projects/{pid}/status").json()["lookups"] == "warning"
    # refreshing one type is not enough
    alpha = next(lk for lk in client.get(f"/api/projects/{pid}/lookups").json() if lk["name"] == "Alpha")
    assert client.post(f"/api/lookups/{alpha['id']}/refresh").status_code == 200
    r = client.post(f"/api/projects/{pid}/load", params={"allow_unmapped": "true"})
    assert r.status_code == 409 and r.json()["unrefreshed_types"] == ["Zeta"]
    # once every type has values, only the unmapped gate remains and allow_unmapped bypasses it
    assert client.post(f"/api/projects/{pid}/lookups/refresh").status_code == 200
    r = client.post(f"/api/projects/{pid}/load")
    assert r.status_code == 409 and r.json()["unrefreshed_types"] == [] and r.json()["unmapped_count"] == 6
    r = client.post(f"/api/projects/{pid}/load", params={"allow_unmapped": "true"})
    assert r.status_code == 200 and r.json()[0]["status"] == "succeeded", r.text
    assert client.get(f"/api/projects/{pid}/status").json()["lookups"] == "warning"
    for lk in client.get(f"/api/projects/{pid}/lookups").json():
        for v in client.get(f"/api/lookups/{lk['id']}/values").json():
            client.put(f"/api/lookup-values/{v['id']}", json={"status": "ignored"})
    assert client.get(f"/api/projects/{pid}/status").json()["lookups"] == "done"


def test_session_context_ids(client, make_db):
    dest, pid = _project(client, make_db)
    c = connect(dest, autocommit=True)
    c.cursor().execute("CREATE TABLE dbo.ctx (run_id int, project_id int)")
    c.close()
    e = _entity(client, pid, "INSERT INTO dbo.ctx SELECT CAST(SESSION_CONTEXT(N'run_id') AS int), "
                             "CAST(SESSION_CONTEXT(N'project_id') AS int);")
    run = client.post(f"/api/entities/{e['id']}/load").json()
    assert run["status"] == "succeeded", run
    c = connect(dest)
    try:
        assert tuple(c.cursor().execute("SELECT run_id, project_id FROM dbo.ctx").fetchone()) == (run["id"], pid)
    finally:
        c.close()


def test_rerun_idempotent_with_merge(client, make_db):
    dest, pid = _project(client, make_db)
    e = _entity(client, pid, MERGE)
    r1 = client.post(f"/api/entities/{e['id']}/load").json()
    r2 = client.post(f"/api/entities/{e['id']}/load").json()
    assert r1["status"] == r2["status"] == "succeeded", (r1, r2)
    assert r1["id"] != r2["id"]
    # target_table 'Target' in run_log matches entity target 'dbo.Target'
    assert (r2["rows_loaded"], r2["rows_rejected"], r2["rows_staged"]) == (2, 1, 3)
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 2
    v = client.get(f"/api/projects/{pid}/validation").json()[0]
    assert v["balanced"] is True and v["last_load"]["id"] == r2["id"]
    assert client.get(f"/api/entities/{e['id']}/rejects").json()[0]["staging_key"] == "2"
    from app.etl import validation
    from app.studio import studio_conn
    s = studio_conn()
    try:
        assert validation.reject_reasons(s, pid) == [("T", "Qty must be positive", 1)]
    finally:
        s.close()


def test_load_all_stops_on_failure(client, make_db):
    dest, pid = _project(client, make_db)
    _entity(client, pid, "INSERT INTO dbo.Target VALUES (N'Z', 5);", name="First", run_order=1)
    _entity(client, pid, FAILING, name="Second", run_order=2)
    _entity(client, pid, "INSERT INTO dbo.Target VALUES (N'Y', 5);", name="Third", run_order=3)
    # First/Second/Third have their own staging tables (stg_first etc.); create them so only Second fails
    c = connect(dest, autocommit=True)
    for t in ("stg_first", "stg_second", "stg_third"):
        c.cursor().execute(f"SELECT * INTO etl.{t} FROM etl.stg_t")
    c.close()
    runs = client.post(f"/api/projects/{pid}/load").json()
    assert [r["status"] for r in runs] == ["succeeded", "failed"]
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 1


def test_load_missing_inputs_fail_cleanly(client, make_db):
    dest, pid = _project(client, make_db)
    e = _entity(client, pid, "   ")
    run = client.post(f"/api/entities/{e['id']}/load").json()
    assert run["status"] == "failed" and "load SQL" in run["error_text"]
    e2 = _entity(client, pid, "SELECT 1;", name="Nostage")
    run = client.post(f"/api/entities/{e2['id']}/load").json()
    assert run["status"] == "failed"
    assert run["error_text"] == "staging table etl.stg_nostage not found — run extraction first"
    assert client.post("/api/entities/99999/load").status_code == 404


def test_load_template(client, make_db):
    _, pid = _project(client, make_db)
    e = _entity(client, pid, None)
    sql = client.get(f"/api/entities/{e['id']}/template?kind=load").json()["sql"]
    assert sql.startswith("-- Entity: T  |  Staging: etl.stg_t  |  Target: dbo.Target\n")
    assert "N'T', N'dbo.Target', @@ROWCOUNT" in sql and "FROM etl.stg_t s" in sql
    assert client.get(f"/api/entities/{e['id']}/template?kind=bogus").status_code == 400


def test_user_transaction_statements_do_not_crash(client, make_db):
    dest, pid = _project(client, make_db)
    e1 = _entity(client, pid, "INSERT INTO dbo.Target VALUES (N'X', 1);\nCOMMIT;", name="Committer")
    e2 = _entity(client, pid, "BEGIN TRAN;\nBEGIN TRAN;\nINSERT INTO dbo.Target VALUES (N'Y', 1);",
                 name="Nester")
    c = connect(dest, autocommit=True)
    for t in ("stg_committer", "stg_nester"):
        c.cursor().execute(f"SELECT * INTO etl.{t} FROM etl.stg_t")
    c.close()
    for e in (e1, e2):
        run = client.post(f"/api/entities/{e['id']}/load").json()
        assert run["status"] == "succeeded", run
    assert _scalar(dest, "SELECT COUNT(*) FROM dbo.Target") == 2
