import datetime as dt
from decimal import Decimal
from typing import Iterable, Sequence

from ..sqlserver import connect, quote_ident


def sql_type_for(type_code: type, internal_size: int | None, precision: int | None,
                 scale: int | None) -> str:
    if type_code is str:
        n = internal_size or 0
        return "NVARCHAR(MAX)" if n == 0 or n > 4000 else f"NVARCHAR({n})"
    if type_code is bool:  # before int
        return "BIT"
    if type_code is int:
        return "BIGINT"
    if type_code is Decimal:
        p = min(max(precision or 38, 1), 38)
        s = min(max(scale or 0, 0), p)
        return f"DECIMAL({p},{s})"
    if type_code is float:
        return "FLOAT"
    if type_code is dt.datetime:
        return "DATETIME2"
    if type_code is dt.date:
        return "DATE"
    if type_code is dt.time:
        return "TIME"
    if type_code in (bytes, bytearray):
        return "VARBINARY(MAX)"
    return "NVARCHAR(MAX)"


def land_rows(dest, table: str, columns: list[tuple[str, str]], rows: Iterable[Sequence]) -> int:
    """Drop and recreate etl.<table>, then bulk insert rows. Returns the row count."""
    full = f"etl.{quote_ident(table)}"
    cols_ddl = "".join(f", {quote_ident(n)} {t} NULL" for n, t in columns)
    conn = connect(dest)
    try:
        cur = conn.cursor()
        cur.execute(f"IF OBJECT_ID(N'etl.{table.replace(chr(39), chr(39) * 2)}', N'U') IS NOT NULL DROP TABLE {full}")
        cur.execute(f"CREATE TABLE {full} (_stg_row_id INT IDENTITY(1,1) PRIMARY KEY{cols_ddl})")
        total = 0
        if columns:
            ins = (f"INSERT INTO {full} ({', '.join(quote_ident(n) for n, _ in columns)}) "
                   f"VALUES ({', '.join('?' for _ in columns)})")
            cur.fast_executemany = True
            batch: list[tuple] = []
            for r in rows:
                batch.append(tuple(r))
                if len(batch) >= 1000:
                    cur.executemany(ins, batch)
                    total += len(batch)
                    batch = []
            if batch:
                cur.executemany(ins, batch)
                total += len(batch)
        conn.commit()
        return total
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
