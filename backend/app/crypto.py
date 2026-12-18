"""Fernet encryption for stored passwords."""
from cryptography.fernet import Fernet

from .config import get_settings


def _key() -> bytes:
    s = get_settings()
    if s.app_secret_key:
        return s.app_secret_key.encode()
    path = s.data_dir / "secret.key"
    if path.exists():
        return path.read_bytes().strip()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    path.write_bytes(key)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


def encrypt(plain: str) -> str:
    return Fernet(_key()).encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    return Fernet(_key()).decrypt(token.encode()).decode()
