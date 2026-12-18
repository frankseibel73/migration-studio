"""/api/settings and SPA serving of the built frontend."""
from fastapi.testclient import TestClient

from app.main import app, create_app


def test_settings_plan1_ai_disabled():
    r = TestClient(app).get("/api/settings")
    assert r.status_code == 200
    assert r.json() == {"ai_enabled": False, "model": None}


def test_spa_fallback_serves_index_for_client_routes(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    c = TestClient(create_app(web_dir=tmp_path))

    for path in ("/", "/projects/1/source", "/settings"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("text/html")
        assert "<div id=root>" in r.text

    r = c.get("/assets/app.js")
    assert r.status_code == 200 and r.text == "console.log(1)"

    r = c.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}

    r = c.get("/api/no-such-route")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_spa_does_not_escape_web_dir(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("INDEX", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")
    c = TestClient(create_app(web_dir=web))
    r = c.get("/..%2Fsecret.txt")
    assert "SECRET" not in r.text


def test_missing_web_dir_is_skipped(tmp_path):
    c = TestClient(create_app(web_dir=tmp_path / "nope"))
    assert c.get("/projects/1/source").status_code == 404
    assert c.get("/api/settings").json() == {"ai_enabled": False, "model": None}
