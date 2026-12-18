from app import crypto
from app.config import get_settings
import pytest


@pytest.fixture(autouse=True)
def _reset_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("APP_SECRET_KEY", "")
    get_settings.cache_clear()
    token = crypto.encrypt("s3cret!")
    assert token != "s3cret!"
    assert crypto.decrypt(token) == "s3cret!"


def test_key_file_created_when_env_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("APP_SECRET_KEY", "")
    get_settings.cache_clear()
    assert not (tmp_path / "secret.key").exists()
    token = crypto.encrypt("abc")
    assert (tmp_path / "secret.key").exists()
    get_settings.cache_clear()
    assert crypto.decrypt(token) == "abc"


def test_env_key_used(monkeypatch, tmp_path):
    from cryptography.fernet import Fernet

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("APP_SECRET_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    assert crypto.decrypt(crypto.encrypt("x")) == "x"
    assert not (tmp_path / "secret.key").exists()
