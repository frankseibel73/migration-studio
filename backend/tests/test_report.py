"""Task 10: the shareable HTML migration report."""
import re
from datetime import datetime, timezone

import pytest
from markupsafe import Markup

from app.config import get_settings
from app.projects import repo as prepo
from app.report.builder import (ReportNotes, build_report_html, get_notes, put_notes, render_notes, slugify,
                                summarize_reasons)

GEN_AT = datetime(2026, 12, 17, 23, 30, tzinfo=timezone.utc)


# ---- pure helpers ---------------------------------------------------------------------------

def test_render_notes_paragraphs_and_bullets():
    out = render_notes("First para\nstill first.\n\nSecond <b>bold</b>\n\n- one\n- two & three")
    assert isinstance(out, Markup)
    assert out == ("<p>First para\nstill first.</p>\n<p>Second &lt;b&gt;bold&lt;/b&gt;</p>\n"
                   "<ul><li>one</li><li>two &amp; three</li></ul>")


def test_render_notes_mixed_block_and_empty():
    assert render_notes("") == ""
    assert render_notes("   \n\n ") == ""
    out = render_notes("Intro line\n- a\n- b\ntrailing")
    assert out == "<p>Intro line</p>\n<ul><li>a</li><li>b</li></ul>\n<p>trailing</p>"
    assert render_notes("**not bold** [x](http://y)") == "<p>**not bold** [x](http://y)</p>"


@pytest.mark.parametrize("name,slug", [
    ("Trident → Meridian (sample)", "trident-meridian-sample"),
    ("Trident to Meridian (sample)", "trident-to-meridian-sample"),
    ("  ACME  Corp!! 2026 ", "acme-corp-2026"),
    ("---", "project"),
])
def test_slugify(name, slug):
    assert slugify(name) == slug


def test_summarize_reasons_groups_ids_but_keeps_codes():
    raw = [
        ("SalesOrders", "Unmapped order status 'H'", 6),
        ("SalesOrders", "Invalid order date '00000000'", 4),
        ("SalesOrders", "Invalid order date '20231345'", 4),
        ("SalesOrderLines", "Parent order 50154 not loaded", 2),
        ("SalesOrderLines", "Parent order 90001 not loaded", 1),
        ("InventoryBalances", "Negative quantity -13", 2),
        ("InventoryBalances", "Negative quantity -14", 1),
        ("InventoryBalances", "Unknown product 'SKU-1'", 1),
        ("InventoryBalances", "Unknown product 'SKU-2'", 1),
        ("InventoryBalances", "Unknown product 'SKU-3'", 1),
        ("InventoryBalances", "Unknown product 'SKU-4'", 1),
        ("Customers", "Duplicate of customer C0007", 1),
    ]
    out = summarize_reasons(raw)
    assert [(x.entity, x.reason, x.rows, x.variants) for x in out] == [
        ("SalesOrders", "Unmapped order status 'H'", 6, 1),
        ("InventoryBalances", "Unknown product '…'", 4, 4),
        ("SalesOrders", "Invalid order date '00000000'", 4, 1),
        ("SalesOrders", "Invalid order date '20231345'", 4, 1),
        ("InventoryBalances", "Negative quantity …", 3, 2),
        ("SalesOrderLines", "Parent order … not loaded", 3, 2),
        ("Customers", "Duplicate of customer C0007", 1, 1),
    ]
    assert sum(x.rows for x in out) == sum(n for *_, n in raw)


# ---- notes persistence ----------------------------------------------------------------------

def test_notes_roundtrip(studio):
    pid = prepo.create_project(studio, "Notes P", with_demo_connections=False)
    assert get_notes(studio, pid) == ReportNotes(executive_summary="", risks="")
    put_notes(studio, pid, ReportNotes(executive_summary="Sum", risks="- r1"))
    put_notes(studio, pid, ReportNotes(executive_summary="Sum 2", risks="- r2"))
    assert get_notes(studio, pid) == ReportNotes(executive_summary="Sum 2", risks="- r2")


def test_notes_routes(client):
    pid = client.post("/api/projects", json={"name": "Notes R"}).json()["id"]
    assert client.get(f"/api/projects/{pid}/report/notes").json() == {"executive_summary": "", "risks": ""}
    r = client.put(f"/api/projects/{pid}/report/notes", json={"executive_summary": "Hi", "risks": "- x"})
    assert r.status_code == 200, r.text
    assert client.get(f"/api/projects/{pid}/report/notes").json() == {"executive_summary": "Hi", "risks": "- x"}
    assert client.get("/api/projects/999999/report/notes").status_code == 404
    assert client.get("/api/projects/999999/report.html").status_code == 404


def test_report_for_empty_project_renders(studio):
    pid = prepo.create_project(studio, "Empty one", with_demo_connections=False)
    html = build_report_html(studio, pid, GEN_AT)
    assert "Empty one" in html and "Sign-off" in html


# ---- the sample migration's report ---------------------------------------------------------

@pytest.fixture
def sample_html(sample_studio, migrated_sample):
    return build_report_html(sample_studio, migrated_sample.project_id, GEN_AT)


def test_report_self_contained(sample_html):
    low = sample_html.lower()
    assert "http://" not in low and "https://" not in low
    assert "<script" not in low
    assert "<link" not in low and "@import" not in low
    assert "<style>" in low and "@media print" in low


def test_report_has_counts_and_unmapped(sample_html, migrated_sample, sample_studio):
    from app.etl.validation import validation_summary

    for e in migrated_sample.entities:
        assert e["name"] in sample_html
    assert "N90" in sample_html and "PK6" in sample_html
    assert re.search(r'class="[^"]*\bunmapped\b', sample_html)
    for row in validation_summary(sample_studio, migrated_sample.project_id):
        assert f"{row.loaded:,}" in sample_html
    # sections in the required order
    heads = ["Environment", "Executive summary", "Migration results", "Lookup mappings",
             "Column mappings", "Rejects", "Risks and open items", "Run timeline", "Sign-off"]
    pos = [sample_html.index(f">{h}") for h in heads]
    assert pos == sorted(pos)
    # automatic risk items
    assert "inactive" in sample_html.lower()
    assert migrated_sample.meridian.database in sample_html


def test_report_never_leaks_password(sample_html, migrated_sample):
    pw = get_settings().sql_password
    assert pw and pw not in sample_html
    assert migrated_sample.meridian.password not in sample_html
    assert "password" not in sample_html.lower()


def test_notes_escaped(sample_studio, migrated_sample):
    pid = migrated_sample.project_id
    old = get_notes(sample_studio, pid)
    put_notes(sample_studio, pid, ReportNotes(executive_summary="<script>alert(1)</script>",
                                              risks="- <img src=x onerror=alert(1)>"))
    try:
        html = build_report_html(sample_studio, pid, GEN_AT)
    finally:
        put_notes(sample_studio, pid, old)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x" not in html
    assert "<li>&lt;img src=x onerror=alert(1)&gt;</li>" in html


def test_download_headers(sample_client, sample_studio, migrated_sample):
    pid = migrated_sample.project_id
    before = [e for e in prepo.list_events(sample_studio, pid) if e.kind == "report_generated"]
    r = sample_client.get(f"/api/projects/{pid}/report.html")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/html")
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    assert r.headers["content-disposition"] == (
        f'attachment; filename="trident-to-meridian-sample-migration-report-{today}.html"')
    assert "Migration results" in r.text
    after = [e for e in prepo.list_events(sample_studio, pid) if e.kind == "report_generated"]
    assert len(after) == len(before) + 1

    p = sample_client.get(f"/api/projects/{pid}/report/preview")
    assert p.status_code == 200
    assert p.headers["content-type"].startswith("text/html")
    assert "attachment" not in p.headers.get("content-disposition", "")
    assert len([e for e in prepo.list_events(sample_studio, pid) if e.kind == "report_generated"]) == len(after)
