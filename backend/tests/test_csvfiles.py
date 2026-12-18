import pytest

from app.source.csvfiles import CsvError, parse_csv


def test_bom_utf8():
    d = parse_csv(b"\xef\xbb\xbfWarehouse,Item #\nDallas DC,A1\n")
    assert d.original_headers == ["Warehouse", "Item #"]
    assert d.columns == ["Warehouse", "Item"]
    assert d.encoding == "utf-8-sig"
    assert d.rows == [["Dallas DC", "A1"]]


def test_cp1252_fallback():
    d = parse_csv("Name\nCaf\xe9\n".encode("cp1252"))
    assert d.rows[0][0] == "Café"
    assert d.encoding == "cp1252"


def test_semicolon_and_blank_and_duplicate_headers():
    d = parse_csv(b"a;;a\n1;2;3\n")
    assert d.columns == ["a", "col", "a_2"]
    assert d.delimiter == ";"


def test_empty_cells_none_and_short_rows_padded():
    d = parse_csv(b"a,b,c\n1,,3\n4\n")
    assert d.rows == [["1", None, "3"], ["4", None, None]]


def test_ragged_row_errors():
    with pytest.raises(CsvError, match="row 3 has 3 fields, expected 2"):
        parse_csv(b"a,b\n1,2\n1,2,3\n")


def test_demo_csv_and_upload_roundtrip(client, tmp_path, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    pid = client.post("/api/projects", json={"name": "csvp"}).json()["id"]
    raw = (get_settings().db_dir / "csv" / "warehouse_counts.csv").read_bytes()
    r = client.post(f"/api/projects/{pid}/csv", files={"file": ("warehouse_counts.csv", raw, "text/csv")})
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["columns"][:2] == ["Warehouse", "Item"]
    assert f["row_count"] > 0
    assert (tmp_path / "uploads" / str(pid)).is_dir()
    assert [x["id"] for x in client.get(f"/api/projects/{pid}/csv").json()] == [f["id"]]
    pv = client.get(f"/api/csv/{f['id']}/preview").json()
    assert pv["columns"] == f["columns"] and len(pv["rows"]) > 0

    bad = client.post(f"/api/projects/{pid}/csv", files={"file": ("x.csv", b"a,b\n1,2,3\n", "text/csv")})
    assert bad.status_code == 400

    assert client.delete(f"/api/csv/{f['id']}").status_code == 204
    assert list((tmp_path / "uploads" / str(pid)).iterdir()) == []
    assert client.get(f"/api/csv/{f['id']}/preview").status_code == 404


def test_delete_referenced_csv_conflicts(client, studio, tmp_path, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    pid = client.post("/api/projects", json={"name": "csvref"}).json()["id"]
    f = client.post(f"/api/projects/{pid}/csv", files={"file": ("a.csv", b"a\n1\n", "text/csv")}).json()
    studio.cursor().execute(
        "INSERT INTO entity (project_id,name,source_kind,csv_file_id,staging_table,target_table) "
        "VALUES (?,?,?,?,?,?)", pid, "e", "csv", f["id"], "stg_e", "t")
    studio.commit()
    assert client.delete(f"/api/csv/{f['id']}").status_code == 409
