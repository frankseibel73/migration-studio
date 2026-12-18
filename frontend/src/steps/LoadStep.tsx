import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, errorMessage, json } from "../api/client";
import { keys, useProjectMutation } from "../api/queries";
import type {
  ColumnMapping, ColumnMappingIn, Entity, EntityCounts, EntityIn, LookupType, Reject, Run, SqlTemplate,
} from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import EntityList from "../components/EntityList";
import Icon from "../components/Icon";
import MappingGrid from "../components/MappingGrid";
import RunBadge from "../components/RunBadge";
import { parseUtc } from "../lib/format";
import type { StepProps } from "../lib/steps";
import "./LoadStep.css";

const SqlEditor = lazy(() => import("../components/SqlEditor"));

function duration(run: Run): string | null {
  if (!run.ended_at) return null;
  const ms = parseUtc(run.ended_at).getTime() - parseUtc(run.started_at).getTime();
  if (!Number.isFinite(ms) || ms < 0) return null;
  return ms < 1000 ? `${Math.max(ms, 1)} ms` : `${(ms / 1000).toFixed(1)} s`;
}

const n = (v: number | null | undefined) => (v == null ? "—" : v.toLocaleString("en-US"));

interface RunVars { entityId: number | null; allowUnmapped: boolean }
interface Banner { count: number; unrefreshed: string[]; entityId: number | null }

export default function LoadStep({ project }: StepProps) {
  const pid = project.id;
  const entitiesQ = useQuery({ queryKey: [...keys.project(pid), "entities"], queryFn: () => api<Entity[]>(`/api/projects/${pid}/entities`) });
  const lookupsQ = useQuery({ queryKey: [...keys.project(pid), "lookups"], queryFn: () => api<LookupType[]>(`/api/projects/${pid}/lookups`) });
  const runsQ = useQuery({ queryKey: [...keys.project(pid), "runs"], queryFn: () => api<Run[]>(`/api/projects/${pid}/runs`) });
  const validationQ = useQuery({
    queryKey: [...keys.project(pid), "validation"],
    queryFn: () => api<EntityCounts[]>(`/api/projects/${pid}/validation`),
  });
  const entities = useMemo(() => [...(entitiesQ.data ?? [])].sort((a, b) => a.run_order - b.run_order || a.id - b.id), [entitiesQ.data]);
  const lookups = useMemo(() => lookupsQ.data ?? [], [lookupsQ.data]);

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selected = entities.find((e) => e.id === selectedId) ?? null;
  useEffect(() => {
    if (selectedId === null && entities.length > 0) setSelectedId(entities[0].id);
  }, [entities, selectedId]);

  const [dirty, setDirty] = useState(false);
  const [pendingNav, setPendingNav] = useState<(() => void) | null>(null);
  const guard = (go: () => void) => (dirty ? setPendingNav(() => go) : go());

  const [results, setResults] = useState<Run[] | null>(null);
  const [banner, setBanner] = useState<Banner | null>(null);
  const [rejectsFor, setRejectsFor] = useState<number | null>(null);

  const lastRuns = useMemo(() => {
    const m: Record<number, Run> = {};
    for (const r of runsQ.data ?? []) if (r.phase === "load" && r.entity_id != null && !(r.entity_id in m)) m[r.entity_id] = r;
    return m;
  }, [runsQ.data]);

  const run = useProjectMutation<Run[], RunVars>(pid, {
    mutationFn: async ({ entityId, allowUnmapped }) => {
      const base = entityId == null ? `/api/projects/${pid}/load` : `/api/entities/${entityId}/load`;
      try {
        const res = await api<Run | Run[]>(allowUnmapped ? `${base}?allow_unmapped=true` : base, json("POST"));
        return Array.isArray(res) ? res : [res];
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          const body = err.body as { unmapped_count?: number; unrefreshed_types?: string[] } | undefined;
          const count = body?.unmapped_count;
          const unrefreshed = Array.isArray(body?.unrefreshed_types) ? body.unrefreshed_types : [];
          if (typeof count === "number") throw Object.assign(err, { unmapped: { count, unrefreshed, entityId } });
        }
        throw err;
      }
    },
    onMutate: () => setBanner(null),
    onSuccess: (runs) => setResults(runs),
    onError: (err) => {
      const u = (err as Error & { unmapped?: Banner }).unmapped;
      if (u) setBanner(u);
    },
  });
  const conflict = run.isError && (run.error as Error & { unmapped?: Banner }).unmapped;
  const runBusy = run.isPending;
  const nameOf = (id: number | null) => entities.find((e) => e.id === id)?.name ?? "Entity";

  return (
    <div className="load">
      <div className="page__head load__head">
        <div>
          <h1>Load</h1>
          <p className="page__lede">
            Map staged columns to the destination table, review the load script, then run it. Each script runs in one
            transaction; rows that cannot load are written to the rejects table.
          </p>
        </div>
        <button
          type="button" className="btn btn--primary" disabled={entities.length === 0 || runBusy || dirty}
          title={dirty ? "Save or discard your open edits first" : undefined}
          onClick={() => run.mutate({ entityId: null, allowUnmapped: false })}
        >
          {runBusy && run.variables?.entityId == null ? "Running…" : "Run all"}
        </button>
      </div>

      {banner && (
        <div className="notice notice--warn load__banner" role="alert">
          <span className="load__banner-text">
            <Icon name="ring" size={14} />
            {banner.unrefreshed.length > 0
              ? `Lookup values haven't been collected for: ${banner.unrefreshed.join(", ")} — refresh them on the Lookups step`
              : `${banner.count} lookup values are unmapped — those rows will be rejected`}
          </span>
          <span className="load__banner-actions">
            <Link className="btn btn--ghost" to={`/projects/${pid}/lookups`}>Go to Lookups</Link>
            {banner.unrefreshed.length === 0 && (
              <button
                type="button" className="btn" disabled={runBusy}
                onClick={() => run.mutate({ entityId: banner.entityId, allowUnmapped: true })}
              >
                Load anyway
              </button>
            )}
          </span>
        </div>
      )}
      {run.isError && !conflict && <p className="notice notice--error" role="alert">{errorMessage(run.error)}</p>}

      {results && (
        <section className="panel run-results" role="region" aria-label="Load results">
          <div className="run-results__head">
            <h3>
              {results.length > 1
                ? `Run all: ${results.filter((r) => r.status === "succeeded").length} of ${results.length} succeeded`
                : "Last run"}
            </h3>
            <button type="button" className="btn btn--ghost" onClick={() => setResults(null)}>Dismiss</button>
          </div>
          <ul className="run-results__list">
            {results.map((r) => (
              <li key={r.id}>
                <div className="run-results__row">
                  <span className="run-results__name">{nameOf(r.entity_id)}</span>
                  <RunBadge status={r.status} />
                  <span className="run-results__stat num">{n(r.rows_staged)} staged</span>
                  <span className="run-results__stat num">{n(r.rows_loaded)} loaded</span>
                  <span className="run-results__stat num">{n(r.rows_rejected)} rejected</span>
                  <span className="run-results__stat num">{duration(r) ?? ""}</span>
                </div>
                {r.error_text && <pre className="run-results__error">{r.error_text}</pre>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="load__cols">
        <EntityList
          entities={entities}
          selectedId={selectedId}
          onSelect={(id) => id !== selectedId && guard(() => setSelectedId(id))}
          onAdd={() => undefined}
          lastRuns={lastRuns}
          hideAdd
        />
        <div className="load__detail">
          {entitiesQ.isError && <p className="notice notice--error" role="alert">{errorMessage(entitiesQ.error)}</p>}
          {selected ? (
            <EntityLoadEditor
              key={selected.id}
              projectId={pid}
              entity={selected}
              lookups={lookups}
              runBusy={runBusy}
              dirtyBlocksRun={dirty}
              onRun={() => run.mutate({ entityId: selected.id, allowUnmapped: false })}
              onDirtyChange={setDirty}
            />
          ) : (
            <div className="panel load__empty">
              {entities.length === 0 && !entitiesQ.isLoading
                ? "No entities yet. Add them on the Extraction step."
                : "Select an entity to map its columns."}
            </div>
          )}
        </div>
      </div>

      <section className="load__validation" aria-label="Validation">
        <h2>Validation</h2>
        {validationQ.isError && <p className="notice notice--error" role="alert">{errorMessage(validationQ.error)}</p>}
        <div className="load__table-wrap">
          <table className="load__table">
            <thead>
              <tr>
                <th>Entity</th><th className="num">Source</th><th className="num">Staged</th>
                <th className="num">Loaded</th><th className="num">Rejected</th><th>Balanced</th><th />
              </tr>
            </thead>
            <tbody>
              {(validationQ.data ?? []).map((v) => (
                <tr key={v.entity_id}>
                  <td className="load__entity">{v.entity}</td>
                  <td className="num">{n(v.source_rows)}</td>
                  <td className="num">{n(v.staged)}</td>
                  <td className="num">{n(v.loaded)}</td>
                  <td className="num">{n(v.rejected)}</td>
                  <td>
                    <span className={`chip chip--${v.balanced ? "accepted" : "rejected"}`}>
                      {v.balanced ? "✓ Balanced" : "✗ Unbalanced"}
                    </span>
                  </td>
                  <td className="load__act">
                    {v.rejected > 0 && (
                      <button type="button" className="btn btn--ghost" aria-label={`View rejects for ${v.entity}`} onClick={() => setRejectsFor(v.entity_id)}>
                        View rejects
                      </button>
                    )}
                  </td>
                </tr>
              ))}
              {(validationQ.data ?? []).length === 0 && (
                <tr><td colSpan={7} className="subtle load__none">Nothing to reconcile yet. Extract and load an entity first.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        {rejectsFor != null && (
          <RejectsPanel
            projectId={pid}
            entityId={rejectsFor}
            name={nameOf(rejectsFor)}
            onClose={() => setRejectsFor(null)}
          />
        )}
      </section>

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

const REJECT_LIMIT = 1000;

function RejectsPanel({ projectId, entityId, name, onClose }: { projectId: number; entityId: number; name: string; onClose: () => void }) {
  const q = useQuery({
    queryKey: [...keys.project(projectId), "rejects", entityId],
    queryFn: () => api<Reject[]>(`/api/entities/${entityId}/rejects?limit=${REJECT_LIMIT}`),
  });
  const rows = q.data ?? [];
  const summary = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of rows) m.set(r.reason, (m.get(r.reason) ?? 0) + 1);
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [rows]);
  return (
    <aside className="panel rejects" aria-label={`Rejects for ${name}`}>
      <div className="run-results__head">
        <h3>Rejects <span className="subtle">{name}</span></h3>
        <button type="button" className="btn btn--ghost" onClick={onClose}>Close</button>
      </div>
      {q.isError && <p className="notice notice--error" role="alert">{errorMessage(q.error)}</p>}
      {q.isLoading && <p className="subtle">Loading…</p>}
      {q.data && rows.length === 0 && <p className="subtle">No rejected rows.</p>}
      {rows.length > 0 && (
        <div className="rejects__cols">
          <div>
            <h4>By reason</h4>
            <ul className="rejects__reasons">
              {summary.map(([reason, count]) => (
                <li key={reason}><span className="num rejects__count">{count.toLocaleString("en-US")}</span> {reason}</li>
              ))}
            </ul>
            {rows.length >= REJECT_LIMIT && <p className="field__hint">Counts cover the first {REJECT_LIMIT.toLocaleString("en-US")} rejects.</p>}
          </div>
          <div>
            <h4>Sample rows</h4>
            <div className="load__table-wrap rejects__samples">
              <table className="load__table">
                <thead><tr><th>Staging key</th><th>Reason</th></tr></thead>
                <tbody>
                  {rows.slice(0, 25).map((r) => (
                    <tr key={r.id}><td className="mono">{r.staging_key ?? "—"}</td><td>{r.reason}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}

type Tab = "mapping" | "script";

interface EditorProps {
  projectId: number;
  entity: Entity;
  lookups: LookupType[];
  runBusy: boolean;
  dirtyBlocksRun: boolean;
  onRun: () => void;
  onDirtyChange: (d: boolean) => void;
}

function EntityLoadEditor({ projectId, entity, lookups, runBusy, dirtyBlocksRun, onRun, onDirtyChange }: EditorProps) {
  const [tab, setTab] = useState<Tab>("mapping");
  const [mapDirty, setMapDirty] = useState(false);
  const [scriptDirty, setScriptDirty] = useState(false);
  const [resets, setResets] = useState({ mapping: 0, script: 0 });
  const [pendingTab, setPendingTab] = useState<Tab | null>(null);

  const dirty = mapDirty || scriptDirty;
  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const switchTab = (t: Tab) => {
    if (t === tab) return;
    const current = tab === "mapping" ? mapDirty : scriptDirty;
    if (current) setPendingTab(t);
    else setTab(t);
  };
  const discardAndSwitch = () => {
    if (!pendingTab) return;
    setResets((r) => ({ ...r, [tab]: r[tab] + 1 }));
    if (tab === "mapping") setMapDirty(false); else setScriptDirty(false);
    setTab(pendingTab);
    setPendingTab(null);
  };

  return (
    <>
      <section className="panel load-editor" aria-label="Load editor">
        <div className="load-editor__head">
          <div className="load-editor__title">
            <h3>{entity.name}</h3>
            <span className="mono subtle">etl.{entity.staging_table} → {entity.target_table || "no target table"}</span>
          </div>
          <button
            type="button" className="btn btn--primary" disabled={runBusy || dirtyBlocksRun}
            title={dirtyBlocksRun ? "Save or discard your open edits first" : undefined} onClick={onRun}
          >
            {runBusy ? "Running…" : "Run load"}
          </button>
        </div>
        <div className="tabs" role="tablist" aria-label="Load sections">
          {([["mapping", "Column mapping"], ["script", "Load script"]] as const).map(([k, label]) => (
            <button
              key={k} type="button" role="tab" id={`tab-${k}`} aria-selected={tab === k} aria-controls={`panel-${k}`}
              className={`tabs__tab${tab === k ? " is-active" : ""}`} onClick={() => switchTab(k)}
            >
              {label}{(k === "mapping" ? mapDirty : scriptDirty) && <span className="tabs__dot" aria-label="unsaved changes" title="Unsaved changes" />}
            </button>
          ))}
        </div>
        <div role="tabpanel" id="panel-mapping" aria-labelledby="tab-mapping" hidden={tab !== "mapping"} className="load-editor__panel">
          <MappingPanel
            key={`m${resets.mapping}`} projectId={projectId} entity={entity} lookups={lookups} onDirtyChange={setMapDirty}
          />
        </div>
        <div role="tabpanel" id="panel-script" aria-labelledby="tab-script" hidden={tab !== "script"} className="load-editor__panel">
          <ScriptPanel key={`s${resets.script}`} projectId={projectId} entity={entity} onDirtyChange={setScriptDirty} />
        </div>
      </section>
      {pendingTab && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          body={<p>This tab has edits that have not been saved. Switching tabs discards them.</p>}
          confirmText="discard"
          actionLabel="Discard changes"
          tone="primary"
          onConfirm={discardAndSwitch}
          onCancel={() => setPendingTab(null)}
        />
      )}
    </>
  );
}

const strip = (r: ColumnMappingIn): ColumnMappingIn => ({
  target_table: r.target_table,
  target_column: r.target_column,
  kind: r.kind,
  source_expression: r.source_expression ?? null,
  lookup_type_id: r.lookup_type_id ?? null,
  status: r.status,
  origin: r.origin,
  confidence: r.confidence ?? null,
  rationale: r.rationale ?? null,
});

function MappingPanel({
  projectId, entity, lookups, onDirtyChange,
}: { projectId: number; entity: Entity; lookups: LookupType[]; onDirtyChange: (d: boolean) => void }) {
  const q = useQuery({
    queryKey: [...keys.project(projectId), "mappings", entity.id],
    queryFn: () => api<ColumnMapping[]>(`/api/entities/${entity.id}/mappings`),
    staleTime: Infinity,
  });
  if (q.isError) return <p className="notice notice--error" role="alert">{errorMessage(q.error)}</p>;
  if (!q.data) return <p className="subtle load-editor__loading">Loading mappings…</p>;
  return <MappingBody projectId={projectId} entity={entity} lookups={lookups} initial={q.data} onDirtyChange={onDirtyChange} />;
}

function MappingBody({
  projectId, entity, lookups, initial, onDirtyChange,
}: { projectId: number; entity: Entity; lookups: LookupType[]; initial: ColumnMappingIn[]; onDirtyChange: (d: boolean) => void }) {
  const [rows, setRows] = useState<ColumnMappingIn[]>(initial);
  const [base, setBase] = useState(() => JSON.stringify(initial.map(strip)));
  const [error, setError] = useState<{ index: number; message: string } | null>(null);
  const [confirmReplace, setConfirmReplace] = useState<ColumnMappingIn[] | null>(null);
  const dirty = JSON.stringify(rows.map(strip)) !== base;
  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const edit = (next: ColumnMappingIn[]) => { setError(null); setRows(next); };

  const scaffold = useProjectMutation<ColumnMappingIn[], void>(projectId, {
    mutationFn: () => api<ColumnMappingIn[]>(`/api/entities/${entity.id}/mappings/scaffold`),
    onSuccess: (s) => (rows.length === 0 ? edit(s) : setConfirmReplace(s)),
  });
  const save = useProjectMutation<ColumnMapping[], void>(projectId, {
    mutationFn: () => api<ColumnMapping[]>(`/api/entities/${entity.id}/mappings`, json("PUT", rows.map(strip))),
    onMutate: () => setError(null),
    onSuccess: (saved) => { setRows(saved); setBase(JSON.stringify(saved.map(strip))); },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 422) {
        const index = (err.body as { index?: unknown } | undefined)?.index;
        if (typeof index === "number") setError({ index, message: err.detail });
      }
    },
  });
  const rowError = save.isError && !error ? errorMessage(save.error) : null;

  return (
    <div className="mapping-panel">
      <div className="mapping-panel__bar">
        <button type="button" className="btn" disabled={scaffold.isPending || !entity.target_table} onClick={() => scaffold.mutate()}>
          {scaffold.isPending ? "Loading…" : "Scaffold from target"}
        </button>
        <button type="button" className="btn" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : dirty ? "Save mapping" : "Saved"}
        </button>
        {!entity.target_table && <span className="field__hint field__hint--warn">Set a target table on the Extraction step first.</span>}
      </div>
      {scaffold.isError && <p className="notice notice--error" role="alert">{errorMessage(scaffold.error)}</p>}
      {rowError && <p className="notice notice--error" role="alert">{rowError}</p>}
      <MappingGrid rows={rows} lookupTypes={lookups} onChange={edit} error={error} />
      {confirmReplace && (
        <ConfirmDialog
          title="Replace the current mapping?"
          body={<p>Scaffolding from the target table replaces the {rows.length} rows in the grid. Nothing is saved until you press Save mapping.</p>}
          confirmText="replace"
          actionLabel="Replace mapping"
          tone="primary"
          onConfirm={() => { edit(confirmReplace); setConfirmReplace(null); }}
          onCancel={() => setConfirmReplace(null)}
        />
      )}
    </div>
  );
}

function ScriptPanel({ projectId, entity, onDirtyChange }: { projectId: number; entity: Entity; onDirtyChange: (d: boolean) => void }) {
  const uid = useId();
  const saved = entity.load_sql ?? "";
  const [sql, setSql] = useState(saved);
  const dirty = sql !== saved;
  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = useProjectMutation<Entity, void>(projectId, {
    mutationFn: () => {
      const body: EntityIn = {
        name: entity.name, run_order: entity.run_order, source_kind: entity.source_kind, csv_file_id: entity.csv_file_id,
        extract_sql: entity.extract_sql, load_sql: sql, target_table: entity.target_table,
      };
      return api<Entity>(`/api/entities/${entity.id}`, json("PUT", body));
    },
  });
  const template = useProjectMutation<SqlTemplate, void>(projectId, {
    mutationFn: () => api<SqlTemplate>(`/api/entities/${entity.id}/template?kind=load`),
    onSuccess: (t) => setSql(t.sql),
  });
  return (
    <div className="script-panel">
      <div className="mapping-panel__bar">
        <span className="field__label" id={uid}>Load script <span className="subtle">T-SQL, runs in one transaction</span></span>
        <span className="entity-form__spacer" />
        <button
          type="button" className="btn btn--ghost" disabled={sql.trim() !== "" || template.isPending}
          title={sql.trim() !== "" ? "Clear the editor to insert the template" : undefined} onClick={() => template.mutate()}
        >
          Insert template
        </button>
        <button type="button" className="btn" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
          {save.isPending ? "Saving…" : dirty ? "Save script" : "Saved"}
        </button>
      </div>
      <Suspense fallback={<div className="sql-editor-fallback">Loading editor…</div>}>
        <SqlEditor value={sql} onChange={setSql} height={360} />
      </Suspense>
      {save.isError && <p className="notice notice--error" role="alert">{errorMessage(save.error)}</p>}
      {template.isError && <p className="notice notice--error" role="alert">{errorMessage(template.error)}</p>}
    </div>
  );
}
