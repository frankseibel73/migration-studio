"""Task 11: cleanup (truncate / drop) with two projects sharing one destination database."""
import pytest

from app.cleanup import service
from app.entities import repo as erepo
from app.etl.landing import land_rows
from app.etl.schema import ensure_etl_schema
from app.models import ConnectionIn
from app.projects import repo as prepo
from app.sqlserver import connect


def _q(info, sql, *args):
    conn = connect(info, autocommit=True)
    try:
        return conn.cursor().execute(sql, *args).fetchone()[0]
    finally:
        conn.close()


def _exec(info, sql, *args):
    conn = connect(info, autocommit=True)
    try:
        conn.cursor().execute(sql, *args)
    finally:
        conn.close()


def _project(studio, dest, name, entities):
    pid = prepo.create_project(studio, name, with_demo_connections=False)
    prepo.set_connection(studio, pid, "destination", ConnectionIn(
        server=dest.server, port=dest.port, database_name=dest.database,
        username=dest.username, password=dest.password))
    for n in entities:
        erepo.create_entity(studio, pid, erepo.EntityIn(name=n, target_table="dbo.X"))
    for e in erepo.list_entities(studio, pid):
        land_rows(dest, e.staging_table, [("a", "INT")], [(1,), (2,), (3,)])
    _exec(dest, "INSERT INTO etl.lookup_map (project_id, lookup_type, source_value, target_value) "
                "VALUES (?, 'T', 'a', 'b')", pid)
    _exec(dest, "INSERT INTO etl.rejects (project_id, run_id, entity, reason) VALUES (?, 1, 'E', 'r')", pid)
    _exec(dest, "INSERT INTO etl.run_log (project_id, run_id, entity) VALUES (?, 1, 'E')", pid)
    return pid


@pytest.fixture
def two(studio, make_db):
    dest = make_db("cleanup_dest")
    ensure_etl_schema(dest)
    a = _project(studio, dest, "Proj A", ["Alpha", "Beta"])
    b = _project(studio, dest, "Proj B", ["Gamma", "Delta"])
    return dest, a, b


def _rows(dest, table, pid):
    return _q(dest, f"SELECT COUNT(*) FROM etl.{table} WHERE project_id=?", pid)


def test_confirm_mismatch_422(studio, client, two):
    dest, a, b = two
    with pytest.raises(service.ConfirmationMismatch):
        service.cleanup_project(studio, a, "truncate", "wrong")
    r = client.post(f"/api/projects/{a}/cleanup", json={"mode": "truncate", "confirm": "wrong"})
    assert r.status_code == 422
    assert dest.database not in r.text
    assert _q(dest, "SELECT COUNT(*) FROM etl.stg_alpha") == 3  # nothing happened


def test_destination_missing_409(studio, client):
    pid = prepo.create_project(studio, "NoDest", with_demo_connections=False)
    r = client.post(f"/api/projects/{pid}/cleanup", json={"mode": "drop", "confirm": "x"})
    assert r.status_code == 409


def test_truncate_keeps_tables(studio, two):
    dest, a, b = two
    res = service.cleanup_project(studio, a, "truncate", dest.database)
    assert sorted(res.truncated) == ["stg_alpha", "stg_beta"]
    assert res.dropped == [] and res.schema_dropped is False
    for t in ("stg_alpha", "stg_beta"):
        assert _q(dest, f"SELECT COUNT(*) FROM etl.{t}") == 0
        assert _q(dest, "SELECT OBJECT_ID(?, N'U')", f"etl.{t}") is not None
    for t in ("lookup_map", "rejects", "run_log"):
        assert _rows(dest, t, a) == 0
        assert _rows(dest, t, b) == 1
    assert _q(dest, "SELECT COUNT(*) FROM etl.stg_gamma") == 3
    ev = prepo.list_events(studio, a)[0]
    assert ev.kind == "cleanup"
    assert ev.detail["mode"] == "truncate" and sorted(ev.detail["truncated"]) == ["stg_alpha", "stg_beta"]
    assert ev.detail["dropped"] == [] and ev.detail["schema_dropped"] is False


def test_drop_with_other_project_keeps_schema(studio, two):
    dest, a, b = two
    res = service.cleanup_project(studio, a, "drop", dest.database)
    assert sorted(res.dropped) == ["stg_alpha", "stg_beta"]
    assert res.schema_dropped is False
    assert "Proj B" in res.schema_kept_reason
    assert _q(dest, "SELECT OBJECT_ID(N'etl.stg_alpha', N'U')") is None
    assert _q(dest, "SELECT COUNT(*) FROM etl.stg_gamma") == 3
    assert _q(dest, "SELECT COUNT(*) FROM etl.stg_delta") == 3
    for t in ("lookup_map", "rejects", "run_log"):
        assert _rows(dest, t, a) == 0
        assert _rows(dest, t, b) == 1
    assert prepo.list_events(studio, a)[0].detail["schema_dropped"] is False


def test_drop_last_project_drops_schema(studio, two):
    dest, a, b = two
    service.cleanup_project(studio, a, "drop", dest.database)
    res = service.cleanup_project(studio, b, "drop", dest.database)
    assert res.schema_dropped is True and res.schema_kept_reason is None
    assert _q(dest, "SELECT SCHEMA_ID(N'etl')") is None
    assert prepo.list_events(studio, b)[0].detail["schema_dropped"] is True


def test_drop_missing_staging_tables_is_fine(studio, two):
    dest, a, b = two
    _exec(dest, "DROP TABLE etl.stg_alpha")
    res = service.cleanup_project(studio, a, "drop", dest.database)
    assert res.dropped == ["stg_beta"]


def test_route_returns_result(studio, client, two):
    dest, a, b = two
    r = client.post(f"/api/projects/{a}/cleanup", json={"mode": "drop", "confirm": dest.database})
    assert r.status_code == 200, r.text
    assert r.json()["schema_dropped"] is False
    assert "Proj B" in r.json()["schema_kept_reason"]


def test_delete_project_purges_its_destination_objects(studio, two):
    dest, a, b = two
    prepo.delete_project(studio, a)
    for t in ("stg_alpha", "stg_beta"):
        assert _q(dest, "SELECT OBJECT_ID(?, N'U')", f"etl.{t}") is None
    for t in ("lookup_map", "rejects", "run_log"):
        assert _rows(dest, t, a) == 0
        assert _rows(dest, t, b) == 1
    assert _q(dest, "SELECT COUNT(*) FROM etl.stg_gamma") == 3
    # with A gone, dropping B removes the whole etl schema
    res = service.cleanup_project(studio, b, "drop", dest.database)
    assert res.schema_dropped is True, res


def test_delete_project_keeps_staging_shared_with_another_project(studio, make_db):
    dest = make_db("cleanup_shared")
    ensure_etl_schema(dest)
    a = _project(studio, dest, "Share A", ["Alpha"])
    b = prepo.create_project(studio, "Share B", with_demo_connections=False)
    # a legacy overlap (created before the ownership checks): B also uses etl.stg_alpha
    studio.cursor().execute("INSERT INTO entity (project_id, name, source_kind, staging_table, target_table) "
                            "VALUES (?, N'Alpha', 'sql', N'stg_alpha', N'dbo.X')", b)
    studio.commit()
    prepo.set_connection(studio, b, "destination", ConnectionIn(
        server=dest.server, port=dest.port, database_name=dest.database,
        username=dest.username, password=dest.password))
    prepo.delete_project(studio, a)
    assert _q(dest, "SELECT COUNT(*) FROM etl.stg_alpha") == 3
    assert _rows(dest, "rejects", a) == 0


def test_delete_project_with_unreachable_destination_still_deletes(studio, client):
    pid = prepo.create_project(studio, "Unreachable", with_demo_connections=False)
    prepo.set_connection(studio, pid, "destination", ConnectionIn(
        server="sqlserver", port=1, database_name="nope", username="sa", password="x"))
    erepo.create_entity(studio, pid, erepo.EntityIn(name="E", target_table="dbo.X"))
    assert client.delete(f"/api/projects/{pid}").status_code == 204
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_drop_ignores_and_removes_rows_of_deleted_projects(studio, two):
    dest, a, b = two
    for t, cols in (("lookup_map", "(project_id, lookup_type, source_value, target_value) VALUES (?, 'T', 'x', 'y')"),
                    ("rejects", "(project_id, run_id, entity, reason) VALUES (?, 1, 'E', 'r')"),
                    ("run_log", "(project_id, run_id, entity) VALUES (?, 1, 'E')")):
        _exec(dest, f"INSERT INTO etl.{t} {cols}", 987654)
    service.cleanup_project(studio, a, "drop", dest.database)
    assert _rows(dest, "rejects", 987654) == 0  # orphan rows are removed while checking ownership
    res = service.cleanup_project(studio, b, "drop", dest.database)
    assert res.schema_dropped is True and res.schema_kept_reason is None, res
