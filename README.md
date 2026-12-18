# Migration Studio

Migration Studio is a web tool for moving ERP data from a SQL Server database or CSV files into a SQL Server destination through a staged, reviewable pipeline: extract, map lookups, load, validate, report, clean up. Everything runs in Docker with one command, and every load is count-reconciled per entity (staged = loaded + rejected, with a reason for every rejected row) so nothing disappears silently.

**Why it exists.** Real customer migrations are mostly judgment work: what does `CM_TERMS` mean, which legacy code maps to which new status, what do we do with the rows that don't fit? The goal is AI-assisted, human-in-the-loop migration, where a model drafts and explains and a person approves every change. Plan 1 (this repository) is the complete non-AI pipeline, with the hooks AI will plug into. Plan 2 adds Claude (see the [roadmap](#roadmap)).

> Both ERPs in the demo, "Trident ERP v4" (source) and "Meridian Cloud ERP" (destination), are fictional. All data is synthetic.

## Screenshots

| Extraction | Lookups |
|---|---|
| ![Extraction step](docs/images/extraction.png) | ![Lookups step](docs/images/lookups.png) |
| **Load** | **Report** |
| ![Load step](docs/images/load.png) | ![Report step](docs/images/report.png) |
| **Cleanup** | |
| ![Cleanup step](docs/images/cleanup.png) | |

## Quick start

Requires only Docker.

```bash
cp .env.example .env && docker compose up --build
```

Open <http://localhost:8080>. SQL Server listens on `localhost:1433` (user `sa`, password from `.env`). The first start seeds the two demo databases, which takes a minute.

**Apple Silicon.** The SQL Server image is amd64 only. In Docker Desktop enable *Use Rosetta for x86_64/amd64 emulation on Apple Silicon* (Settings, General) before the first start.

## Security

This is a local demo, not a hardened service:

- There is no authentication. Anyone who can reach port 8080 can use every feature.
- Extract, lookup and load scripts are arbitrary T-SQL, run as `sa` against the configured servers.
- Change `MSSQL_SA_PASSWORD` in `.env` from the published default before the first start.
- Both ports (8080 and 1433) are bound to `127.0.0.1` in `docker-compose.yml`, so they are reachable from this machine only. Keep it that way.

## 5-minute demo

1. **New sample project.** On the project list choose *New sample project*. It creates "Trident to Meridian (sample)" with connections, eight entities, extract scripts, load scripts and column mappings already in place. (If a sample already exists on the demo destination, you are offered to replace it: type `REPLACE`.)
2. **Extract all.** On *Extraction* run everything. Eight entities stage 9,968 rows (customers, vendors, products, sales and purchase orders and lines, plus warehouse counts from a CSV sheet).
3. **Resolve one unmapped lookup.** On *Lookups* choose *Refresh all* to collect the legacy codes of all five lookup types (the sample's known mappings are applied automatically). Three codes have no destination value: payment term `N90`, unit of measure `PK6` and order status `H`. Map `H` to *Open*. (Loading before the lookups are refreshed is refused outright, with no *Load anyway*.)
4. **Load anyway.** On *Load* choose *Run all*. The gate refuses because two values are still unmapped. Choose *Load anyway* and those rows become rejects with a reason.
5. **Review validation and rejects.** Every entity shows staged = loaded + rejected. Open the rejects to see reasons such as `Unmapped payment term 'N90'` or `Invalid order date '20231345'`.
6. **Download the report.** On *Report* write a short summary and risks, then *Download HTML*. The file is fully self-contained and opens offline.
7. **Cleanup and reset.** On *Cleanup* clear staging data (type the destination database name to confirm). In *Settings* use *Reset demo databases* (type `RESET`) to start over.

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>React + TypeScript SPA"] -->|"/api (JSON, HTML report)"| A["FastAPI app :8080<br/>serves the SPA and the API"]
    A -->|metadata| S[("MigrationStudio<br/>projects, scripts, runs")]
    subgraph SQL["SQL Server :1433"]
        S
        T[("TridentERP<br/>fictional source")]
        M[("MeridianERP<br/>destination + etl schema")]
    end
    A -->|extract queries| T
    A -->|staging, lookups, load, rejects| M
    C["CSV upload"] --> A
```

- The `MigrationStudio` database holds project metadata only (connections with Fernet-encrypted passwords, entities, scripts, mappings, run history).
- Extraction lands source rows in `etl.stg_<entity>` tables inside the destination. The `etl` schema also holds `lookup_map`, `rejects` and `run_log`.
- Each load script runs in one transaction. If it fails, everything rolls back (rejects included) and the run shows the SQL error.
- All custom scripts are T-SQL.

## The six steps

1. **Source.** Connect to SQL Server or upload CSV files, browse tables and columns, test connections.
2. **Extraction.** One entity per business object, each with an editable T-SQL extract query. Staging tables are rebuilt on every run.
3. **Lookups.** Discover distinct legacy code values (trimmed, case-folded, NULL excluded), map them to destination keys, or ignore them. Unmapped values are surfaced before load.
4. **Load.** A column-mapping grid per entity, a generated and editable T-SQL load script, run one or all, then a validation table that reconciles source, staged, loaded and rejected rows, with a rejects browser.
5. **Report.** Executive summary and risks, live preview, and a self-contained printable HTML download.
6. **Cleanup.** Clear this project's staging data or drop the `etl` schema, behind a typed confirmation. Other projects on the same destination are never touched.

## The demo data story

The Trident database is seeded with deliberate problems, so a clean-looking run still has something to say. Expected results for the sample project:

| Entity | Staged | Seeded issue | Rejects (H mapped to Open) |
|---|---:|---|---:|
| Customers | 400 | 10 duplicates, 3 customers with an unmapped payment term (`N90`) | 13 |
| Vendors | 120 | none | 0 |
| Products | 1,500 | 5 with an unmapped unit of measure (`PK6`) | 5 |
| SalesOrders | 1,200 | 8 invalid dates (`00000000`, `20231345`), 6 with status `H` | 8 (14 if `H` is left unmapped) |
| SalesOrderLines | 4,214 | 12 orphan lines, plus lines of rejected headers | 28 (40 if `H` is left unmapped) |
| PurchaseOrders | 400 | none | 0 |
| PurchaseOrderLines | 1,410 | none | 0 |
| InventoryBalances (CSV) | 724 | 4 unknown SKUs, 3 negative quantities | 7 |

Also seeded and handled without rejecting: 15 malformed customer emails (loaded as NULL) and 20 inactive products that still hold stock (loaded, then flagged in the report). Totals after the demo script (`H` mapped to Open): 9,968 staged, 9,907 loaded, 61 rejected.

The counts come from `db/trident/seed_manifest.json`. `backend/tests/test_e2e_sample.py` asserts the baseline with `H` left unmapped (all three codes unmapped, loaded with *Load anyway*): 9,968 staged, 9,889 loaded, 79 rejected, every entity balanced. The 61-reject figure is the demo-script variant and is not asserted by that test.

## Running the tests

```bash
# backend (spins up SQL Server in Docker; about 2 minutes)
docker compose --profile test run --rm test pytest -q

# frontend
cd frontend && npm ci && npx vitest run && npx tsc -b
# or without a local Node install:
docker run --rm -v "$PWD/frontend":/app -w /app node:22-alpine sh -c "npm ci && npx vitest run && npx tsc -b"
```

## Project layout

```
backend/app/        FastAPI app: projects, source, entities, etl (extract/load/validation),
                    lookups, mapping, report, cleanup, demo
backend/tests/      pytest suite, including the end-to-end sample migration
frontend/src/       React app: steps/ (the six screens), components/, api/, styles/
db/                 Trident and Meridian schemas, seed generator and manifest, CSV sample, studio schema
docs/               design spec, implementation plan, screenshots
Dockerfile          multi-stage: builds the SPA, then the Python runtime
docker-compose.yml  sqlserver, db-init, app, and a test profile
```

## Roadmap

Plan 2 adds Claude as an assistant at each step, always as a proposal a human accepts, edits or rejects. It never executes anything. The tool stays fully usable without an API key; today the only AI control is the disabled *Draft with AI* button on the Report step.

- Source: explain tables and columns in business terms, flag data-quality issues from samples.
- Extraction: draft extract scripts, explain pasted ones.
- Lookups: suggest value matches with confidence scores and rationale.
- Load: suggest column mappings (replacing the scaffold), draft load scripts from the approved grid, and suggest fixes after a failed run.
- Report: draft the executive summary and risks.
- An `ai_interaction` audit table and a schema-only privacy toggle, so sensitive sample rows are never sent.

Plan 1 already leaves room for this: `origin`, `confidence` and `rationale` columns on mappings and lookup values, an `ai_enabled` flag in `/api/settings`, and the disabled *Draft with AI* button. Set `ANTHROPIC_API_KEY` in `.env` once Plan 2 lands; it is unused today and never stored or displayed.
