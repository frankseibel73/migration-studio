import csv
import io
import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from ..config import get_settings
from ..sqlserver import sanitize_column_name


class CsvError(Exception):
    pass


@dataclass
class CsvData:
    encoding: str
    delimiter: str
    original_headers: list[str]
    columns: list[str]
    rows: list[list[str | None]]


class CsvFileRecord(BaseModel):
    id: int
    original_name: str
    columns: list[str]
    row_count: int
    encoding: str
    delimiter: str


class CsvFileNotFound(Exception):
    pass


class CsvFileInUse(Exception):
    pass


def parse_csv(data: bytes) -> CsvData:
    try:
        text, encoding = data.decode("utf-8-sig"), "utf-8-sig"
    except UnicodeDecodeError:
        text, encoding = data.decode("cp1252", errors="replace"), "cp1252"
    delimiter = ","
    try:
        delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        pass
    all_rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    all_rows = [r for r in all_rows if r]  # skip fully blank lines
    if not all_rows:
        raise CsvError("file is empty")
    headers = all_rows[0]
    taken: set[str] = set()
    columns = [sanitize_column_name(h, taken) for h in headers]
    n = len(headers)
    rows: list[list[str | None]] = []
    for i, r in enumerate(all_rows[1:], start=2):
        if len(r) > n:
            raise CsvError(f"row {i} has {len(r)} fields, expected {n}")
        rows.append([(c if c != "" else None) for c in r] + [None] * (n - len(r)))
    return CsvData(encoding, delimiter, headers, columns, rows)


def _record(r) -> CsvFileRecord:
    cols = json.loads(r[2])["columns"]
    return CsvFileRecord(id=r[0], original_name=r[1], columns=cols, row_count=r[3],
                         encoding=r[4], delimiter=r[5])


_SEL = "SELECT id, original_name, columns_json, row_count, encoding, delimiter FROM csv_file"


def save_upload(conn, project_id: int, filename: str, data: bytes) -> CsvFileRecord:
    parsed = parse_csv(data)
    d = get_settings().data_dir / "uploads" / str(project_id)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{uuid.uuid4().hex}.csv"
    path.write_bytes(data)
    try:
        cur = conn.cursor()
        row = cur.execute(
            "INSERT INTO csv_file (project_id, original_name, stored_path, encoding, delimiter, "
            "columns_json, row_count) OUTPUT INSERTED.id VALUES (?,?,?,?,?,?,?)",
            project_id, filename[:260], str(path), parsed.encoding, parsed.delimiter,
            json.dumps({"original": parsed.original_headers, "columns": parsed.columns}),
            len(parsed.rows),
        ).fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        path.unlink(missing_ok=True)
        raise
    return CsvFileRecord(id=int(row[0]), original_name=filename[:260], columns=parsed.columns,
                         row_count=len(parsed.rows), encoding=parsed.encoding,
                         delimiter=parsed.delimiter)


def list_csv_files(conn, project_id: int) -> list[CsvFileRecord]:
    rows = conn.cursor().execute(_SEL + " WHERE project_id=? ORDER BY id", project_id).fetchall()
    return [_record(r) for r in rows]


def get_csv_file(conn, file_id: int) -> CsvFileRecord:
    r = conn.cursor().execute(_SEL + " WHERE id=?", file_id).fetchone()
    if r is None:
        raise CsvFileNotFound(file_id)
    return _record(r)


def load_csv_file(conn, file_id: int) -> CsvData:
    r = conn.cursor().execute("SELECT stored_path FROM csv_file WHERE id=?", file_id).fetchone()
    if r is None:
        raise CsvFileNotFound(file_id)
    return parse_csv(Path(r[0]).read_bytes())


def delete_csv_file(conn, file_id: int) -> None:
    cur = conn.cursor()
    r = cur.execute("SELECT stored_path FROM csv_file WHERE id=?", file_id).fetchone()
    if r is None:
        raise CsvFileNotFound(file_id)
    if cur.execute("SELECT 1 FROM entity WHERE csv_file_id=?", file_id).fetchone():
        raise CsvFileInUse(file_id)
    cur.execute("DELETE FROM csv_file WHERE id=?", file_id)
    conn.commit()
    Path(r[0]).unlink(missing_ok=True)
