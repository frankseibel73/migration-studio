from app.etl import validation
from app.studio import studio_conn
from test_load import REJECT_AND_INSERT, _entity, _project


def test_summary_before_load_and_bad_source_sql(client, make_db):
    _, pid = _project(client, make_db)
    good = _entity(client, pid, REJECT_AND_INSERT)
    bad = client.post(f"/api/projects/{pid}/entities", json={
        "name": "Bad", "run_order": 5, "source_kind": "sql", "extract_sql": "SELECT * FROM NOPE",
        "target_table": "dbo.Target"}).json()
    rows = client.get(f"/api/projects/{pid}/validation").json()
    assert [r["entity_id"] for r in rows] == [good["id"], bad["id"]]
    g, b = rows
    assert (g["source_rows"], g["staged"], g["loaded"], g["rejected"]) == (3, 3, 0, 0)
    assert g["balanced"] is False and g["last_load"] is None
    assert b["source_rows"] is None and b["staged"] == 0 and b["balanced"] is False
    assert client.get(f"/api/entities/{good['id']}/rejects").json() == []
    assert client.get("/api/projects/99999/validation").status_code == 404
    assert client.get("/api/entities/99999/rejects").status_code == 404


def test_summary_csv_source_rows(client, make_db, tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    _, pid = _project(client, make_db)
    raw = b"Code,Qty\nA,1\nB,2\n"
    f = client.post(f"/api/projects/{pid}/csv", files={"file": ("x.csv", raw, "text/csv")})
    assert f.status_code in (200, 201), f.text
    e = client.post(f"/api/projects/{pid}/entities", json={
        "name": "Csv", "source_kind": "csv", "csv_file_id": f.json()["id"],
        "target_table": "dbo.Target"}).json()
    row = [r for r in client.get(f"/api/projects/{pid}/validation").json() if r["entity_id"] == e["id"]][0]
    assert row["source_rows"] == 2


def test_rejects_use_latest_load_run(client, make_db):
    _, pid = _project(client, make_db)
    e = _entity(client, pid, REJECT_AND_INSERT)
    client.post(f"/api/entities/{e['id']}/load")
    e["load_sql"] = "SELECT 1;"
    assert client.put(f"/api/entities/{e['id']}", json=e).status_code == 200
    run = client.post(f"/api/entities/{e['id']}/load").json()
    assert run["status"] == "succeeded"
    s = studio_conn()
    try:
        assert validation.rejects_for(s, pid, e["id"]) == []
        assert validation.reject_reasons(s, pid) == []
    finally:
        s.close()
