import re
from dataclasses import dataclass

import pyodbc

_GO = re.compile(r"^\s*GO\s*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class ConnInfo:
    server: str
    port: int
    database: str
    username: str
    password: str
    trust_cert: bool = True


def connect(info: ConnInfo, autocommit: bool = False, login_timeout: int | None = None) -> pyodbc.Connection:
    parts = [
        "DRIVER={ODBC Driver 18 for SQL Server}",
        f"SERVER={info.server},{info.port}",
        f"DATABASE={info.database}",
        f"UID={info.username}",
        "PWD={" + info.password.replace("}", "}}") + "}",
    ]
    if info.trust_cert:
        parts.append("TrustServerCertificate=yes")
    kwargs = {} if login_timeout is None else {"timeout": login_timeout}
    return pyodbc.connect(";".join(parts), autocommit=autocommit, **kwargs)


def split_batches(sql: str) -> list[str]:
    return [b.strip() for b in _GO.split(sql) if b.strip()]


def run_script(conn, sql: str) -> None:
    cur = conn.cursor()
    for batch in split_batches(sql):
        cur.execute(batch)
        while cur.nextset():
            pass


def strip_sql_terminators(sql: str) -> str:
    """Strip trailing whitespace and ';' so user SQL can be wrapped as a derived table."""
    sql = sql.rstrip()
    while sql.endswith(";"):
        sql = sql[:-1].rstrip()
    return sql


def quote_ident(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def sanitize_column_name(raw: str, taken: set[str]) -> str:
    name = re.sub(r"[^A-Za-z0-9_]+", "_", (raw or "").strip()).strip("_")
    if not name:
        name = "col"
    if name[0].isdigit():
        name = "c_" + name
    name = name[:120]
    folded = {t.lower() for t in taken}
    candidate, n = name, 1
    while candidate.lower() in folded:
        n += 1
        candidate = f"{name}_{n}"
    taken.add(candidate)
    return candidate
