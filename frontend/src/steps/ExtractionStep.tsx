import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useId, useMemo, useState } from "react";
import { api, ApiError, errorMessage, json } from "../api/client";
import { keys, useProjectMutation } from "../api/queries";
import type { CsvFileRecord, Entity, EntityIn, Preview, Run, SourceKind, SourceTable, SqlTemplate } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import DataGrid from "../components/DataGrid";
import EntityList from "../components/EntityList";
import RunBadge from "../components/RunBadge";
import { parseUtc } from "../lib/format";
import type { StepProps } from "../lib/steps";
import "./ExtractionStep.css";

const SqlEditor = lazy(() => import("../components/SqlEditor"));

interface Draft {
  name: string;
  run_order: number;
  source_kind: SourceKind;
  csv_file_id: number | null;
  target_table: string;
  extract_sql: string;
}

const toDraft = (e: Entity): Draft => ({
  name: e.name,
  run_order: e.run_order,
  source_kind: e.source_kind,
  csv_file_id: e.csv_file_id,
  target_table: e.target_table,
  extract_sql: e.extract_sql ?? "",
});

function duration(run: Run): string | null {
  if (!run.ended_at) return null;
  const ms = parseUtc(run.ended_at).getTime() - parseUtc(run.started_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return null;
  return ms < 1000 ? `${Math.max(ms, 1)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export default function ExtractionStep({ project }: StepProps) {
  const pid = project.id;
  const entitiesQ = useQuery({ queryKey: [...keys.project(pid), "entities"], queryFn: () => api<Entity[]>(`/api/projects/${pid}/entities`) });
  const csvQ = useQuery({ queryKey: [...keys.project(pid), "csv"], queryFn: () => api<CsvFileRecord[]>(`/api/projects/${pid}/csv`) });
  const destQ = useQuery({
    queryKey: [...keys.project(pid), "dest-tables"],
    queryFn: () => api<SourceTable[]>(`/api/projects/${pid}/destination/tables`),
    retry: false,
  });
  const runsQ = useQuery({ queryKey: [...keys.project(pid), "runs"], queryFn: () => api<Run[]>(`/api/projects/${pid}/runs`) });

  const entities = entitiesQ.data ?? [];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selected = entities.find((e) => e.id === selectedId) ?? null;
  // Open the first entity by default so the editor is never an empty pane.
  useEffect(() => {
    if (selectedId === null && entities.length > 0) setSelectedId(entities[0].id);
  }, [entities, selectedId]);
  const [dirty, setDirty] = useState(false);
  const [pendingNav, setPendingNav] = useState<(() => void) | null>(null);
  // Run `go` now, or after the user agrees to discard the open entity's unsaved edits.
  const guard = (go: () => void) => (dirty ? setPendingNav(() => go) : go());
  const [batch, setBatch] = useState<Run[] | null>(null);

  const lastRuns = useMemo(() => {
    const m: Record<number, Run> = {};
    for (const r of runsQ.data ?? []) {
      if (r.phase === "extract" && r.entity_id != null && !(r.entity_id in m)) m[r.entity_id] = r; // newest first
    }
    return m;
  }, [runsQ.data]);

  const add = useProjectMutation<Entity, void>(pid, {
    mutationFn: () => {
      const n = entities.length + 1;
      const body: EntityIn = {
        name: `Entity ${n}`,
        run_order: Math.max(0, ...entities.map((e) => e.run_order)) + 1,
        source_kind: "sql",
      };
      return api<Entity>(`/api/projects/${pid}/entities`, json("POST", body));
    },
    onSuccess: (e) => setSelectedId(e.id),
  });

  const runAll = useProjectMutation<Run[], void>(pid, {
    mutationFn: () => api<Run[]>(`/api/projects/${pid}/extract`, json("POST")),
    onSuccess: (runs) => setBatch(runs),
  });

  return (
    <div className="extraction">
      <div className="page__head extraction__head">
        <div>
          <h1>Extraction</h1>
          <p className="page__lede">
            One entity per destination table. Each extract rebuilds that entity&apos;s staging table in the
            destination&apos;s <code>etl</code> schema.
          </p>
        </div>
        <button
          type="button"
          className="btn btn--primary"
          disabled={entities.length === 0 || runAll.isPending}
          onClick={() => runAll.mutate()}
        >
          {runAll.isPending ? "Running…" : "Run all"}
        </button>
      </div>
      {runAll.isError && <p className="notice notice--error" role="alert">{errorMessage(runAll.error)}</p>}
      {add.isError && <p className="notice notice--error" role="alert">{errorMessage(add.error)}</p>}

      {batch && batch.length > 1 && (
        <RunResults
          label="Run all results"
          runs={batch}
          entities={entities}
          onDismiss={() => setBatch(null)}
        />
      )}

      <div className="extraction__cols">
        <EntityList
          entities={entities}
          selectedId={selectedId}
          onSelect={(id) => id !== selectedId && guard(() => { setSelectedId(id); setBatch((b) => (b && b.length > 1 ? b : null)); })}
          onAdd={() => guard(() => add.mutate())}
          adding={add.isPending}
          lastRuns={lastRuns}
        />
        <div className="extraction__detail">
          {entitiesQ.isError && <p className="notice notice--error" role="alert">{errorMessage(entitiesQ.error)}</p>}
          {selected ? (
            <EntityEditor
              key={selected.id}
              projectId={pid}
              entity={selected}
              csvFiles={csvQ.data ?? []}
              destTables={destQ.data ?? []}
              destError={destQ.isError ? errorMessage(destQ.error) : null}
              batch={batch}
              lastRun={lastRuns[selected.id]}
              onRan={(run) => setBatch([run])}
              onDeleted={() => setSelectedId(null)}
              onDirtyChange={setDirty}
              entities={entities}
            />
          ) : (
            <div className="panel extraction__empty">
              {entities.length === 0 && !entitiesQ.isLoading
                ? "Add an entity to define what gets extracted."
                : "Select an entity to edit its extract query."}
            </div>
          )}
        </div>
      </div>
      {pendingNav && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          body={<p>The open entity has edits that have not been saved. Switching away discards them.</p>}
          confirmText="discard"
          actionLabel="Discard changes"
          tone="primary"
          onConfirm={() => { const go = pendingNav; setPendingNav(null); setDirty(false); go(); }}
          onCancel={() => setPendingNav(null)}
        />
      )}
    </div>
  );
}

function RunResults({
  runs, entities, label, onDismiss,
}: { runs: Run[]; entities: Entity[]; label: string; onDismiss?: () => void }) {
  const nameOf = (id: number | null) => entities.find((e) => e.id === id)?.name ?? "Entity";
  const failed = runs.filter((r) => r.status === "failed").length;
  return (
    <section className="panel run-results" role="region" aria-label={label}>
      <div className="run-results__head">
        <h3>{label === "Run result" ? "Last run" : `Run all: ${runs.length - failed} of ${runs.length} succeeded`}</h3>
        {onDismiss && <button type="button" className="btn btn--ghost" onClick={onDismiss}>Dismiss</button>}
      </div>
      <ul className="run-results__list">
        {runs.map((r) => (
          <li key={r.id}>
            <div className="run-results__row">
              <span className="run-results__name">{nameOf(r.entity_id)}</span>
              <RunBadge status={r.status} />
              <span className="run-results__stat num">
                {r.rows_staged != null ? `${r.rows_staged.toLocaleString("en-US")} rows` : "no rows"}
              </span>
              <span className="run-results__stat num">{duration(r) ?? ""}</span>
            </div>
            {r.error_text && <pre className="run-results__error">{r.error_text}</pre>}
          </li>
        ))}
      </ul>
    </section>
  );
}

interface EditorProps {
  projectId: number;
  entity: Entity;
  entities: Entity[];
  csvFiles: CsvFileRecord[];
  destTables: SourceTable[];
  destError: string | null;
  batch: Run[] | null;
  lastRun: Run | undefined;
  onRan: (run: Run) => void;
  onDeleted: () => void;
  onDirtyChange: (dirty: boolean) => void;
}

function EntityEditor({
  projectId, entity, entities, csvFiles, destTables, destError, batch, lastRun, onRan, onDeleted, onDirtyChange,
}: EditorProps) {
  const uid = useId();
  const [draft, setDraft] = useState<Draft>(() => toDraft(entity));
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));

  const saved = toDraft(entity);
  const dirty = (Object.keys(draft) as (keyof Draft)[]).some((k) => draft[k] !== saved[k]);

  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const body = (): EntityIn => ({
    name: draft.name.trim(),
    run_order: draft.run_order,
    source_kind: draft.source_kind,
    csv_file_id: draft.source_kind === "csv" ? draft.csv_file_id : null,
    extract_sql: draft.source_kind === "sql" ? draft.extract_sql : null,
    target_table: draft.target_table,
  });

  const save = useProjectMutation<Entity, void>(projectId, {
    mutationFn: () => api<Entity>(`/api/entities/${entity.id}`, json("PUT", body())),
  });
  const remove = useProjectMutation<void, void>(projectId, {
    mutationFn: () => api<void>(`/api/entities/${entity.id}`, { method: "DELETE" }),
    onSuccess: onDeleted,
  });
  const template = useProjectMutation<SqlTemplate, void>(projectId, {
    mutationFn: () => api<SqlTemplate>(`/api/entities/${entity.id}/template?kind=extract`),
    onSuccess: (t) => set("extract_sql", t.sql),
  });
  const previewM = useProjectMutation<Preview, void>(projectId, {
    mutationFn: () =>
      draft.source_kind === "csv"
        ? api<Preview>(`/api/csv/${draft.csv_file_id}/preview`)
        : api<Preview>(`/api/projects/${projectId}/source/preview`, json("POST", { sql: draft.extract_sql })),
    onMutate: () => { setPreviewError(null); },
    onSuccess: (p) => setPreview(p),
    onError: (e) => { setPreview(null); setPreviewError(errorMessage(e)); },
  });
  // Run extract saves pending edits first so the run uses what is on screen.
  const run = useProjectMutation<Run, void>(projectId, {
    mutationFn: async () => {
      if (dirty) await api<Entity>(`/api/entities/${entity.id}`, json("PUT", body()));
      return api<Run>(`/api/entities/${entity.id}/extract`, json("POST"));
    },
    onSuccess: onRan,
  });

  const stagingQ = useQuery({
    queryKey: [...keys.project(projectId), "staging", entity.id],
    queryFn: () => api<Preview>(`/api/entities/${entity.id}/staging/preview`),
    retry: false,
  });

  // A target table the destination no longer lists (or free text from the API) stays selectable.
  const targets = destTables.map((t) => `${t.schema}.${t.name}`);
  if (draft.target_table && !targets.includes(draft.target_table)) targets.unshift(draft.target_table);

  useEffect(() => { setPreview(null); setPreviewError(null); }, [draft.source_kind]);

  const nameTaken = entities.some((e) => e.id !== entity.id && e.name.toLowerCase() === draft.name.trim().toLowerCase());
  const canPreview = draft.source_kind === "csv" ? draft.csv_file_id != null : draft.extract_sql.trim() !== "";
  const shownRuns = batch && batch.some((r) => r.entity_id === entity.id) && batch.length === 1 ? batch : lastRun ? [lastRun] : [];
  const stagingMissing = stagingQ.error instanceof ApiError && stagingQ.error.status === 404;

  return (
    <>
      <section className="panel entity-form" aria-label="Entity details">
        <div className="entity-form__grid">
          <div className="field entity-form__name">
            <label className="field__label" htmlFor={`${uid}-name`}>Name</label>
            <input id={`${uid}-name`} className="input" value={draft.name} onChange={(e) => set("name", e.target.value)} />
            {nameTaken && <span className="field__hint field__hint--warn">Another entity already uses this name.</span>}
          </div>
          <div className="field entity-form__order">
            <label className="field__label" htmlFor={`${uid}-order`}>Run order</label>
            <input
              id={`${uid}-order`} className="input num" type="number" min={0} value={draft.run_order}
              onChange={(e) => set("run_order", Number(e.target.value))}
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${uid}-kind`}>Source kind</label>
            <select id={`${uid}-kind`} className="input" value={draft.source_kind} onChange={(e) => set("source_kind", e.target.value as SourceKind)}>
              <option value="sql">SQL query</option>
              <option value="csv">CSV file</option>
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${uid}-target`}>Target table</label>
            <select id={`${uid}-target`} className="input mono" value={draft.target_table} onChange={(e) => set("target_table", e.target.value)}>
              <option value="">Select a destination table…</option>
              {targets.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            {destError && <span className="field__hint field__hint--warn">Destination tables unavailable: {destError}</span>}
          </div>
        </div>

        {draft.source_kind === "csv" ? (
          <div className="field entity-form__csv">
            <label className="field__label" htmlFor={`${uid}-csv`}>CSV file</label>
            <select
              id={`${uid}-csv`} className="input" value={draft.csv_file_id ?? ""}
              onChange={(e) => set("csv_file_id", e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">Select an uploaded file…</option>
              {csvFiles.map((f) => (
                <option key={f.id} value={f.id}>{f.original_name} ({f.row_count.toLocaleString("en-US")} rows)</option>
              ))}
            </select>
            {csvFiles.length === 0 && <span className="field__hint">No CSV files yet. Upload one on the Source step.</span>}
          </div>
        ) : (
          <div className="entity-form__sql">
            <div className="entity-form__sql-head">
              <span className="field__label">Extract SQL</span>
              <button
                type="button" className="btn btn--ghost"
                disabled={draft.extract_sql.trim() !== "" || template.isPending}
                title={draft.extract_sql.trim() !== "" ? "Clear the editor to insert the template" : undefined}
                onClick={() => template.mutate()}
              >
                Insert template
              </button>
            </div>
            <Suspense fallback={<div className="sql-editor-fallback">Loading editor…</div>}>
              <SqlEditor value={draft.extract_sql} onChange={(v) => set("extract_sql", v)} height={220} />
            </Suspense>
          </div>
        )}

        <div className="entity-form__actions">
          <button type="button" className="btn" disabled={!canPreview || previewM.isPending} onClick={() => previewM.mutate()}>
            {previewM.isPending ? "Previewing…" : "Preview"}
          </button>
          <button type="button" className="btn" disabled={!dirty || !draft.name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? "Saving…" : dirty ? "Save" : "Saved"}
          </button>
          <button type="button" className="btn btn--primary" disabled={run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? "Running…" : "Run extract"}
          </button>
          <span className="entity-form__spacer" />
          <button type="button" className="btn btn--ghost entity-form__delete" onClick={() => setConfirmDelete(true)}>Delete entity</button>
        </div>
        {save.isError && <p className="notice notice--error" role="alert">{errorMessage(save.error)}</p>}
        {run.isError && <p className="notice notice--error" role="alert">{errorMessage(run.error)}</p>}
        {template.isError && <p className="notice notice--error" role="alert">{errorMessage(template.error)}</p>}
        {remove.isError && <p className="notice notice--error" role="alert">{errorMessage(remove.error)}</p>}
      </section>

      {previewError && <p className="notice notice--error extraction__block" role="alert">{previewError}</p>}
      {preview && (
        <section className="extraction__block" aria-label="Source preview">
          <h3>Source preview <span className="subtle">first {preview.rows.length} rows</span></h3>
          <DataGrid columns={preview.columns} rows={preview.rows} maxHeight={280} />
        </section>
      )}

      {shownRuns.length > 0 && <RunResults label="Run result" runs={shownRuns} entities={entities} />}

      <section className="extraction__block" aria-label="Staging preview">
        <h3>Staging table <code>{`etl.${entity.staging_table}`}</code></h3>
        {stagingQ.data ? (
          <DataGrid columns={stagingQ.data.columns} rows={stagingQ.data.rows} maxHeight={320} />
        ) : stagingMissing ? (
          <p className="subtle">Not extracted yet. Run extract to stage this entity.</p>
        ) : stagingQ.isError ? (
          <p className="notice notice--error" role="alert">{errorMessage(stagingQ.error)}</p>
        ) : (
          <p className="subtle">Loading…</p>
        )}
      </section>

      {confirmDelete && (
        <ConfirmDialog
          title="Delete entity"
          body={<p>Deletes <strong>{entity.name}</strong> and its mappings from this project. Staged rows in the destination are left in place until cleanup.</p>}
          confirmText={entity.name}
          actionLabel="Delete entity"
          busy={remove.isPending}
          error={remove.isError ? errorMessage(remove.error) : null}
          onConfirm={() => remove.mutateAsync().then(() => setConfirmDelete(false)).catch(() => undefined)}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </>
  );
}
