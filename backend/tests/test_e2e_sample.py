"""End-to-end: the Trident -> Meridian sample project, driven only through the HTTP API.

The migration runs once per session in the `migrated_sample` fixture (conftest.py) against its
own fresh studio, Trident and Meridian databases (never the demo DBs or the `demo_dbs` copies),
so the destination starts empty and the reject counts are exact.
"""
from app.config import get_settings
from app.sqlserver import ConnInfo, connect, quote_ident

# entity -> manifest keys whose sum is the expected reject count
EXPECTED_REJECTS = {
    "Customers": ["customers_duplicate", "customers_unmapped_terms"],
    "Vendors": [],
    "Products": ["items_unmapped_uom"],
    "SalesOrders": ["so_headers_unmapped_status", "so_headers_bad_date"],
    "SalesOrderLines": ["so_lines_of_rejected_headers", "so_lines_orphan"],
    "PurchaseOrders": [],
    "PurchaseOrderLines": [],
    "InventoryBalances": ["csv_inventory_unknown_sku", "csv_inventory_negative_qty"],
}
EXPECTED_STAGED = {
    "Customers": "customers_total", "Vendors": "vendors_total", "Products": "items_total",
    "SalesOrders": "so_headers_total", "SalesOrderLines": "so_lines_total",
    "PurchaseOrders": "po_headers_total", "PurchaseOrderLines": "po_lines_total",
    "InventoryBalances": "csv_inventory_rows",
}


def _q1(info: ConnInfo, sql: str):
    conn = connect(info)
    try:
        return conn.cursor().execute(sql).fetchone()[0]
    finally:
        conn.close()


def test_full_sample_migration(migrated_sample, sample_client):
    """Steps 1-5 (create, extract, refresh lookups, gate, load) run once in `migrated_sample`;
    this test checks what they observed, then validates and re-loads for idempotency."""
    ms, client = migrated_sample, sample_client
    manifest, meridian, trident, pid = ms.manifest, ms.meridian, ms.trident, ms.project_id

    # 1) the sample project's entities and mapping grids
    entities = ms.entities
    assert [e["name"] for e in entities] == list(EXPECTED_REJECTS)
    by_name = {e["name"]: e for e in entities}
    # each sample grid covers every non-identity column of the entity's primary target
    for e in entities:
        grid = client.get(f"/api/entities/{e['id']}/mappings").json()
        cols = client.get(f"/api/projects/{pid}/destination/tables/{e['target_table']}/columns").json()
        assert [m["target_column"] for m in grid] == [c["name"] for c in cols], e["name"]
        assert {(m["status"], m["origin"]) for m in grid} == {("accepted", "sample")}

    # 2) extract everything
    assert [x["status"] for x in ms.extract_runs] == ["succeeded"] * len(entities), ms.extract_runs

    # before any refresh the load is refused, even with allow_unmapped, naming every type
    assert ms.pre_refresh_gate_status == 409, ms.pre_refresh_gate_body
    assert ms.pre_refresh_gate_body["unrefreshed_types"] == [
        "OrderStatus", "PaymentTerms", "ShippingMethod", "UnitOfMeasure", "Warehouse"]

    # 3) every lookup refreshed by "Refresh all"; sample mappings applied automatically
    assert [x["name"] for x in ms.refresh_all] == [
        "OrderStatus", "PaymentTerms", "ShippingMethod", "UnitOfMeasure", "Warehouse"]
    assert all(x["ok"] and x["total"] > 0 for x in ms.refresh_all), ms.refresh_all
    assert {lk["name"] for lk in ms.lookups} == {
        "PaymentTerms", "UnitOfMeasure", "OrderStatus", "ShippingMethod", "Warehouse"}
    assert ms.unmapped_before_load == {("PaymentTerms", "N90"), ("UnitOfMeasure", "PK6"), ("OrderStatus", "H")}
    assert sum(lk["unmapped_count"] for lk in ms.lookups) == 3

    # 4) the load gate refused while lookups were unmapped
    assert ms.gate_status == 409, ms.gate_body
    assert ms.gate_body["unmapped_count"] == 3 and ms.gate_body["unrefreshed_types"] == []

    # 5) load anyway: unmapped codes become rejects
    assert [x["status"] for x in ms.load_runs] == ["succeeded"] * len(entities), [
        (x["status"], x["error_text"]) for x in ms.load_runs]

    # 6) validation: every entity balances and rejects match the seeded issues
    summary = {row["entity"]: row for row in client.get(f"/api/projects/{pid}/validation").json()}
    for name, keys in EXPECTED_REJECTS.items():
        row = summary[name]
        assert row["balanced"], row
        assert row["staged"] == manifest[EXPECTED_STAGED[name]], (name, row["staged"])
        assert row["rejected"] == sum(manifest[k] for k in keys), (name, row["rejected"])
        assert row["loaded"] == row["staged"] - row["rejected"]

    reasons = {x["reason"] for x in client.get(
        f"/api/entities/{by_name['Customers']['id']}/rejects").json()}
    assert "Unmapped payment term 'N90'" in reasons
    assert any(x.startswith("Duplicate of customer C") for x in reasons)
    reasons = {x["reason"] for x in client.get(
        f"/api/entities/{by_name['SalesOrders']['id']}/rejects").json()}
    assert "Unmapped order status 'H'" in reasons
    assert {"Invalid order date '00000000'", "Invalid order date '20231345'"} <= reasons

    # 7) malformed legacy emails were loaded as NULL rather than rejected
    trident_db = quote_ident(trident.database)
    assert _q1(meridian, f"""
        SELECT COUNT(*) FROM dbo.Customer c
        JOIN {trident_db}.dbo.CUSTMAST t ON LTRIM(RTRIM(t.CM_CUSTNO)) = c.LegacyCode
        WHERE t.CM_EMAIL IS NOT NULL AND t.CM_EMAIL NOT LIKE '%_@_%._%' AND c.Email IS NULL
    """) == manifest["customers_bad_email"]
    # one billing address and one primary contact per loaded customer
    loaded_customers = summary["Customers"]["loaded"]
    assert _q1(meridian, "SELECT COUNT(*) FROM dbo.Customer") == loaded_customers
    assert _q1(meridian, "SELECT COUNT(*) FROM dbo.CustomerAddress") == loaded_customers
    assert _q1(meridian, "SELECT COUNT(*) FROM dbo.Contact WHERE IsPrimary = 1") == loaded_customers
    # inactive products with stock are loaded (and flagged later in the report)
    assert _q1(meridian, """
        SELECT COUNT(DISTINCT p.ProductId) FROM dbo.InventoryBalance b
        JOIN dbo.Product p ON p.ProductId = b.ProductId WHERE p.IsActive = 0
    """) == manifest["items_inactive_with_stock"]

    # 8) idempotency: a second load changes nothing and still balances
    r = client.post(f"/api/projects/{pid}/load", params={"allow_unmapped": "true"})
    assert [x["status"] for x in r.json()] == ["succeeded"] * len(entities)
    assert _q1(meridian, "SELECT COUNT(*) FROM dbo.Customer") == loaded_customers
    summary2 = {row["entity"]: row for row in client.get(f"/api/projects/{pid}/validation").json()}
    for name in EXPECTED_REJECTS:
        assert summary2[name]["balanced"], summary2[name]
        assert summary2[name]["loaded"] == summary[name]["loaded"]

    print(f"\ne2e sample migration (create..load): {ms.elapsed:.1f}s")
    assert ms.elapsed < 180  # a generous bound; the printed time is the metric


def test_sample_project_name_is_made_unique(client, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    from app.demo.sample_project import SAMPLE_NAME

    assert client.post("/api/projects", json={"name": SAMPLE_NAME}).status_code == 201
    r = client.post("/api/demo/sample-project")
    assert r.status_code == 201, r.text
    detail = client.get(f"/api/projects/{r.json()['project_id']}").json()
    assert SAMPLE_NAME == "Trident to Meridian (sample)"  # typeable in confirm dialogs (no arrow)
    assert detail["name"] == f"{SAMPLE_NAME} 2"
    assert len(client.get(f"/api/projects/{detail['id']}/entities").json()) == 8
