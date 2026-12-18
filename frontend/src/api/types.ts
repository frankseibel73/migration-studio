// TypeScript mirrors of the backend's pydantic models (backend/app/**). Datetimes arrive as ISO strings.

export interface ConnectionIn {
  server: string;
  port: number;
  database_name: string;
  username: string;
  password?: string | null; // null/omitted keeps the stored password
  trust_cert: boolean;
}

export interface ConnectionOut {
  server: string;
  port: number;
  database_name: string;
  username: string;
  trust_cert: boolean;
  has_password: boolean;
}

export type ConnectionRole = "source" | "destination";

export interface ProjectIn {
  name: string;
  description?: string;
}

export interface ProjectSummary {
  id: number;
  name: string;
  description: string;
  updated_at: string;
}

export interface ProjectDetail extends ProjectSummary {
  created_at: string;
  source: ConnectionOut | null;
  destination: ConnectionOut | null;
}

export interface TestResult {
  ok: boolean;
  message: string;
}

export type StepKey = "source" | "extraction" | "lookups" | "load" | "report" | "cleanup";
export type StepStatus = "todo" | "done" | "warning";
export type ProjectStatus = Record<StepKey, StepStatus>;

// --- source -------------------------------------------------------------
export interface SourceColumn {
  name: string;
  data_type: string;
  max_length: number | null;
  nullable: boolean;
}

export interface SourceTable {
  schema: string;
  name: string;
  row_count: number;
  columns: SourceColumn[];
}

export interface Preview {
  columns: string[];
  rows: unknown[][];
}

export interface CsvFileRecord {
  id: number;
  original_name: string;
  columns: string[];
  row_count: number;
  encoding: string;
  delimiter: string;
}

// --- entities / runs ------------------------------------------------------
export type SourceKind = "sql" | "csv";

export interface EntityIn {
  name: string;
  run_order?: number;
  source_kind?: SourceKind;
  csv_file_id?: number | null;
  extract_sql?: string | null;
  load_sql?: string | null;
  target_table?: string;
}

export interface Entity {
  id: number;
  project_id: number;
  name: string;
  run_order: number;
  source_kind: SourceKind;
  csv_file_id: number | null;
  extract_sql: string | null;
  load_sql: string | null;
  staging_table: string;
  target_table: string;
}

export type RunPhase = "extract" | "load";
export type RunStatus = "running" | "succeeded" | "failed";

export interface Run {
  id: number;
  project_id: number;
  entity_id: number | null;
  phase: RunPhase | string;
  status: RunStatus | string;
  started_at: string;
  ended_at: string | null;
  rows_staged: number | null;
  rows_loaded: number | null;
  rows_rejected: number | null;
  error_text: string | null;
}

export interface SqlTemplate {
  sql: string;
}

export interface UnmappedConflict {
  detail: string;
  unmapped_count: number;
  unrefreshed_types: string[];
}

// --- lookups --------------------------------------------------------------
export interface LookupTypeIn {
  name: string;
  source_query: string;
  target_table: string;
  target_key_column: string;
  target_display_column: string;
}

export interface LookupType extends LookupTypeIn {
  id: number;
  project_id: number;
  unmapped_count: number;
  /** 0 = never refreshed; the load is blocked until every type has values. */
  value_count: number;
}

export type LookupValueStatus = "mapped" | "unmapped" | "ignored";

export interface LookupValue {
  id: number;
  lookup_type_id: number;
  source_value: string;
  target_key: string | null;
  target_display: string | null;
  status: LookupValueStatus;
  origin: string;
  confidence: number | null;
  rationale: string | null;
}

export interface LookupValueIn {
  target_key?: string | null;
  status: LookupValueStatus;
}

export interface TargetOption {
  key: string;
  display: string;
}

export interface RefreshResult {
  added: number;
  total: number;
}

/** One lookup type's outcome of POST /api/projects/{id}/lookups/refresh ("Refresh all"). */
export interface TypeRefreshResult {
  lookup_type_id: number;
  name: string;
  ok: boolean;
  added: number;
  total: number;
  error: string | null;
}

// --- mappings -------------------------------------------------------------
export type MappingKind = "column" | "expression" | "lookup" | "constant" | "unmapped";

export interface ColumnMappingIn {
  target_table: string;
  target_column: string;
  kind: MappingKind;
  source_expression?: string | null;
  lookup_type_id?: number | null;
  status?: "suggested" | "accepted" | "rejected";
  origin?: "manual" | "ai" | "sample";
  confidence?: number | null;
  rationale?: string | null;
}

export interface ColumnMapping extends ColumnMappingIn {
  id: number;
  entity_id: number;
  position: number;
}

export type DestinationColumn = SourceColumn;

// --- validation / rejects -----------------------------------------------
export interface EntityCounts {
  entity_id: number;
  entity: string;
  source_rows: number | null;
  staged: number;
  loaded: number;
  rejected: number;
  last_extract: Run | null;
  last_load: Run | null;
  balanced: boolean;
}

export interface Reject {
  id: number;
  entity: string;
  staging_key: string | null;
  reason: string;
  at: string;
}

// --- report / cleanup / demo / settings ------------------------------------
export interface ReportNotes {
  executive_summary: string;
  risks: string;
}

export interface CleanupResult {
  truncated: string[];
  dropped: string[];
  schema_dropped: boolean;
  schema_kept_reason: string | null;
}

export interface SampleProjectCreated {
  project_id: number;
}

export interface DemoResetResult {
  status: string;
  databases: string[];
}

export interface AppSettings {
  ai_enabled: boolean;
  model: string | null;
}
