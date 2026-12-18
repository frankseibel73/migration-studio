import pyodbc

from .config import get_settings
from .sqlserver import ConnInfo, connect


def _info(database: str) -> ConnInfo:
    s = get_settings()
    return ConnInfo(s.sql_host, s.sql_port, database, s.sql_user, s.sql_password)


def master_conn() -> pyodbc.Connection:
    return connect(_info("master"), autocommit=True)


def studio_conn() -> pyodbc.Connection:
    return connect(_info(get_settings().studio_db))
