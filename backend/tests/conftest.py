import os
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest

from app.config import get_settings
from app.sqlserver import ConnInfo, quote_ident
from app.studio import master_conn


# Env vars the session fixture `migrated_sample` overrides while it migrates, as they were when
# the test session started; and the studio DBs it created. Used to check nothing leaks.
_SAMPLE_ENV_KEYS = ("STUDIO_DB", "DATA_DIR")
ORIGINAL_ENV = {k: os.environ.get(k) for k in _SAMPLE_ENV_KEYS}
SAMPLE_STUDIO_DBS: set[str] = set()


@pytest.fixture(autouse=True)
def _fresh_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _never_purge_demo_dbs(monkeypatch):
    """Deleting a project purges its destination's etl objects. Projects created through the API get
    the demo connections, so in tests that purge would reach the real MeridianERP: skip it there."""
    from app.projects import repo as prepo

    real = prepo._purge_destination

    def guarded(conn, project_id):
        info = prepo.get_conn_info(conn, project_id, "destination")
        if info is not None and info.database.casefold() in ("meridianerp", "tridenterp"):
            return
        real(conn, project_id)

    monkeypatch.setattr(prepo, "_purge_destination", guarded)


@pytest.fixture
def make_db():
    """Factory: make_db(prefix) -> ConnInfo for a fresh throwaway database."""
    created: list[str] = []
    s = get_settings()

    def _make(prefix: str) -> ConnInfo:
        name = f"t_{prefix}_{uuid.uuid4().hex[:8]}"
        conn = master_conn()
        try:
            conn.execute(f"CREATE DATABASE {quote_ident(name)}")
        finally:
            conn.close()
        created.append(name)
        return ConnInfo(s.sql_host, s.sql_port, name, s.sql_user, s.sql_password)

    yield _make

    conn = master_conn()
    try:
        for name in created:
            q = quote_ident(name)
            conn.execute(f"ALTER DATABASE {q} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
            conn.execute(f"DROP DATABASE {q}")
    finally:
        conn.close()


@pytest.fixture(scope="session")
def demo_dbs():
    """Session-scoped temp copies of the demo ERPs.

    Yields {"TridentERP": ConnInfo, "MeridianERP": ConnInfo, "manifest": dict}.
    """
    import json

    from app.demo.init_dbs import DEMO_DATABASES, create_database_from_files

    get_settings.cache_clear()
    s = get_settings()
    suffix = uuid.uuid4().hex[:8]
    names: dict[str, str] = {}
    out: dict = {}
    try:
        for demo, files in DEMO_DATABASES.items():
            real = f"t_{demo.lower()}_{suffix}"
            names[demo] = real
            create_database_from_files(real, files, drop_existing=True)
            out[demo] = ConnInfo(s.sql_host, s.sql_port, real, s.sql_user, s.sql_password)
        out["manifest"] = json.loads((s.db_dir / "trident" / "seed_manifest.json").read_text())
        yield out
    finally:
        conn = master_conn()
        try:
            for real in names.values():
                q = quote_ident(real)
                try:
                    conn.execute(f"ALTER DATABASE {q} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                    conn.execute(f"DROP DATABASE {q}")
                except Exception:
                    pass
        finally:
            conn.close()


@pytest.fixture
def studio(make_db, monkeypatch):
    """Temp studio DB with the real studio schema; settings patched so studio_conn() targets it."""
    from app.sqlserver import connect, run_script
    from app.studio import studio_conn

    info = make_db("studio")
    conn = connect(info, autocommit=True)
    try:
        run_script(conn, (get_settings().db_dir / "studio" / "01_schema.sql").read_text(encoding="utf-8"))
    finally:
        conn.close()
    monkeypatch.setenv("STUDIO_DB", info.database)
    get_settings.cache_clear()
    c = studio_conn()
    try:
        yield c
    finally:
        c.close()
        get_settings.cache_clear()


@pytest.fixture
def client(studio):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


# ---------------------------------------------------------------------------
# A completed Trident -> Meridian sample migration, shared by the e2e and report tests.
# ---------------------------------------------------------------------------
@dataclass
class MigratedSample:
    """Client-independent handles to a finished sample migration (steps 1-5 of the e2e flow)."""

    project_id: int
    studio: ConnInfo
    data_dir: Path
    trident: ConnInfo
    meridian: ConnInfo
    manifest: dict
    entities: list[dict]
    extract_runs: list[dict]
    lookups: list[dict]
    unmapped_before_load: set[tuple[str, str]]
    pre_refresh_gate_status: int
    pre_refresh_gate_body: dict
    refresh_all: list[dict]
    gate_status: int
    gate_body: dict
    load_runs: list[dict]
    elapsed: float


def _drop_dbs(names) -> None:
    conn = master_conn()
    try:
        for n in names:
            q = quote_ident(n)
            try:
                conn.execute(f"IF DB_ID(N'{n}') IS NOT NULL "
                             f"ALTER DATABASE {q} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                conn.execute(f"IF DB_ID(N'{n}') IS NOT NULL DROP DATABASE {q}")
            except Exception:
                pass
    finally:
        conn.close()


@pytest.fixture(scope="session")
def migrated_sample(tmp_path_factory):
    """Runs the full sample migration once per session against private temp databases.

    Owns its own studio DB, Trident/Meridian copies and DATA_DIR (which holds the Fernet key
    for stored passwords). STUDIO_DB/DATA_DIR are set only while migrating and are restored
    before the yield; tests re-apply them per test through the `sample_env` fixture.
    """
    import json
    import time

    from fastapi.testclient import TestClient

    from app.demo.init_dbs import DEMO_DATABASES, create_database_from_files
    from app.main import app
    from app.sqlserver import connect, run_script

    saved = {k: os.environ.get(k) for k in _SAMPLE_ENV_KEYS}

    def restore_env():
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()

    suffix = uuid.uuid4().hex[:8]
    studio_db = f"t_sample_studio_{suffix}"
    SAMPLE_STUDIO_DBS.add(studio_db)
    erp_names = {demo: f"t_sample_{demo.lower()}_{suffix}" for demo in DEMO_DATABASES}
    data_dir = tmp_path_factory.mktemp("sample_data")
    get_settings.cache_clear()
    s = get_settings()
    studio_info = ConnInfo(s.sql_host, s.sql_port, studio_db, s.sql_user, s.sql_password)
    try:
        conn = master_conn()
        try:
            conn.execute(f"CREATE DATABASE {quote_ident(studio_db)}")
        finally:
            conn.close()
        conn = connect(studio_info, autocommit=True)
        try:
            run_script(conn, (s.db_dir / "studio" / "01_schema.sql").read_text(encoding="utf-8"))
        finally:
            conn.close()
        for demo, files in DEMO_DATABASES.items():
            create_database_from_files(erp_names[demo], files, drop_existing=True)
        erps = {demo: ConnInfo(s.sql_host, s.sql_port, n, s.sql_user, s.sql_password)
                for demo, n in erp_names.items()}
        manifest = json.loads((s.db_dir / "trident" / "seed_manifest.json").read_text())

        os.environ["STUDIO_DB"] = studio_db
        os.environ["DATA_DIR"] = str(data_dir)
        get_settings.cache_clear()
        client = TestClient(app)
        t0 = time.monotonic()

        # 1) create the sample project, then point it at the private databases
        r = client.post("/api/demo/sample-project")
        assert r.status_code == 201, r.text
        pid = r.json()["project_id"]
        for role, info in (("source", erps["TridentERP"]), ("destination", erps["MeridianERP"])):
            body = {"server": info.server, "port": info.port, "database_name": info.database,
                    "username": info.username, "password": info.password}
            assert client.put(f"/api/projects/{pid}/connections/{role}", json=body).status_code == 200
        entities = client.get(f"/api/projects/{pid}/entities").json()

        # 2) extract everything
        extract_runs = client.post(f"/api/projects/{pid}/extract").json()

        # loading before the lookups were refreshed is refused, even with allow_unmapped
        pre_gate = client.post(f"/api/projects/{pid}/load", params={"allow_unmapped": "true"})

        # 3) refresh every lookup ("Refresh all"); sample mappings are applied automatically
        rr = client.post(f"/api/projects/{pid}/lookups/refresh")
        assert rr.status_code == 200, rr.text
        refresh_all = rr.json()
        lookups = client.get(f"/api/projects/{pid}/lookups").json()
        unmapped = {
            (lk["name"], v["source_value"])
            for lk in lookups
            for v in client.get(f"/api/lookups/{lk['id']}/values").json()
            if v["status"] == "unmapped"
        }

        # 4) the load gate, then 5) load anyway: unmapped codes become rejects
        gate = client.post(f"/api/projects/{pid}/load")
        r = client.post(f"/api/projects/{pid}/load", params={"allow_unmapped": "true"})
        assert r.status_code == 200, r.text
        elapsed = time.monotonic() - t0

        # Restore before yielding: the env must not leak into tests that don't use `sample_env`.
        restore_env()
        assert {k: os.environ.get(k) for k in _SAMPLE_ENV_KEYS} == saved
        yield MigratedSample(
            project_id=pid, studio=studio_info, data_dir=data_dir,
            trident=erps["TridentERP"], meridian=erps["MeridianERP"], manifest=manifest,
            entities=entities, extract_runs=extract_runs, lookups=lookups,
            unmapped_before_load=unmapped, pre_refresh_gate_status=pre_gate.status_code,
            pre_refresh_gate_body=pre_gate.json(), refresh_all=refresh_all, gate_status=gate.status_code, gate_body=gate.json(),
            load_runs=r.json(), elapsed=elapsed,
        )
    finally:
        restore_env()  # failure path (a no-op if already restored before the yield)
        _drop_dbs([studio_db, *erp_names.values()])


@pytest.fixture
def sample_env(migrated_sample, monkeypatch):
    """Points settings (studio DB, data dir) at the migrated sample for the current test."""
    monkeypatch.setenv("STUDIO_DB", migrated_sample.studio.database)
    monkeypatch.setenv("DATA_DIR", str(migrated_sample.data_dir))
    get_settings.cache_clear()
    yield migrated_sample
    get_settings.cache_clear()


@pytest.fixture
def sample_client(sample_env):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


@pytest.fixture
def sample_studio(sample_env):
    from app.studio import studio_conn

    c = studio_conn()
    try:
        yield c
    finally:
        c.close()
