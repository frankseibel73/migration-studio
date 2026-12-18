"""Task 11: step status progression on a fresh sample project with private destination."""
import time

from app.config import get_settings
from app.demo.init_dbs import DEMO_DATABASES, create_database_from_files


def _statuses(client, pid):
    r = client.get(f"/api/projects/{pid}/status")
    assert r.status_code == 200, r.text
    return r.json()


def _assert_still_balanced(client, pid):
    rows = client.get(f"/api/projects/{pid}/validation").json()
    assert rows and all(x["balanced"] and x["staged"] == x["loaded"] + x["rejected"] for x in rows), rows
    s = _statuses(client, pid)
    assert s["load"] == "done" and s["cleanup"] == "done", s


def test_status_progression(client, studio, make_db, demo_dbs, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    t0 = time.monotonic()
    dest = make_db("status_dest")
    create_database_from_files(dest.database, DEMO_DATABASES["MeridianERP"], drop_existing=True)
    src = demo_dbs["TridentERP"]

    pid = client.post("/api/demo/sample-project").json()["project_id"]
    for role, info in (("source", src), ("destination", dest)):
        body = {"server": info.server, "port": info.port, "database_name": info.database,
                "username": info.username, "password": info.password}
        assert client.put(f"/api/projects/{pid}/connections/{role}", json=body).status_code == 200

    s = _statuses(client, pid)
    assert s == {"source": "done", "extraction": "todo", "lookups": "warning", "load": "todo",
                 "report": "todo", "cleanup": "todo"}

    assert all(x["status"] == "succeeded" for x in client.post(f"/api/projects/{pid}/extract").json())
    s = _statuses(client, pid)
    # lookup types exist but were never refreshed: that blocks the load
    assert s["extraction"] == "done" and s["lookups"] == "warning" and s["load"] == "todo"

    assert client.post(f"/api/projects/{pid}/lookups/refresh").status_code == 200
    assert _statuses(client, pid)["lookups"] == "warning"  # 3 unmapped values

    r = client.post(f"/api/projects/{pid}/load", params={"allow_unmapped": "true"})
    assert all(x["status"] == "succeeded" for x in r.json()), r.text
    s = _statuses(client, pid)
    assert s["load"] == "done" and s["report"] == "todo" and s["cleanup"] == "todo"

    assert client.get(f"/api/projects/{pid}/report.html").status_code == 200
    assert _statuses(client, pid)["report"] == "done"

    r = client.post(f"/api/projects/{pid}/cleanup", json={"mode": "truncate", "confirm": dest.database})
    assert r.status_code == 200, r.text
    assert _statuses(client, pid)["cleanup"] == "done"
    _assert_still_balanced(client, pid)

    r = client.post(f"/api/projects/{pid}/cleanup", json={"mode": "drop", "confirm": dest.database})
    assert r.status_code == 200 and r.json()["schema_dropped"] is True, r.text
    _assert_still_balanced(client, pid)

    # a newer run makes the cleanup stale again
    client.post(f"/api/projects/{pid}/extract")
    assert _statuses(client, pid)["cleanup"] == "todo"
    print(f"\nstatus progression: {time.monotonic() - t0:.1f}s")


def test_status_empty_project(client):
    pid = client.post("/api/projects", json={"name": "Empty"}).json()["id"]
    s = _statuses(client, pid)
    assert s["extraction"] == "todo" and s["load"] == "todo" and s["lookups"] == "todo"
    assert s["report"] == "todo" and s["cleanup"] == "todo"
    assert client.get("/api/projects/99999/status").status_code == 404


def test_status_never_counts_source_rows(client, monkeypatch):
    from app.etl import validation

    pid = client.post("/api/projects", json={"name": "NoSrcCount"}).json()["id"]
    for n in ("A", "B"):
        r = client.post(f"/api/projects/{pid}/entities",
                        json={"name": n, "extract_sql": "SELECT 1 AS x", "target_table": "dbo.X"})
        assert r.status_code == 201, r.text
    bad = {"server": "203.0.113.1", "port": 1433, "database_name": "x", "username": "u", "password": "p"}
    assert client.put(f"/api/projects/{pid}/connections/source", json=bad).status_code == 200

    def boom(*a, **k):
        raise AssertionError("status must not run source COUNT queries")

    monkeypatch.setattr(validation, "_source_rows", boom)
    t0 = time.monotonic()
    s = _statuses(client, pid)
    assert s["load"] == "todo"
    assert time.monotonic() - t0 < 10
