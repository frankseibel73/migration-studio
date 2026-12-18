# Data Migration Tool — Design

Date: 2026-12-17
Status: Draft for approval

## 1. Intent and the why

A web-based, AI-assisted data migration tool that moves ERP data from a **SQL Server database or CSV files** into a **SQL Server destination**, through a staged, reviewable pipeline. It runs entirely in Docker.

It is a **reference implementation** of AI-assisted, human-in-the-loop data migration. The story it must tell: *"AI accelerates real customer data work, while a human stays in control of every change."* It should feel like something a consultant would actually use on a customer engagement, not a toy CRUD app.

## 2. Goals

- One-command startup: `docker compose up` brings up the app plus a SQL Server with demo source and destination ERP databases already seeded.
- Multiple **projects**, saved and reopenable later, each progressing through these steps:
  1. **Data Source** — connect to a SQL Server source, or upload CSV files.
  2. **Extraction** — custom scripts land source data in staging tables in the destination's `etl` schema.
  3. **Lookup Mapping** — map lookup values that differ between systems (payment terms, UoM, statuses, etc.).
  4. **Load** — custom scripts move data from `etl` staging into destination tables.
  5. **Report** — downloadable, self-contained HTML report shareable with the customer.
  6. **Cleanup** — clear staging data or drop the `etl` schema entirely.
- **AI assistance wherever it makes sense** (Claude via the Anthropic API), always as a suggestion a human reviews and approves:

  | Step | AI assistance |
  |---|---|
  | Source | Profiles source schema / CSV headers and explains in business terms what tables & columns mean ("`CUSTMAST` = customer master; `CM_TERMS` = payment terms code"). Flags data-quality issues seen in samples. |
  | Extraction | Drafts extraction scripts; explains any script the user pastes in. |
  | Lookups | Suggests source→target value matches with a confidence score and rationale; flags values it can't match. |
  | Load | Drafts staging→destination load scripts using the destination schema and the lookup map; after a run, reads row counts/errors and suggests fixes. |
  | Report | Writes the executive summary plus risks and open items for the customer. |
  | Cleanup | None — confirm-and-run. |

- The tool is fully usable **without an API key**; AI features are visibly disabled, not broken.

## 3. Non-goals

- Authentication, users, roles, multi-tenant concerns.
- Destinations other than SQL Server; sources other than SQL Server and CSV.
- Scheduling, incremental/delta loads, CDC.
- Large-volume performance tuning (demo scale: up to ~tens of thousands of rows per table).
- Production hardening (secrets vaults, HA, etc.). Reasonable hygiene only.

## 4. Anti-goals (would be failure even if it "works")

- AI that executes SQL or writes data without explicit human approval.
- Requiring anything other than Docker on the demo machine.
- Demo ERPs that resemble real products by name/branding (both are fictional).
- A UI that looks like a generic admin template — it must look deliberate and professional in a screen-share.
- Two demo databases so similar the mapping work looks trivial.

## 5. Constraints

- Developer machine: Intel Mac (x86_64), Docker 24 available. Official `mcr.microsoft.com/mssql/server:2022-latest` runs natively.
- Stack (decided): **Python (FastAPI) backend + React frontend.**
- SQL dialect for all custom scripts: T-SQL.
- Anthropic API key supplied via environment variable (`ANTHROPIC_API_KEY`); never stored in the database or shown in the UI.

## 6. Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. No AI** | Solid domain tool, but doesn't differentiate for AI-focused roles. | Rejected |
| **B. AI copilot at each step** | Human-in-the-loop; strongest human-in-the-loop story; works without AI. | **Chosen** (by user) |
| **C. AI-first autonomous agent** | Flashy, but hard to trust/explain and hides domain judgment. | Rejected |

Stack:

| Stack | Trade-off | Decision |
|---|---|---|
| **Python FastAPI + React** | Lingua franca of AI roles; best AI SDK + data tooling. | **Chosen** (by user) |
| .NET + React | Best SQL Server tooling, but signals "enterprise .NET dev". | Rejected |
| Next.js / TypeScript | One language, weaker data tooling, no better AI signal. | Rejected |

## 7. Architecture (decided at the "how" level)

```
docker compose
 ├─ app          FastAPI (Python 3.12) serving API + built React SPA  :8080
 │                ├─ pyodbc + ODBC Driver 18 for SQL Server
 │                ├─ anthropic Python SDK
 │                └─ uploaded CSVs on a mounted volume
 ├─ sqlserver    SQL Server 2022 Developer                              :1433
 │                ├─ TridentERP      (demo SOURCE)
 │                ├─ MeridianERP     (demo DESTINATION, holds `etl` schema)
 │                └─ MigrationStudio (tool metadata: projects, scripts, runs…)
 └─ db-init      one-shot container that creates & seeds the three DBs
```

### 7.1 Data flow

1. **Extraction** scripts are `SELECT` queries authored against the **source** (or, for CSV, a column selection/rename over the uploaded file). The tool executes them, streams the result set, and lands it into `etl.stg_<name>` in the **destination**, creating the staging table from the result shape. This works even when source and destination are on different servers. Each extraction run records row counts and duration.
2. **Lookup mappings** are stored in tool metadata and materialized into `etl.lookup_map (lookup_type, source_value, target_value)` in the destination before load, so load scripts can simply `JOIN` it.
3. **Load** scripts are T-SQL executed in the destination (staging → target tables), in a user-defined order, each wrapped in a transaction. Rows that fail validation are written to `etl.rejects` with a reason so the report can show them.
4. **Validation** after load: per entity, staged vs. loaded vs. rejected counts.
5. **Cleanup**: either `TRUNCATE` all `etl.stg_*` tables, or `DROP` every object in `etl` and the schema. Requires typed confirmation; recorded in project history.

### 7.1a Entities, rejects and counts (builder's call, reviewable)

- An **Entity** is the unit of migration (e.g. Customer, Item, SalesOrder). Each entity has: one extraction script → one staging table `etl.stg_<entity>`; one or more load scripts; target table(s); a run order. Counts in validation and the report are per entity.
- **Load script convention**, enforced by the template the tool (and AI) starts from: (1) insert invalid staging rows into `etl.rejects (entity, staging_key, reason, run_id)`; (2) insert/merge only the rows that weren't rejected into the target; (3) all within one transaction. If the script still throws, the whole script rolls back and the run is marked failed with the SQL error (the AI can then suggest a fix). Loaded count = target rows inserted/updated by the run, reported by the script via `@@ROWCOUNT` into `etl.run_log`.
- Sample load scripts are **idempotent** (MERGE on the source natural key kept in a `LegacyCode`/`SourceKey` column), so re-runs don't duplicate.

### 7.1a-2 Column mapping (decided by user)

- Inside the **Load** step, each entity has a reviewable **column-mapping grid**: destination table.column ← source staging column / expression / lookup type / constant, with AI-suggested rows showing confidence and rationale, and Accept / Edit / Reject per row.
- The approved grid is stored in project metadata and is the primary input when the AI drafts that entity's load script. Users may still hand-edit the script afterwards; the grid is the documented intent and appears in the report.

### 7.1b Connections

- Both **source and destination** connections are configurable per project and stored (password encrypted). New projects default to the demo `TridentERP` source and `MeridianERP` destination, so the demo needs zero setup but can point at an external SQL Server when needed.
- The tool creates the `etl` schema and its fixed tables (`lookup_map`, `rejects`, `run_log`) on the destination on first use.

### 7.1c Lookups

- A **lookup type** (e.g. PaymentTerms) defines: source values = distinct values of a chosen staging column (or a custom query); target values = a chosen destination table's key column + display column.
- `etl.lookup_map.target_value` holds the destination **key**; the UI shows display text. The AI matches source values against the actual target list, so confidence scores are meaningful. Unmapped values are surfaced before load is allowed (with an explicit "load anyway; they'll be rejected" override).

### 7.1d Demo reset

- A **Reset demo databases** action (settings page) restores TridentERP and MeridianERP to seed state, so a demo can be rerun reliably. Separate from project Cleanup.

### 7.2 Project persistence (MigrationStudio DB)

Projects, source connections (passwords encrypted at rest with an app key from env), uploaded file references, scripts (with version history), lookup types and value maps, run history (per script: start/end, rows, errors), AI interactions (prompt summary, response, accepted/rejected), and cleanup events. Projects can be listed, opened, duplicated and deleted.

### 7.3 AI integration

- Anthropic Python SDK; model configurable via env, default to the latest most capable Claude model (`claude-opus-5-5`).
- AI receives schema metadata and a **small sample of rows** (configurable count; a project-level toggle sends schema only, for "sensitive customer data" demos).
- Structured outputs (tool use / JSON schema) for lookup suggestions and column mappings so results render as reviewable tables, not prose.
- Every suggestion is presented as a diff/proposal with Accept / Edit / Reject. AI never executes anything.
- Responses stream into the UI where they are prose or SQL.

### 7.4 UI

React + TypeScript (Vite). Project list → project workspace with a left-hand stepper (Source, Extraction, Lookups, Load, Report, Cleanup) showing per-step status. SQL editing in Monaco with T-SQL highlighting. An AI side panel available on every step except Cleanup. Results grids for previews and run outcomes.

## 8. Demo databases (both fictional)

Same business domain (wholesale distribution), deliberately different designs so mapping is real work.

**Source — "Trident ERP v4"** (legacy, on-prem, 1990s style)
- Cryptic uppercase names: `CUSTMAST`, `VENDMAST`, `ITEMMAST`, `SOHDR`/`SODTL`, `POHDR`/`PODTL`, `INVBAL`, `CODES` (one generic code table for terms, UoM, status, ship-via).
- Char codes (`'N30'`, `'EA'`, `'CS12'`), `'Y'/'N'` flags, dates as `CHAR(8)` `YYYYMMDD`, single address block columns, combined contact name, money as `DECIMAL(11,2)`.
- Seeded data-quality issues: duplicate customers, trailing spaces, invalid emails, bad/zero dates, orphan order lines, codes with no destination equivalent, inactive items with stock.

**Destination — "Meridian Cloud ERP"** (modern, normalized)
- PascalCase, `dbo` schema: `Customer`, `CustomerAddress`, `Contact`, `Vendor`, `Product`, `UnitOfMeasure`, `PaymentTerm`, `SalesOrder`/`SalesOrderLine`, `PurchaseOrder`/`PurchaseOrderLine`, `Warehouse`, `InventoryBalance`.
- Identity keys, FK constraints, separate lookup tables with different value vocabularies (`'Net 30 Days'`, `'Each'`, `'Case of 12'`), `DATE`/`DATETIME2`, `BIT` flags, check constraints that will reject bad data.
- Ships with its own reference data (UoM, terms, warehouses) but empty transactional/master tables.

**CSV demo set**: a few files representing data outside Trident (e.g., a warehouse spreadsheet of inventory counts, a vendor price list) with their own quirks (different header names, mixed date formats).

Volumes: roughly hundreds of customers/vendors, ~1–2k items, a few thousand order lines — enough to look real, small enough to run in seconds.

## 9. Report

Self-contained single HTML file (inline CSS, no external assets), printable. Contents: project & environment summary, AI-drafted (human-editable) executive summary, per-entity counts (source → staged → loaded → rejected), lookup mappings applied, rejects with reasons (sampled), risks & open items, run timeline, and sign-off section. Generated on demand and downloadable from the Report step.

## 9a. Timeline and build order

No hard deadline — target a few weeks. Build order (builder's call): (1) Docker + seeded demo DBs; (2) projects + full non-AI pipeline end-to-end on the sample project; (3) AI assists step by step (lookups, column mapping, script drafting, source explanation, run-fix suggestions, report summary); (4) polish, report design, reset demo. If time gets tight, cut first: explain-pasted-script, project duplication, script version history.

## 10. What's left to the builder

- Exact metadata DB schema, API route design, and React component structure.
- UI visual design within the "deliberate, professional" bar (anti-goal §4).
- Exact seed data generation method (scripted, deterministic seed).
- Prompt design for each AI assist.
- Test strategy details; at minimum backend unit tests for pipeline logic and an end-to-end smoke test of a full migration on the demo DBs.
- Whether to ship a pre-built example project (my recommendation: yes — a "Trident → Meridian" sample with working scripts so the full flow can be demoed in under 5 minutes, alongside the ability to start blank).
