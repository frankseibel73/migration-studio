# Migration Studio — Plan 1: Core Pipeline (no AI) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Dockerized web tool that migrates the fictional Trident ERP (SQL Server + CSV) into the fictional Meridian Cloud ERP through six steps — Source, Extraction, Lookups, Load, Report, Cleanup — with saved projects and a ready-made sample project. AI features come in Plan 2.

**Architecture:** One FastAPI app (Python 3.12) serves a JSON API under `/api` and the built React SPA. All databases live in one SQL Server 2022 container: `TridentERP` (source), `MeridianERP` (destination, holds the `etl` schema), `MigrationStudio` (tool metadata). Extraction streams source result sets into `etl.stg_*` tables; load scripts are T-SQL run in the destination inside one transaction per script.

**Tech Stack:** Python 3.12, FastAPI, pyodbc + ODBC Driver 18, pydantic-settings, cryptography (Fernet), Jinja2, PyYAML, pytest + httpx; React 18 + TypeScript + Vite, React Router, TanStack Query, @monaco-editor/react (bundled locally), Vitest + Testing Library; Docker Compose, `mcr.microsoft.com/mssql/server:2022-latest`.

**Spec:** `docs/superpowers/specs/2026-12-17-data-migration-tool-design.md`

## Global Constraints

- Starting it takes only `docker compose up`; the only thing the demo machine needs is Docker. No host Python/ODBC/Node is needed to run it or its tests.
- Both demo ERPs are fictional: "Trident ERP v4" and "Meridian Cloud ERP". They must not use any real product names or branding.
- All custom scripts are T-SQL.
- No authentication, users or roles. Sources are SQL Server or CSV only, and the destination is SQL Server only.
- Demo scale is up to tens of thousands of rows per table. A full sample migration must run in seconds.
- Passwords are encrypted at rest (Fernet). The `ANTHROPIC_API_KEY` is never stored or displayed. Plan 1 doesn't use it.
- The `etl` schema lives in the destination and holds `stg_<entity>` tables plus the fixed tables `lookup_map`, `rejects` and `run_log`.
- A load script runs in **one transaction**. If it errors, the whole script rolls back and the run is marked `failed` with the SQL error text.
- Every destructive action (cleanup, demo reset) needs typed confirmation.
- The UI must look deliberate and professional in a screen-share, not like a generic admin template.
- The app listens on port **8080** and SQL Server on **1433**.

## Review Focus

1. **CSV quirks.** These include a UTF-8 BOM, Windows-1252 bytes, headers with spaces or `#`, duplicate or blank headers, and `;` delimiters. The file should land with safe, unique column names and nothing silently dropped. The test is in Task 4.
2. **Re-running extraction after the source query changes columns.** The staging table is rebuilt to the new shape with no leftover rows or columns. The test is in Task 5.
3. **A load script that fails partway**, for example on an FK violation after rejects were already inserted. Nothing persists, not even rejects, and the run shows the SQL error. The test is in Task 8.
4. **Lookup values with trailing spaces, different case or NULL.** `'N30  '` and `'N30'` are one value. NULL is never offered as a mappable value. Rows with NULL codes become load rejects, not crashes. The test is in Task 6.
5. **Two projects on the same destination database.** One project's cleanup must not touch the other project's staging tables or `etl` rows. Creating an entity whose staging table another project already owns is refused. The tests are in Tasks 5 and 11.

---

## File Structure

```
docker-compose.yml            app, sqlserver, db-init, test (profile "test")
Dockerfile                    stages: web (node build) → base (python + msodbcsql18) → dev (+pytest) → runtime
.env.example                  MSSQL_SA_PASSWORD, APP_SECRET_KEY (optional), ANTHROPIC_API_KEY (Plan 2)
README.md                     run, test, 5-minute demo script
db/
  seedgen/generate.py         deterministic (random.Random(42)) generator → trident/02_seed.sql, trident/seed_manifest.json, csv/warehouse_counts.csv
  trident/01_schema.sql  02_seed.sql  seed_manifest.json
  meridian/01_schema.sql 02_reference.sql
  studio/01_schema.sql
  csv/warehouse_counts.csv
backend/
  pyproject.toml
  app/
    main.py                   FastAPI app, routers, SPA static mount, /api/health, /api/settings
    config.py                 Settings
    sqlserver.py              ConnInfo, connect, split_batches, run_script, quote_ident, sanitize_column_name
    studio.py                 studio_conn(), master_conn()
    crypto.py                 encrypt/decrypt
    models.py                 shared pydantic models
    projects/{repo,routes,status}.py
    source/{introspect,csvfiles,routes}.py
    entities/{repo,routes}.py
    etl/{schema,landing,extract,load,validation,runs}.py + etl/routes.py
    lookups/{repo,routes}.py
    mapping/{repo,routes}.py
    report/{builder,routes}.py + report/templates/report.html.j2
    cleanup/{service,routes}.py
    demo/{init_dbs,sample_project,routes}.py + demo/sample/{project.yaml,extract/*.sql,load/*.sql}
  tests/ conftest.py + test_<module>.py
frontend/
  package.json vite.config.ts tsconfig.json index.html
  src/ main.tsx App.tsx api/client.ts api/types.ts styles/tokens.css
       pages/{ProjectList,ProjectWorkspace,Settings}.tsx
       steps/{SourceStep,ExtractionStep,LookupsStep,LoadStep,ReportStep,CleanupStep}.tsx
       components/{Stepper,SqlEditor,DataGrid,RunBadge,ConfirmDialog,EntityList}.tsx
       test/*.test.tsx
```

---

### Task 1: Scaffold, containers, test harness

**Files:**
- Create: `docker-compose.yml`, `Dockerfile`, `.env.example`, `.gitignore`, `backend/pyproject.toml`, `backend/app/{__init__,main,config,sqlserver,studio}.py`, `backend/tests/{conftest,test_sqlserver,test_health}.py`

**Interfaces:**
- Produces:
  - `config.Settings` (pydantic-settings): `sql_host="sqlserver"`, `sql_port=1433`, `sql_user="sa"`, `sql_password` (env `MSSQL_SA_PASSWORD`), `studio_db="MigrationStudio"`, `data_dir=Path("/data")`, `db_dir=Path("/srv/db")`, `app_secret_key: str|None`, `anthropic_api_key: str|None`. `get_settings() -> Settings` (lru_cache).
  - `sqlserver.ConnInfo` dataclass: `server, port, database, username, password, trust_cert=True`.
  - `sqlserver.connect(info: ConnInfo, autocommit: bool = False) -> pyodbc.Connection` (ODBC Driver 18, `TrustServerCertificate=yes` when trust_cert).
  - `sqlserver.split_batches(sql: str) -> list[str]` splits on lines matching `^\s*GO\s*$` (case-insensitive) and drops empty batches.
  - `sqlserver.run_script(conn, sql: str) -> None` executes each batch, then loops `while cursor.nextset(): pass` so errors in later statements raise.
  - `sqlserver.quote_ident(name: str) -> str` gives `[name]` with `]` doubled.
  - `studio.master_conn() -> pyodbc.Connection` (autocommit, master) and `studio.studio_conn() -> pyodbc.Connection` (studio_db).
  - Test fixtures in `conftest.py`: `make_db` is a factory `(prefix: str) -> ConnInfo` that creates `t_<prefix>_<8 hex>` and drops it at teardown (`ALTER DATABASE … SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE`).

- [ ] **Step 1: Write the compose and Docker files.**
  - The `sqlserver` service uses `mcr.microsoft.com/mssql/server:2022-latest` with `ACCEPT_EULA=Y` and `MSSQL_SA_PASSWORD` taken from `.env`, defaulting to `Migr8tion!Demo`. It has a named volume and a healthcheck: `/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$$MSSQL_SA_PASSWORD" -Q "SELECT 1"`.
  - `db-init` uses the runtime image with `command: python -m app.demo.init_dbs --if-missing`, `depends_on: sqlserver: service_healthy` and `restart: "no"`. Until Task 2 creates that module, use a placeholder command.
  - `app` runs the runtime image as `uvicorn app.main:app --host 0.0.0.0 --port 8080`, depends on `db-init: service_completed_successfully`, and mounts volume `appdata:/data`.
  - `test` uses `profiles: [test]` and the `dev` stage, mounts `./backend:/srv/backend` and `./db:/srv/db`, uses working dir `/srv/backend` and depends on a healthy sqlserver.
  - The Dockerfile installs `msodbcsql18` from the Microsoft Debian 12 apt repo on `python:3.12-slim-bookworm`, then copies `db/` to `/srv/db`. The `web` stage is added in Task 12.
- [ ] **Step 2: Write failing tests.**
  - `test_health.py::test_health_ok`: `TestClient(app).get("/api/health")` returns 200 and `{"status":"ok","database":"ok"}`.
  - `test_sqlserver.py::test_split_batches` asserts `split_batches("SELECT 1\nGO\n\ngo  \nSELECT 2\n") == ["SELECT 1", "SELECT 2"]` after strip.
  - `test_sqlserver.py::test_run_script_surfaces_late_error` checks that `run_script(conn, "SELECT 1; SELECT 1/0;")` raises `pyodbc.Error`.
  - `test_sqlserver.py::test_quote_ident` asserts `quote_ident("a]b") == "[a]]b]"`.
- [ ] **Step 3: Run the tests and confirm they fail.** Run `docker compose --profile test run --build --rm test pytest -q`. They should fail with an ImportError.
- [ ] **Step 4: Implement** `config.py`, `sqlserver.py`, `studio.py` and `main.py` with `/api/health`, which runs `SELECT 1` through `master_conn`.
- [ ] **Step 5: Run the tests and confirm they pass.** Same command; expect 4 passed.
- [ ] **Step 6: Commit.** Run `git add -A && git commit -m "feat: scaffold app, containers and test harness"`.

### Task 2: Demo databases (Trident source, Meridian destination)

**Files:**
- Create: `db/seedgen/generate.py`, `db/trident/{01_schema.sql,02_seed.sql,seed_manifest.json}`, `db/meridian/{01_schema.sql,02_reference.sql}`, `db/csv/warehouse_counts.csv`, `backend/app/demo/{__init__,init_dbs}.py`, `backend/tests/test_demo_dbs.py`

**Interfaces:**
- Produces:
  - `init_dbs.DEMO_DATABASES = {"TridentERP": ["trident/01_schema.sql", "trident/02_seed.sql"], "MeridianERP": ["meridian/01_schema.sql", "meridian/02_reference.sql"]}`.
  - `init_dbs.create_database_from_files(name: str, files: list[str], drop_existing: bool) -> None`.
  - `init_dbs.init_demo_databases(if_missing: bool = True) -> list[str]` returns the names it created. It also creates `MigrationStudio` from `studio/01_schema.sql` (added in Task 3) when that database is missing, and **never** drops it.
  - `init_dbs.reset_demo_databases(names: dict[str, str] | None = None) -> None` drops and recreates both ERPs from the seed files. `names` maps a demo database name to the actual database name, and tests use it to target temp copies. It defaults to the identity mapping.
  - A CLI, `python -m app.demo.init_dbs [--if-missing|--reset]`.
  - `seed_manifest.json` holds the integer keys listed below.

**Trident (`dbo`), legacy style.** Every code and number column is `CHAR`, so values carry trailing spaces.
- `CODES(CD_TYPE char(4), CD_CODE char(6), CD_DESC varchar(40), CD_ACTIVE char(1))`, with the primary key on (type, code). Types and codes:
  - `TERM`: N30, N45, N60, COD, 2/10N3, PREPD, N90
  - `UOM`: EA, CS12, CS24, BX, LB, DZ, PK6
  - `STAT`: O, R, S, I, X, H
  - `SHIP`: UPS, FEDX, WC, LTL
  - `WHSE`: 01, 02, 03
- `CUSTMAST(CM_CUSTNO char(8) PK, CM_NAME varchar(40), CM_ADDR1 varchar(40), CM_ADDR2 varchar(40), CM_CITY varchar(25), CM_ST char(2), CM_ZIP char(10), CM_PHONE varchar(20), CM_CONTACT varchar(40)` holding "LAST, FIRST", `CM_EMAIL varchar(60), CM_TERMS char(6), CM_CRLMT decimal(11,2), CM_ACTIVE char(1), CM_OPENDT char(8))`.
- `VENDMAST(VM_VENDNO char(8) PK, VM_NAME, VM_ADDR1, VM_CITY, VM_ST, VM_ZIP, VM_PHONE, VM_TERMS char(6), VM_ACTIVE char(1))`.
- `ITEMMAST(IM_ITEMNO char(15) PK, IM_DESC varchar(40), IM_UOM char(6), IM_COST decimal(11,4), IM_PRICE decimal(11,2), IM_VENDNO char(8), IM_ACTIVE char(1), IM_WEIGHT decimal(9,3))`. Weight is in lb.
- `SOHDR(SH_ORDNO int PK, SH_CUSTNO char(8), SH_ORDDT char(8), SH_SHIPDT char(8), SH_STAT char(6), SH_SHIPVIA char(6), SH_WHSE char(6), SH_PONUM varchar(20))`.
- `SODTL(SD_ORDNO int, SD_LINE smallint, SD_ITEMNO char(15), SD_QTY decimal(11,3), SD_UOM char(6), SD_PRICE decimal(11,2))`, with the primary key on (ordno, line) and **no FK**.
- `POHDR(PH_PONO int PK, PH_VENDNO, PH_ORDDT char(8), PH_STAT char(6), PH_WHSE char(6))` and `PODTL(PD_PONO, PD_LINE, PD_ITEMNO, PD_QTY, PD_COST)`.
- `INVBAL(IB_ITEMNO, IB_WHSE, IB_ONHAND decimal(11,3), IB_LASTCNT char(8))`.

**Meridian (`dbo`), modern.** Keys are `int IDENTITY`, every entity has a `LegacyCode nvarchar(30) NULL` with a filtered unique index, and the schema uses FKs and check constraints.
- `PaymentTerm(PaymentTermId, Name nvarchar(50) UNIQUE, DueDays int)` has the rows 'Net 30 Days', 'Net 45 Days', 'Net 60 Days', 'Cash on Delivery', '2% 10, Net 30' and 'Prepaid'.
- `UnitOfMeasure(UnitOfMeasureId, Code nvarchar(10) UNIQUE, Name nvarchar(50))` has the rows EA/Each, CASE12/Case of 12, CASE24/Case of 24, BOX/Box, LB/Pound and DOZ/Dozen.
- `OrderStatus` has Open, Released, Shipped, Invoiced and Cancelled.
- `ShippingMethod` has UPS Ground, FedEx Ground, Customer Pickup and LTL Freight.
- `Warehouse(WarehouseId, Code, Name)` has DAL/Dallas DC, ATL/Atlanta DC and RNO/Reno DC.
- `Customer(CustomerId, CustomerNumber nvarchar(20) UNIQUE, LegacyCode, Name nvarchar(100) NOT NULL, Email nvarchar(254) NULL CHECK (Email LIKE '%_@_%._%'), Phone nvarchar(30), PaymentTermId FK NOT NULL, CreditLimit decimal(18,2) CHECK (>=0), IsActive bit, CustomerSince date NULL, CreatedAt datetime2 DEFAULT sysutcdatetime())`.
- `CustomerAddress(…, CustomerId FK, AddressType CHECK IN ('Billing','Shipping'), Line1 NOT NULL, Line2, City, Region, PostalCode, Country char(2) DEFAULT 'US')`.
- `Contact(…, CustomerId FK, FirstName, LastName, Email, IsPrimary bit)`.
- `Vendor(VendorId, VendorNumber UNIQUE, LegacyCode, Name, Phone, PaymentTermId FK, IsActive)`.
- `Product(ProductId, Sku nvarchar(30) UNIQUE, LegacyCode, Description, UnitOfMeasureId FK, StandardCost decimal(18,4), ListPrice decimal(18,2) CHECK (>=0), PreferredVendorId FK NULL, IsActive bit, WeightKg decimal(9,3))`.
- `SalesOrder(SalesOrderId, OrderNumber UNIQUE, LegacyCode, CustomerId FK, OrderDate date NOT NULL, RequestedShipDate date NULL, OrderStatusId FK, ShippingMethodId FK NULL, WarehouseId FK, CustomerPO)` and `SalesOrderLine(…, SalesOrderId FK, LineNumber, ProductId FK, Quantity decimal(18,3) CHECK (>0), UnitOfMeasureId FK, UnitPrice decimal(18,2))`.
- `PurchaseOrder` and `PurchaseOrderLine` follow the same pattern with VendorId.
- `InventoryBalance(WarehouseId FK, ProductId FK, QuantityOnHand decimal(18,3) CHECK (>=0), LastCountedOn date NULL)`, with the primary key on (WarehouseId, ProductId).

**Seed rules.** The generator uses `random.Random(42)`, and every count is written to the manifest. The data-quality sets are disjoint, and a rejected master record has **no** child rows unless noted otherwise.

| Manifest key | Value | Rule |
|---|---|---|
| `customers_total` | 400 | |
| `customers_duplicate` | 10 | Same name and ZIP as an earlier customer, with a higher number |
| `customers_unmapped_terms` | 3 | Terms N90 |
| `customers_bad_email` | 15 | Malformed email. These customers still get loaded. |
| `vendors_total` | 120 | |
| `items_total` | 1500 | |
| `items_unmapped_uom` | 5 | UOM PK6 |
| `items_inactive_with_stock` | 20 | |
| `so_headers_total` | 1200 | |
| `so_headers_unmapped_status` | 6 | Status H |
| `so_headers_bad_date` | 8 | `'00000000'` or `'20231345'` |
| `so_lines_total` | ≈4000 | |
| `so_lines_of_rejected_headers` | 28 | Exactly 2 lines for each of the 14 rejected headers |
| `so_lines_orphan` | 12 | Order number not present in SOHDR |
| `po_headers_total` | 400 | |
| `po_lines_total` | ≈1500 | |
| `csv_inventory_rows` | | |
| `csv_inventory_unknown_sku` | 4 | |
| `csv_inventory_negative_qty` | 3 | |

`warehouse_counts.csv` is saved as UTF-8 **with a BOM**. Its headers are `Warehouse,Item #,On Hand Qty,Last Count Date`. Warehouse holds the names "Dallas DC", "Atlanta DC" and "Reno DC". Dates mix the formats `2026-11-03` and `11/03/2026`.

Each `INSERT … VALUES` statement holds at most 1000 rows.

- [ ] **Step 1: Write failing tests** in `test_demo_dbs.py`, using a session fixture `demo_dbs` that builds temporary copies with `create_database_from_files` under `make_db` names.
  - `test_trident_counts_match_manifest`: `COUNT(*)` on CUSTMAST, ITEMMAST, SOHDR and SODTL equals the manifest totals.
  - `test_trident_quality_issues_present`: there are exactly `customers_unmapped_terms` rows with `RTRIM(CM_TERMS)='N90'`, `so_lines_orphan` SODTL rows with no matching header, and `so_headers_bad_date` rows where `TRY_CONVERT(date, SH_ORDDT, 112) IS NULL`.
  - `test_meridian_reference_and_empty_masters`: PaymentTerm has 6 rows, UnitOfMeasure 6 and Warehouse 3, while Customer and SalesOrder have 0.
  - `test_seed_is_deterministic`: running `generate.py` into a temporary directory twice produces byte-identical output.
  - `test_init_if_missing_is_idempotent`: after a second `init_demo_databases(if_missing=True)` call, which returns `[]`, the row counts are unchanged.
- [ ] **Step 2: Run the tests and confirm they fail.** Run `docker compose --profile test run --rm test pytest tests/test_demo_dbs.py -v`.
- [ ] **Step 3: Implement** the schema SQL and `generate.py`. Then run `docker compose --profile test run --rm test python /srv/db/seedgen/generate.py` and commit the generated outputs. Implement `init_dbs.py` and point the `db-init` command in compose at it.
- [ ] **Step 4: Run the tests and confirm they pass.** Then run `docker compose up -d` and check that `docker compose logs db-init` shows TridentERP and MeridianERP being created.
- [ ] **Step 5: Commit.** Run `git commit -am "feat: Trident and Meridian demo ERP databases"` after `git add db backend`.

### Task 3: Studio metadata, projects and connections

**Files:**
- Create: `db/studio/01_schema.sql`, `backend/app/{crypto,models}.py`, `backend/app/projects/{__init__,repo,routes}.py`, `backend/tests/{test_crypto,test_projects}.py`
- Modify: `backend/app/main.py` (include the router), `backend/tests/conftest.py` (add a `studio` fixture: a temp DB with the studio schema, settings patched so `studio_conn()` uses it, and a `client` TestClient)

**Studio schema.** Every child table cascades on delete from `project`.
- `project(id, name nvarchar(100) UNIQUE, description, created_at, updated_at)`
- `connection(id, project_id, role CHECK IN('source','destination'), server, port, database_name, username, password_enc, trust_cert bit)`, unique on (project_id, role)
- `csv_file(id, project_id, original_name, stored_path, encoding, delimiter, columns_json, row_count, uploaded_at)`
- `entity(id, project_id, name, run_order, source_kind CHECK IN('sql','csv'), csv_file_id NULL, extract_sql nvarchar(max) NULL, load_sql nvarchar(max) NULL, staging_table, target_table, UNIQUE(project_id,name))`
- `lookup_type(id, project_id, name, source_query nvarchar(max), target_table, target_key_column, target_display_column, UNIQUE(project_id,name))`
- `lookup_value(id, lookup_type_id, source_value nvarchar(400), target_key nvarchar(400) NULL, target_display nvarchar(400) NULL, status CHECK IN('unmapped','mapped','ignored'), origin CHECK IN('manual','ai','sample'), confidence decimal(4,3) NULL, rationale nvarchar(max) NULL, UNIQUE(lookup_type_id, source_value))`
- `column_mapping(id, entity_id, position, target_table, target_column, kind CHECK IN('column','expression','lookup','constant','unmapped'), source_expression nvarchar(max) NULL, lookup_type_id NULL, status CHECK IN('suggested','accepted','rejected'), origin, confidence NULL, rationale NULL)`
- `run(id, project_id, entity_id, phase CHECK IN('extract','load'), status CHECK IN('running','succeeded','failed'), started_at, ended_at, rows_staged, rows_loaded, rows_rejected, error_text)`
- `project_event(id, project_id, at, kind, detail_json)`
- `report_notes(project_id PK, executive_summary nvarchar(max), risks nvarchar(max), updated_at)`

**Interfaces:**
- Produces:
  - `crypto.encrypt(plain: str) -> str` and `crypto.decrypt(token: str) -> str`. The key comes from `settings.app_secret_key`. If that isn't set, it's read from `data_dir/secret.key`, which is created on first use.
  - `models.ConnectionIn(server, port=1433, database_name, username, password: str|None, trust_cert=True)`, where a `None` password keeps the existing one. `models.ConnectionOut` has the same fields without the password, plus `has_password: bool`.
  - `projects.repo`:
    - `create_project(conn, name: str, description: str = "", with_demo_connections: bool = True) -> int`. Demo connections point at `settings.sql_host`, with TridentERP as source and MeridianERP as destination, using the sa credentials.
    - `list_projects(conn) -> list[ProjectSummary(id,name,description,updated_at)]`, `get_project(conn, id) -> ProjectDetail(…, source: ConnectionOut|None, destination: ConnectionOut|None)`, `update_project(conn, id, name, description)` and `delete_project(conn, id)`.
    - `set_connection(conn, project_id, role, ConnectionIn)`, `get_conn_info(conn, project_id, role) -> ConnInfo | None`, `log_event(conn, project_id, kind: str, detail: dict) -> None` and `list_events(conn, project_id) -> list[Event]`.
    - `ProjectNotFound` maps to HTTP 404.
  - Routes:
    - `GET` and `POST /api/projects`
    - `GET`, `PUT` and `DELETE /api/projects/{id}`
    - `PUT /api/projects/{id}/connections/{role}`
    - `POST /api/projects/{id}/connections/{role}/test`, which returns `{ok: bool, message: str}`
- Consumes: `connect` and `ConnInfo` (Task 1).

- [ ] **Step 1: Write failing tests.**
  - `test_crypto.py::test_roundtrip` and `::test_key_file_created_when_env_missing` (uses tmp `data_dir`).
  - `test_projects.py::test_create_list_get`: POST `{name:"Acme"}` returns 201 with an id. GET returns `source.database_name=="TridentERP"` and `destination.database_name=="MeridianERP"`. `has_password` is true, and the response JSON contains no `password` key anywhere.
  - `test_projects.py::test_duplicate_name_409` and `test_projects.py::test_delete_cascades`, which checks there are no `connection` rows left.
  - `test_projects.py::test_connection_test_reports_failure`: setting a bad password and then calling `/test` returns `ok:false` with a non-empty message and **no** HTTP 500.
  - `test_projects.py::test_password_kept_when_omitted`.
- [ ] **Step 2: Run the tests and confirm they fail.** Run `docker compose --profile test run --rm test pytest tests/test_crypto.py tests/test_projects.py -v`.
- [ ] **Step 3: Implement** the schema file, crypto, models, the repo and the routes. Also have `init_dbs` create MigrationStudio.
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: projects and connections`.

### Task 4: Source exploration and CSV upload

**Files:**
- Create: `backend/app/sqlserver.py` (add `sanitize_column_name`), `backend/app/source/{__init__,introspect,csvfiles,routes}.py`, `backend/tests/{test_introspect,test_csvfiles}.py`

**Interfaces:**
- Produces:
  - `sqlserver.sanitize_column_name(raw: str, taken: set[str]) -> str`. It trims the name, replaces each run of characters outside `[A-Za-z0-9_]` with `_`, strips leading and trailing `_`, and turns an empty result into `col`. A name that starts with a digit gets a `c_` prefix. The name is truncated to 120 characters, and a collision gets `_2`, `_3` and so on appended. The result is added to `taken`.
  - `introspect.list_tables(info: ConnInfo) -> list[TableInfo(schema, name, row_count, columns: list[ColumnInfo(name, data_type, max_length, nullable)])]`. It covers user tables only, with row counts from `sys.partitions`.
  - `introspect.preview_query(info, sql: str, limit: int = 50) -> Preview(columns: list[str], rows: list[list])`, which wraps the query as `SELECT TOP (limit) * FROM (<sql>) q`. `introspect.preview_table(info, schema, table, limit=50) -> Preview`.
  - `csvfiles.parse_csv(data: bytes) -> CsvData(encoding, delimiter, original_headers: list[str], columns: list[str], rows: list[list[str|None]])`. Decoding tries `utf-8-sig` first and falls back to `cp1252`. The delimiter is detected with `csv.Sniffer` over `,;\t|` and defaults to `,`. Empty cells become `None`. Rows that are shorter than the header are padded with None, and longer rows raise `CsvError("row N has M fields, expected K")`.
  - `csvfiles.save_upload(conn, project_id, filename, data: bytes) -> CsvFileRecord(id, original_name, columns, row_count, encoding, delimiter)`. It writes to `data_dir/uploads/<project_id>/<uuid>.csv`. `csvfiles.load_csv_file(conn, file_id) -> CsvData`.
  - Routes:
    - `GET /api/projects/{id}/source/tables`
    - `GET /api/projects/{id}/source/tables/{schema}/{table}/preview`
    - `POST /api/projects/{id}/csv` (multipart, field `file`)
    - `GET /api/projects/{id}/csv`
    - `GET /api/csv/{file_id}/preview`
    - `DELETE /api/csv/{file_id}`
- Consumes: `get_conn_info` (Task 3).

- [ ] **Step 1: Write failing tests.**
  - `test_sanitize_column_name`: with a shared `taken`, `"Item #"` gives `Item`, `"Item #"` again gives `Item_2`, `""` gives `col`, `"1st"` gives `c_1st`, and `" On Hand Qty "` gives `On_Hand_Qty`.
  - `test_csvfiles.py::test_bom_utf8`: parsing `b"\xef\xbb\xbfWarehouse,Item #\nDallas DC,A1\n"` gives headers `["Warehouse","Item #"]`, columns `["Warehouse","Item"]` and encoding `utf-8-sig`.
  - `test_csvfiles.py::test_cp1252_fallback`: the bytes `"Caf\xe9"` decode to `Café`.
  - `test_csvfiles.py::test_semicolon_and_blank_and_duplicate_headers`: parsing `b"a;;a\n1;2;3\n"` gives columns `["a","col","a_2"]`.
  - `test_csvfiles.py::test_ragged_row_errors`.
  - `test_introspect.py::test_list_tables_trident`: the result includes `dbo.CUSTMAST`, its row_count equals `customers_total`, and its columns include `CM_TERMS`.
  - `test_introspect.py::test_preview_limit` returns 50 rows.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: source introspection and CSV upload`.

### Task 5: Entities, `etl` schema and extraction

**Files:**
- Create: `backend/app/entities/{__init__,repo,routes}.py`, `backend/app/etl/{__init__,schema,landing,runs,extract,routes}.py`, `backend/tests/{test_landing,test_extract}.py`

**Interfaces:**
- Produces:
  - `etl.schema.ensure_etl_schema(dest) -> None`. It's idempotent. It creates schema `etl` and three tables:
    - `etl.lookup_map(project_id int, lookup_type nvarchar(100), source_value nvarchar(400), target_value nvarchar(400), PK(project_id,lookup_type,source_value))`
    - `etl.rejects(id bigint identity, project_id, run_id, entity nvarchar(100), staging_key nvarchar(100), reason nvarchar(400), at datetime2 default sysutcdatetime())`
    - `etl.run_log(project_id, run_id, entity, target_table nvarchar(200), rows_affected int, at)`
  - `etl.landing.sql_type_for(type_code: type, internal_size: int, precision: int, scale: int) -> str`. The mapping:

    | Python type | SQL type |
    |---|---|
    | str | `NVARCHAR(n)`, or `NVARCHAR(MAX)` when n is 0 or above 4000 |
    | int | BIGINT |
    | bool | BIT |
    | Decimal | `DECIMAL(p,s)` |
    | float | FLOAT |
    | date | DATE |
    | datetime | DATETIME2 |
    | time | TIME |
    | bytes, bytearray | VARBINARY(MAX) |
    | anything else | `NVARCHAR(MAX)` |

  - `etl.landing.land_rows(dest, table: str, columns: list[tuple[str, str]], rows: Iterable[Sequence]) -> int`. It drops and recreates `etl.<table>`, with `_stg_row_id INT IDENTITY(1,1) PRIMARY KEY` first, then the given columns quoted with `quote_ident`. It inserts with `fast_executemany` in batches of 1000, commits, and returns the row count.
  - `entities.repo`:
    - Model: `Entity(id, project_id, name, run_order, source_kind, csv_file_id, extract_sql, load_sql, staging_table, target_table)`.
    - `staging_table` is derived as `stg_` plus a snake-case slug of `name`.
    - `create_entity(conn, project_id, EntityIn) -> int` raises `StagingConflict` (HTTP 409) when another project with the same destination server and database already has an entity with that `staging_table`.
    - Also provides `list_entities(conn, project_id)` (sorted by run_order), `get_entity`, `update_entity` and `delete_entity`.
  - `etl.runs`: `start_run(conn, project_id, entity_id, phase) -> int`, `finish_run(conn, run_id, status, *, rows_staged=None, rows_loaded=None, rows_rejected=None, error_text=None)`, `list_runs(conn, project_id) -> list[Run]` and `latest_run(conn, entity_id, phase) -> Run|None`.
  - `etl.extract.extract_entity(studio, entity_id: int) -> Run`.
    - For `sql` entities, it runs `extract_sql` on the source and builds staging columns from `cursor.description` via `sql_type_for` and `sanitize_column_name`.
    - For `csv` entities, every column is `NVARCHAR(4000)` and the rows come from `load_csv_file`.
    - It calls `ensure_etl_schema` first. Errors are caught and turned into a `failed` run with `error_text`.
  - `extract_all(studio, project_id) -> list[Run]` runs in `run_order` and does not stop on a failure.
  - Routes:
    - CRUD at `/api/projects/{id}/entities` and `/api/entities/{eid}`
    - `POST /api/entities/{eid}/extract`
    - `POST /api/projects/{id}/extract`
    - `GET /api/entities/{eid}/staging/preview`
    - `GET /api/projects/{id}/runs`
    - `GET /api/entities/{eid}/template?kind=extract`, which returns a commented `SELECT` skeleton
- Consumes: `get_conn_info` (Task 3), `load_csv_file`, `sanitize_column_name` and `preview_query` (Task 4).

- [ ] **Step 1: Write failing tests.**
  - `test_landing.py::test_sql_type_for` covers every row of the mapping table above.
  - `test_landing.py::test_land_rows_creates_and_replaces`: land 3 rows with columns (a, b), then land 1 row with column (c). The table should then have columns `_stg_row_id, c` and 1 row.
  - `test_extract.py::test_extract_sql_entity`: an entity whose extract is `SELECT * FROM CUSTMAST` ends with a run that `succeeded`, `rows_staged == customers_total`, and `etl.stg_customers` exists.
  - `test_extract.py::test_extract_failure_recorded`: `SELECT * FROM NOPE` gives a run that `failed` with `"NOPE"` in `error_text` and no exception escapes.
  - `test_extract.py::test_extract_csv_entity` uses the warehouse CSV; it checks rows equal `csv_inventory_rows` and that a column `Item` exists.
  - `test_extract.py::test_staging_conflict_across_projects`: project B, which shares project A's destination, gets 409 when it creates an entity also named `Customers`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: entities and extraction to etl staging`.

### Task 6: Lookups

**Files:**
- Create: `backend/app/lookups/{__init__,repo,routes}.py`, `backend/tests/test_lookups.py`

**Interfaces:**
- Produces:
  - `LookupTypeIn(name, source_query, target_table, target_key_column, target_display_column)`. `source_query` is a T-SQL query that runs on the **destination**, usually over `etl.stg_*`, and returns one column.
  - `create_lookup_type(conn, project_id, LookupTypeIn) -> int`, along with `list_lookup_types` (each carries `unmapped_count`), `update_lookup_type` and `delete_lookup_type`.
  - `refresh_source_values(studio, lookup_type_id) -> RefreshResult(added: int, total: int)`. It runs `SELECT DISTINCT LTRIM(RTRIM(CAST(v AS nvarchar(400)))) FROM (<source_query>) q(v) WHERE v IS NOT NULL AND LTRIM(RTRIM(v)) <> ''`. New values are inserted as `unmapped`. Existing values and their mappings are kept. Values that no longer occur are left alone.
  - `list_values(conn, lookup_type_id) -> list[LookupValue]`.
  - `list_target_options(studio, lookup_type_id) -> list[TargetOption(key: str, display: str)]` runs `SELECT key, display FROM <target_table> ORDER BY display` on the destination, with all identifiers passed through `quote_ident`.
  - `set_value(conn, value_id, target_key: str|None, status: Literal['mapped','unmapped','ignored'], origin='manual') -> LookupValue`. It fills `target_display` from the target options, and a `target_key` that isn't among those options raises `InvalidTarget` (HTTP 422).
  - `unmapped_count(conn, project_id) -> int`.
  - `materialize_lookup_map(studio, project_id) -> int`. It deletes this project's rows from `etl.lookup_map` and inserts every `mapped` value as `(project_id, type name, source_value, target_key)`.
  - Routes:
    - CRUD at `/api/projects/{id}/lookups` and `/api/lookups/{lid}`
    - `POST /api/lookups/{lid}/refresh`
    - `GET /api/lookups/{lid}/values`
    - `GET /api/lookups/{lid}/targets`
    - `PUT /api/lookup-values/{vid}`
- Consumes: `ensure_etl_schema` and `get_conn_info`.

- [ ] **Step 1: Write failing tests** in `test_lookups.py`. They land a tiny staging table `etl.stg_t(code nvarchar(10))` with the rows `'N30  '`, `'N30'`, `'n45'`, NULL, `''` and `'N90'`, and use Meridian's PaymentTerm table as the target.
  - `test_refresh_trims_and_skips_null`: the values are exactly `{'N30','n45','N90'}`. A second refresh returns `added == 0`.
  - `test_refresh_keeps_existing_mapping`.
  - `test_set_value_validates_target`: key `'999999'` gives 422.
  - `test_materialize_scoped_to_project`: project B's rows in `lookup_map` survive project A's materialize.
  - `test_unmapped_count`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: lookup types, values and lookup_map`.

### Task 7: Column-mapping grid

**Files:**
- Create: `backend/app/mapping/{__init__,repo,routes}.py`, `backend/tests/test_mapping.py`

**Interfaces:**
- Produces:
  - `ColumnMappingIn(target_table, target_column, kind, source_expression: str|None, lookup_type_id: int|None, status='accepted', origin='manual', confidence=None, rationale=None)`.
  - `get_mappings(conn, entity_id) -> list[ColumnMapping]` (ordered by position).
  - `replace_mappings(conn, entity_id, items: list[ColumnMappingIn]) -> list[ColumnMapping]` replaces the whole grid in one transaction. It validates two rules and raises `MappingInvalid` (HTTP 422) with the offending row index:
    - `kind == 'lookup'` requires a `lookup_type_id` from the same project.
    - `kind in ('column','expression','constant')` requires a non-empty `source_expression`.
  - `list_target_columns(dest: ConnInfo, table: str) -> list[ColumnInfo]`, with `table` given as `schema.table` or `table`. Identity and computed columns are excluded.
  - `scaffold_mappings(studio, entity_id) -> list[ColumnMappingIn]`. It builds one `unmapped` row per target column of the entity's `target_table`, with `status='suggested'`. It doesn't persist anything. Plan 2's AI replaces this output with suggestions.
  - Routes: `GET`/`PUT /api/entities/{eid}/mappings`, `GET /api/entities/{eid}/mappings/scaffold` and `GET /api/projects/{id}/destination/tables/{table}/columns`.

- [ ] **Step 1: Write failing tests.**
  - `test_scaffold_lists_customer_columns`: the result includes `Name` and `PaymentTermId` and excludes `CustomerId`.
  - `test_replace_roundtrip_and_order`.
  - `test_lookup_kind_requires_type`: returns 422 with index 0.
  - `test_lookup_type_from_other_project_rejected`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: column mapping grid`.

### Task 8: Load runner and validation

**Files:**
- Create: `backend/app/etl/{load,validation}.py`, `backend/tests/{test_load,test_validation}.py`
- Modify: `backend/app/etl/routes.py`

**Interfaces:**
- Produces:
  - `load.LOAD_TEMPLATE` holds this exact text. `load.render_load_template(entity: Entity) -> str` fills `{entity}`, `{staging}` and `{target}` into it:

    ```sql
    -- Entity: {entity}  |  Staging: etl.{staging}  |  Target: {target}
    -- Migration Studio runs this whole script in ONE transaction.
    -- @run_id and @project_id come from SESSION_CONTEXT, set by the tool.
    DECLARE @run_id int = CAST(SESSION_CONTEXT(N'run_id') AS int);
    DECLARE @project_id int = CAST(SESSION_CONTEXT(N'project_id') AS int);

    -- 1) Reject invalid staging rows (one INSERT per rule)
    INSERT INTO etl.rejects (project_id, run_id, entity, staging_key, reason)
    SELECT @project_id, @run_id, N'{entity}', CAST(s._stg_row_id AS nvarchar(100)), N'<reason>'
    FROM etl.{staging} s
    WHERE 1 = 0; -- replace with a validation rule

    -- 2) Insert or MERGE rows that were not rejected in this run
    --    (match on LegacyCode so re-runs are idempotent; translate codes via etl.lookup_map)

    -- 3) Record rows affected for the primary target (immediately after step 2)
    INSERT INTO etl.run_log (project_id, run_id, entity, target_table, rows_affected)
    VALUES (@project_id, @run_id, N'{entity}', N'{target}', @@ROWCOUNT);
    ```

  - `load.load_entity(studio, entity_id: int, allow_unmapped: bool = False) -> Run` follows these steps:
    1. If `unmapped_count(project) > 0` and `allow_unmapped` is false, raise `UnmappedLookups(count)`, which maps to HTTP 409 with body `{detail, unmapped_count}`.
    2. Call `ensure_etl_schema` and `materialize_lookup_map`, then start the run.
    3. Open a **new** destination connection with `autocommit=False` and run `EXEC sp_set_session_context N'run_id', ?` followed by `N'project_id', ?`.
    4. `run_script(load_sql)`, then commit. On any error, roll back and mark the run `failed` with `str(e)`.
    5. On success, read the counts:
       - `rows_loaded = SUM(rows_affected)` from `etl.run_log` where `run_id` matches and `target_table = entity.target_table`
       - `rows_rejected = COUNT(*)` from `etl.rejects` for the run
       - `rows_staged = COUNT(*)` from staging
  - `load.load_all(studio, project_id, allow_unmapped=False) -> list[Run]` runs in run_order and **stops at the first failure**, because later entities depend on earlier ones.
  - `validation.validation_summary(studio, project_id) -> list[EntityCounts(entity_id, entity, source_rows: int|None, staged, loaded, rejected, last_extract: Run|None, last_load: Run|None, balanced: bool)]`.
    - `source_rows` comes from `SELECT COUNT(*) FROM (<extract_sql>) q` on the source for SQL entities, or from `csv_file.row_count` for CSV ones.
    - `balanced` is `staged == loaded + rejected`, using the latest succeeded load.
  - `validation.rejects_for(studio, project_id, entity_id, limit=200) -> list[Reject]` and `validation.reject_reasons(studio, project_id) -> list[(entity, reason, count)]`, both using the latest load run per entity.
  - Routes:
    - `POST /api/entities/{eid}/load?allow_unmapped=false`
    - `POST /api/projects/{id}/load?allow_unmapped=false`
    - `GET /api/projects/{id}/validation`
    - `GET /api/entities/{eid}/rejects`
    - `GET /api/entities/{eid}/template?kind=load`

- [ ] **Step 1: Write failing tests** in `test_load.py`. Each uses a temp destination with a `dbo.Target(Code nvarchar(10) PRIMARY KEY, Qty int CHECK (Qty > 0))` table and staging `etl.stg_t(Code, Qty)` with rows (A,1), (B,0) and (C,2).
  - `test_load_rejects_and_counts`: a script rejecting `Qty <= 0` and inserting the rest finishes `succeeded` with loaded=2, rejected=1, staged=3, and the validation row is balanced.
  - `test_failed_script_rolls_back_everything`: a script that inserts the reject and then inserts all rows (so the CHECK fails) finishes `failed` with `error_text` containing `CHECK`. Afterwards `dbo.Target` is empty and `etl.rejects` has 0 rows for that run.
  - `test_unmapped_blocks_load`: returns 409 with `unmapped_count`. With `allow_unmapped=true` the load proceeds.
  - `test_session_context_ids`: a script that inserts `SESSION_CONTEXT(N'run_id')` into a table stores the run's id.
  - `test_rerun_idempotent_with_merge`.
  - `test_load_all_stops_on_failure`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: transactional load runner and validation`.

### Task 9: Sample "Trident → Meridian" project and end-to-end test

**Files:**
- Create: `backend/app/demo/sample/project.yaml`, `backend/app/demo/sample/extract/*.sql`, `backend/app/demo/sample/load/*.sql`, `backend/app/demo/sample_project.py`, `backend/app/demo/routes.py`, `backend/tests/test_e2e_sample.py`

**Interfaces:**
- Produces:
  - `sample_project.create_sample_project(studio, name: str = "Trident → Meridian (sample)") -> int`. If the name is taken, it appends ` 2`, ` 3` and so on. It reads `project.yaml`, then:
    - creates the demo connections
    - uploads `db/csv/warehouse_counts.csv`
    - creates the entities, lookup types and column-mapping grids
    - runs **no** extraction
    - stores the lookup value mappings in the YAML, to be applied by `apply_sample_lookup_mappings(studio, project_id)` after the first `refresh_source_values`. The lookups route calls it automatically on refresh when a mapping in the YAML is unset.
  - Route: `POST /api/demo/sample-project` returns `{project_id}`.
- `project.yaml` lists these entities in run order:

  | # | Entity | Source | Target |
  |---|---|---|---|
  | 1 | Customers | sql | `dbo.Customer` (also writes CustomerAddress and Contact) |
  | 2 | Vendors | sql | `dbo.Vendor` |
  | 3 | Products | sql | `dbo.Product` |
  | 4 | SalesOrders | sql | `dbo.SalesOrder` |
  | 5 | SalesOrderLines | sql | `dbo.SalesOrderLine` |
  | 6 | PurchaseOrders | sql | `dbo.PurchaseOrder` |
  | 7 | PurchaseOrderLines | sql | `dbo.PurchaseOrderLine` |
  | 8 | InventoryBalances | csv `warehouse_counts.csv` | `dbo.InventoryBalance` |

- Lookup types and their sample mappings:
  - **PaymentTerms** has the sources `stg_customers.CM_TERMS ∪ stg_vendors.VM_TERMS`. N90 is left **unmapped**.
  - **UnitOfMeasure** has the sources `stg_products.IM_UOM ∪ stg_sales_order_lines.SD_UOM`. PK6 is left **unmapped**.
  - **OrderStatus** has the source `SH_STAT ∪ PH_STAT`. H is left **unmapped**.
  - **ShippingMethod** maps UPS→UPS Ground, FEDX→FedEx Ground, WC→Customer Pickup and LTL→LTL Freight.
  - **Warehouse** has the sources `SH_WHSE ∪ PH_WHSE ∪ CSV Warehouse`. It maps 01 and "Dallas DC"→DAL, 02 and "Atlanta DC"→ATL, and 03 and "Reno DC"→RNO.
- Load rules: each script follows `LOAD_TEMPLATE`, uses MERGE on `LegacyCode`, and joins `etl.lookup_map` on the trimmed code.
  - **Customers**:
    - Reject a duplicate (same trimmed name and ZIP as a lower CM_CUSTNO) with reason `Duplicate of customer <no>`.
    - Reject a customer with no lookup match for its terms with reason `Unmapped payment term '<code>'`.
    - A malformed email is loaded as NULL.
    - CM_CONTACT "LAST, FIRST" is split into a primary Contact.
    - `CustomerSince` comes from `TRY_CONVERT(date, CM_OPENDT, 112)`.
  - **Products**: reject an unmapped UOM. `WeightKg = ROUND(IM_WEIGHT * 0.45359237, 3)`.
  - **SalesOrders**: reject an unmapped status, an invalid `SH_ORDDT` (reason `Invalid order date '<v>'`) and an unknown customer.
  - **SalesOrderLines**: reject when the parent order wasn't loaded (reason `Parent order <n> not loaded`) and when the product is unknown.
  - **InventoryBalances**:
    - Parse `Last Count Date` with `COALESCE(TRY_CONVERT(date, v, 23), TRY_CONVERT(date, v, 101))`.
    - Reject an unknown SKU or a negative quantity.
    - Load rows with an inactive product, then flag them in the report.
- When the sample loads with `allow_unmapped=true`, the unmapped codes become rejects. That's how the demo shows lookup work.

- [ ] **Step 1: Write the failing test** `test_e2e_sample.py::test_full_sample_migration`, which runs against fresh temp copies of Trident and Meridian through the HTTP API.
  - Create the sample project, extract everything and refresh every lookup.
  - The unmapped count is 3 (N90, PK6 and H), and loading with `allow_unmapped=false` gives 409.
  - Loading with `allow_unmapped=true` gives every run `succeeded`.
  - In validation, every entity is `balanced`.
  - The rejects match the manifest:
    - Customers: `customers_duplicate + customers_unmapped_terms`
    - Products: `items_unmapped_uom`
    - SalesOrders: `so_headers_unmapped_status + so_headers_bad_date`
    - SalesOrderLines: `so_lines_of_rejected_headers + so_lines_orphan`
    - InventoryBalances: `csv_inventory_unknown_sku + csv_inventory_negative_qty`
    - Vendors, PurchaseOrders and PurchaseOrderLines: 0
  - Meridian has exactly `customers_bad_email` customers with `Email IS NULL` among those whose Trident email was malformed.
  - Running `load` a second time leaves `Customer` row count unchanged (idempotency).
- [ ] **Step 2: Run the test and confirm it fails.** Run `docker compose --profile test run --rm test pytest tests/test_e2e_sample.py -v`.
- [ ] **Step 3: Write** the YAML and SQL scripts and implement `sample_project.py`, iterating until the test passes. The test must finish in under 60 seconds.
- [ ] **Step 4: Run the full suite.** Run `docker compose --profile test run --rm test pytest -q`; all tests should pass.
- [ ] **Step 5: Commit.** Use the message `feat: Trident→Meridian sample project with e2e test`.

### Task 10: HTML report

**Files:**
- Create: `backend/app/report/{__init__,builder,routes}.py`, `backend/app/report/templates/report.html.j2`, `backend/tests/test_report.py`

**Interfaces:**
- Produces:
  - `get_notes(conn, project_id) -> ReportNotes(executive_summary: str, risks: str)` and `put_notes(conn, project_id, ReportNotes)`. Both texts are Markdown-lite: paragraphs and `- ` bullets, rendered by escaping and then converting. No raw HTML passes through.
  - `build_report_html(studio, project_id, generated_at: datetime) -> str` renders a self-contained HTML file with inline CSS only, **no** external URLs, and print styles. Its sections, in order:
    1. Title and project
    2. Environment: source and destination server/database only, never credentials
    3. Executive summary
    4. Migration results: one row per entity with source → staged → loaded → rejected, plus a balanced ✓/✗
    5. Lookup mappings applied, per type, showing source → target display, with unmapped values highlighted
    6. Column mappings per entity
    7. Rejects: a reason summary, then up to 25 sample rows per entity
    8. Risks and open items. These are the notes text plus automatic items for unmapped values, failed runs and inactive products with stock.
    9. Run timeline
    10. Sign-off block with Customer and Consultant name/date lines
  - Routes:
    - `GET`/`PUT /api/projects/{id}/report/notes`
    - `GET /api/projects/{id}/report.html`, which returns `Content-Disposition: attachment; filename="<slug>-migration-report-YYYYMMDD.html"` and logs a `report_generated` event
    - `GET /api/projects/{id}/report/preview`, the same HTML inline

- [ ] **Step 1: Write failing tests.** These reuse the completed migration from the e2e helper, refactored into a shared session fixture `migrated_sample` in `conftest.py`.
  - `test_report_self_contained`: no `http://`, `https://` or `<script src` appears in the HTML.
  - `test_report_has_counts_and_unmapped`: the HTML contains every entity name, the string `N90` and the CSS class `unmapped`.
  - `test_report_never_leaks_password`: the sa password string isn't in the HTML.
  - `test_notes_escaped`: a summary of `<script>alert(1)</script>` comes out escaped.
  - `test_download_headers`.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.** Use the `frontend-design` skill for the report's visual direction: it's a customer-facing document and should look like one.
- [ ] **Step 4: Run the tests and confirm they pass.** Then save one report to the scratchpad and open it in a browser to check it visually.
- [ ] **Step 5: Commit.** Use the message `feat: shareable HTML migration report`.

### Task 11: Cleanup, demo reset, step status

**Files:**
- Create: `backend/app/cleanup/{__init__,service,routes}.py`, `backend/app/projects/status.py`, `backend/tests/{test_cleanup,test_status}.py`
- Modify: `backend/app/demo/routes.py`

**Interfaces:**
- Produces:
  - `cleanup.cleanup_project(studio, project_id, mode: Literal['truncate','drop'], confirm: str) -> CleanupResult(truncated: list[str], dropped: list[str], schema_dropped: bool, schema_kept_reason: str|None)`.
    - The `confirm` value must equal the destination database name. Otherwise it raises `ConfirmationMismatch` (HTTP 422).
    - **truncate** truncates this project's `etl.stg_*` tables and deletes this project's rows from `lookup_map`, `rejects` and `run_log`.
    - **drop** drops this project's staging tables and deletes its rows. It then drops `lookup_map`, `rejects`, `run_log` and the `etl` schema **only if** no other project's staging tables and no other project's rows remain. Otherwise it sets `schema_kept_reason` to something like `"etl schema still used by project 'X'"`.
    - Both modes log a `cleanup` event.
  - `demo.routes`: `POST /api/demo/reset` with body `{confirm: "RESET"}` calls `reset_demo_databases()` and logs nothing. Project metadata is kept.
  - `status.step_status(studio, project_id) -> dict[Literal['source','extraction','lookups','load','report','cleanup'], Literal['todo','done','warning']]`. The rules:

    | Step | Done when | Warning when |
    |---|---|---|
    | source | A source connection tests OK, or there's at least one CSV file | |
    | extraction | Every entity's latest extract succeeded | Any latest extract failed |
    | lookups | There are lookup types and `unmapped_count == 0` | Unmapped values exist |
    | load | Every entity's latest load succeeded and balanced | Any failed or unbalanced |
    | report | A `report_generated` event exists | |
    | cleanup | A `cleanup` event newer than the latest run exists | |

    Each step is `todo` otherwise. Route: `GET /api/projects/{id}/status`.

- [ ] **Step 1: Write failing tests.**
  - `test_cleanup.py::test_confirm_mismatch_422`.
  - `test_cleanup.py::test_truncate_keeps_tables`: each stg table exists and has 0 rows.
  - `test_cleanup.py::test_drop_with_other_project_keeps_schema`: project B's `stg_*` tables and rows remain, `schema_dropped` is false, and `schema_kept_reason` mentions B.
  - `test_cleanup.py::test_drop_last_project_drops_schema`: `SCHEMA_ID('etl') IS NULL` afterwards.
  - `test_status.py::test_status_progression` checks the statuses after create, extract, refresh (warning from 3 unmapped), load, report and cleanup.
  - `test_demo_reset_restores_seed`: Meridian `Customer` has 0 rows after a reset. This test resets the temp copies through the `names` parameter of `reset_demo_databases`; it never touches the real demo databases.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.**
- [ ] **Step 5: Commit.** Use the message `feat: cleanup, demo reset and step status`.

### Task 12: Frontend shell — projects list, workspace, stepper

**Files:**
- Create: `frontend/*` (Vite React TS app), `frontend/src/{main,App}.tsx`, `src/api/{client,types}.ts`, `src/styles/tokens.css`, `src/pages/{ProjectList,ProjectWorkspace,Settings}.tsx`, `src/components/{Stepper,ConfirmDialog,RunBadge,DataGrid}.tsx`, `src/test/{Stepper,ProjectList}.test.tsx`
- Modify: `Dockerfile` (add a `web` stage on `node:22-alpine` that runs `npm ci && npm run build`, then copy `dist` into the runtime at `/srv/web`), `backend/app/main.py` (serve `/srv/web` with SPA fallback to `index.html` for non-`/api` paths)

**Interfaces:**
- Consumes: every `/api` route from Tasks 3 to 11.
- Produces:
  - `api/client.ts` exports `api<T>(path: string, init?: RequestInit): Promise<T>`, which throws `ApiError {status, detail, body}`.
  - `api/types.ts` mirrors the backend models as TypeScript types.
  - Routes:
    - `/` is the project list.
    - `/projects/:id/:step` is the workspace, where `step` is one of `source|extraction|lookups|load|report|cleanup`.
    - `/settings`.
  - `Stepper` props: `{steps: {key, label, status: 'todo'|'done'|'warning'}[], active: string, onSelect(key)}`.
  - `DataGrid` props: `{columns: string[], rows: unknown[][], maxHeight?: number}`. It renders a sticky header and `NULL` in muted style.
  - `ConfirmDialog` props: `{title, body, confirmText: string, actionLabel, onConfirm}`. The action button is disabled until the typed text equals `confirmText`.

- [ ] **Step 1: Pick the visual direction.** Invoke the `frontend-design` skill and record the chosen direction (type, color tokens, density) in `src/styles/tokens.css` comments. Use a professional "consulting tool" look. Avoid default component-library styling.
- [ ] **Step 2: Write failing tests.**
  - `Stepper.test.tsx`: renders 6 steps in spec order. A `warning` step has `aria-label` containing "needs attention". Clicking calls `onSelect`.
  - `ProjectList.test.tsx` mocks `fetch`, lists the projects, and checks that "New sample project" POSTs to `/api/demo/sample-project` and navigates to `/projects/<id>/source`.
- [ ] **Step 3: Run the tests and confirm they fail.** Run `cd frontend && npx vitest run`. This one command can use host Node; otherwise run `docker run --rm -v "$PWD/frontend:/w" -w /w node:22-alpine sh -c "npm ci && npx vitest run"`.
- [ ] **Step 4: Implement** the shell, the pages, the Settings page and the SPA serving.
  - The project list offers "New project", "New sample project" and delete. Delete goes through a ConfirmDialog with the project name.
  - The workspace has the stepper on the left and the step content on the right, and polls `/status` after every mutation.
  - The Settings page shows whether AI is enabled from `/api/settings`, which returns `{ai_enabled: bool, model: str|null}` in Plan 1 (always `ai_enabled:false` until Plan 2). It also has "Reset demo databases" behind a ConfirmDialog with `RESET`.
- [ ] **Step 5: Run the tests and confirm they pass.** Then run `docker compose up --build -d`, open `http://localhost:8080` and confirm the list and the workspace render.
- [ ] **Step 6: Commit.** Use the message `feat: web UI shell`.

### Task 13: Frontend — Source and Extraction steps

**Files:**
- Create: `src/steps/{SourceStep,ExtractionStep}.tsx`, `src/components/{SqlEditor,EntityList}.tsx`, `src/test/ExtractionStep.test.tsx`

**Interfaces:**
- Produces: `SqlEditor` props `{value, onChange, height?, readOnly?}`. It wraps `@monaco-editor/react` with `loader.config({ monaco })` imported from the `monaco-editor` package, so it works **offline**, and uses language `sql`. `EntityList` props: `{entities, selectedId, onSelect, onAdd}`.
- Behavior:
  - **Source.**
    - The connection forms for source and destination include a Test button that shows `{ok, message}`.
    - The source table browser lists tables with row counts, and clicking a table shows a 50-row preview in a DataGrid.
    - The CSV panel handles upload, the file list (with encoding, delimiter and row count), preview and delete.
  - **Extraction.**
    - The left side shows the entity list. The right side shows the entity form: name, run order, source kind (sql or csv, with a file picker for csv) and target table, chosen from destination tables.
    - It also has the SqlEditor for `extract_sql`, plus Preview (`preview_query`), Save, Run extract and Run all.
    - Run results show a RunBadge with status, rows and duration and the error text, alongside a staging preview.
- [ ] **Step 1: Write the failing test** `ExtractionStep.test.tsx`. A failed run response shows the error text, and RunBadge has status `failed`. Selecting source kind `csv` hides the SQL editor and shows the file picker.
- [ ] **Step 2: Run the test and confirm it fails.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.** Then check in the browser that, on the sample project, Extract all gives 8 green badges.
- [ ] **Step 5: Commit.** Use the message `feat: source and extraction screens`.

### Task 14: Frontend — Lookups and Load steps

**Files:**
- Create: `src/steps/{LookupsStep,LoadStep}.tsx`, `src/components/MappingGrid.tsx`, `src/test/{LookupsStep,LoadStep}.test.tsx`

**Interfaces:**
- Produces: `MappingGrid` props `{rows: ColumnMapping[], lookupTypes, onChange(rows)}`. Each row has a target column (read-only), a kind select, a source expression input, a lookup type select (when the kind is lookup) and status chips (suggested, accepted or rejected) with Accept and Reject buttons. The `origin`, `confidence` and `rationale` columns render when present; Plan 2 fills them.
- Behavior:
  - **Lookups.**
    - The left side shows the lookup types with unmapped-count badges. The right side has the definition form (name, source query in the SqlEditor, target table, key and display columns), a Refresh values button and a values table.
    - Each row of the values table shows the source value, a target select (from `/targets`) and a status. A filter offers All, Unmapped and Mapped.
  - **Load.**
    - Per entity, there's a "Column mapping" tab with the MappingGrid (Scaffold from target, Save) and a "Load script" tab.
    - The Load script tab has the SqlEditor, an Insert template button (enabled only when the script is empty) and Save.
    - Run load and Run all are present. When they return 409, a banner reads "N lookup values are unmapped — those rows will be rejected" and offers a Load anyway button that sends `allow_unmapped=true`.
    - A validation table at the bottom shows source, staged, loaded and rejected with a balanced ✓/✗. A rejects drawer lists reasons with counts and sample rows.
- [ ] **Step 1: Write failing tests.**
  - `LookupsStep.test.tsx`: the Unmapped filter shows only unmapped rows, and choosing a target PUTs `/api/lookup-values/{id}` with `status:'mapped'`.
  - `LoadStep.test.tsx`: a 409 shows the banner with the count, and Load anyway calls the endpoint with `allow_unmapped=true`. In the MappingGrid, setting the kind to `lookup` without a type and then saving surfaces the 422 message against that row.
- [ ] **Step 2: Run the tests and confirm they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and confirm they pass.** Then check in the browser that the sample shows 3 unmapped values, the load banner appears, and after Load anyway the validation table is all balanced.
- [ ] **Step 5: Commit.** Use the message `feat: lookups and load screens`.

### Task 15: Frontend — Report and Cleanup, README, final smoke

**Files:**
- Create: `src/steps/{ReportStep,CleanupStep}.tsx`, `src/test/CleanupStep.test.tsx`, `README.md`

**Behavior:**
- **Report.** The executive summary and risks text areas save with PUT notes. The report preview appears in an `<iframe srcdoc>` with a Download HTML button. In Plan 1 a disabled "Draft with AI" button carries a tooltip saying it needs `ANTHROPIC_API_KEY`.
- **Cleanup.** There are two options, Clear staging data and Drop the etl schema, each explained in a sentence. A ConfirmDialog asks the user to type the destination database name. The result panel shows the truncated and dropped tables and any `schema_kept_reason`.
- **README.** It covers:
  - What it is, in two sentences
  - `cp .env.example .env && docker compose up`
  - How to run the backend and frontend tests
  - A 5-minute demo script: new sample project, extract all, resolve one unmapped lookup (H → Open), load anyway, review validation and rejects, download the report, then cleanup and reset the demo
  - An architecture diagram, in ASCII or Mermaid

- [ ] **Step 1: Write the failing test** `CleanupStep.test.tsx`. Drop stays disabled until the database name is typed exactly, and a result with `schema_kept_reason` shows that reason.
- [ ] **Step 2: Run the test and confirm it fails.**
- [ ] **Step 3: Implement the screens and write the README.**
- [ ] **Step 4: Run the full verification.** All of these must pass:
  - `docker compose --profile test run --rm test pytest -q`
  - the frontend vitest
  - `docker compose down -v && docker compose up --build -d`, then run the README demo script end to end in the browser and open the downloaded report from disk with networking disabled to confirm it renders offline.
- [ ] **Step 5: Commit.** Use the message `feat: report and cleanup screens, README`.

---

## Next: Plan 2 (AI assists)

Plan 2 gets written after this plan is merged. It covers Claude integration for the following:
- source explanation and data-quality flags
- extract-script drafting and explanation
- lookup value suggestions with confidence scores
- column-mapping suggestions, which replace `scaffold_mappings`
- load-script drafting from the approved grid
- post-run fix suggestions
- report summary and risks

It also adds the `ai_interaction` audit table and the schema-only privacy toggle. Plan 1 already leaves room for this: the `origin`, `confidence` and `rationale` columns, the `/api/settings.ai_enabled` flag and the disabled AI buttons.
