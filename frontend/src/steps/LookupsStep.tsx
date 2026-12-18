import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useId, useMemo, useState } from "react";
import { api, errorMessage, json } from "../api/client";
import { keys, useProjectMutation } from "../api/queries";
import type {
  LookupType, LookupTypeIn, LookupValue, LookupValueIn, RefreshResult, SourceTable, TargetOption, TypeRefreshResult,
} from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import Icon from "../components/Icon";
import type { StepProps } from "../lib/steps";
import "./LookupsStep.css";

const SqlEditor = lazy(() => import("../components/SqlEditor"));

type Draft = LookupTypeIn;
const toDraft = (l: LookupType): Draft => ({
  name: l.name,
  source_query: l.source_query,
  target_table: l.target_table,
  target_key_column: l.target_key_column,
  target_display_column: l.target_display_column,
});

type Filter = "all" | "unmapped" | "mapped";

export default function LookupsStep({ project }: StepProps) {
  const pid = project.id;
  const lookupsQ = useQuery({ queryKey: [...keys.project(pid), "lookups"], queryFn: () => api<LookupType[]>(`/api/projects/${pid}/lookups`) });
  const destQ = useQuery({
    queryKey: [...keys.project(pid), "dest-tables"],
    queryFn: () => api<SourceTable[]>(`/api/projects/${pid}/destination/tables`),
    retry: false,
  });
  const lookups = useMemo(() => lookupsQ.data ?? [], [lookupsQ.data]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const selected = lookups.find((l) => l.id === selectedId) ?? null;
  useEffect(() => {
    if (selectedId === null && lookups.length > 0) setSelectedId(lookups[0].id);
  }, [lookups, selectedId]);

  const [dirty, setDirty] = useState(false);
  const [pendingNav, setPendingNav] = useState<(() => void) | null>(null);
  const guard = (go: () => void) => (dirty ? setPendingNav(() => go) : go());

  const add = useProjectMutation<LookupType, void>(pid, {
    mutationFn: () => {
      const body: LookupTypeIn = {
        name: `Lookup ${lookups.length + 1}`, source_query: "", target_table: "", target_key_column: "", target_display_column: "",
      };
      return api<LookupType>(`/api/projects/${pid}/lookups`, json("POST", body));
    },
    onSuccess: (l) => setSelectedId(l.id),
  });

  const [refreshedAll, setRefreshedAll] = useState<TypeRefreshResult[] | null>(null);
  const refreshAll = useProjectMutation<TypeRefreshResult[], void>(pid, {
    mutationFn: () => api<TypeRefreshResult[]>(`/api/projects/${pid}/lookups/refresh`, json("POST")),
    onMutate: () => setRefreshedAll(null),
    onSuccess: setRefreshedAll,
  });
  const failedAll = (refreshedAll ?? []).filter((r) => !r.ok);

  const totalUnmapped = lookups.reduce((n, l) => n + l.unmapped_count, 0);
  const unrefreshed = lookups.filter((l) => l.value_count === 0).length;

  return (
    <div className="lookups">
      <div className="page__head lookups__head">
        <div>
          <h1>Lookups</h1>
          <p className="page__lede">
            Translate source codes into destination keys. Every value must be mapped (or ignored) before a clean load.
          </p>
        </div>
        {lookups.length > 0 && (
          <div className="lookups__head-actions">
            <span className={`lookups__total${totalUnmapped > 0 || unrefreshed > 0 ? " is-warn" : ""}`}>
              <Icon name={totalUnmapped > 0 || unrefreshed > 0 ? "ring" : "check"} size={14} />
              {unrefreshed > 0
                ? `${unrefreshed} not refreshed${totalUnmapped > 0 ? `, ${totalUnmapped} unmapped` : ""}`
                : totalUnmapped > 0 ? `${totalUnmapped} unmapped in total` : "All values mapped"}
            </span>
            <button
              type="button" className="btn btn--primary" disabled={refreshAll.isPending || dirty}
              title={dirty ? "Save or discard your open edits first" : "Collect the source values of every lookup type"}
              onClick={() => refreshAll.mutate()}
            >
              {refreshAll.isPending ? "Refreshing…" : "Refresh all"}
            </button>
          </div>
        )}
      </div>
      {refreshedAll && !refreshAll.isPending && (
        <p className={`notice ${failedAll.length > 0 ? "notice--error" : "notice--success"}`} role="status">
          Refreshed {refreshedAll.length - failedAll.length} of {refreshedAll.length} lookup types,{" "}
          {refreshedAll.reduce((n, r) => n + r.added, 0)} new values.
          {failedAll.map((r) => <span key={r.lookup_type_id} className="lookups__refresh-error"> {r.name}: {r.error}</span>)}
        </p>
      )}
      {refreshAll.isError && <p className="notice notice--error" role="alert">{errorMessage(refreshAll.error)}</p>}
      {add.isError && <p className="notice notice--error" role="alert">{errorMessage(add.error)}</p>}
      {lookupsQ.isError && <p className="notice notice--error" role="alert">{errorMessage(lookupsQ.error)}</p>}

      <div className="lookups__cols">
        <nav className="entity-list lookups__list" aria-label="Lookup types">
          <div className="entity-list__head">
            <h2>Lookup types</h2>
            <button type="button" className="btn" disabled={add.isPending} onClick={() => guard(() => add.mutate())}>Add lookup</button>
          </div>
          {lookups.length === 0 ? (
            <p className="entity-list__empty">No lookup types yet. Add one per code table you need to translate.</p>
          ) : (
            <ul>
              {lookups.map((l) => (
                <li key={l.id}>
                  <button
                    type="button"
                    className={`entity-list__item${l.id === selectedId ? " is-selected" : ""}`}
                    aria-current={l.id === selectedId ? "true" : undefined}
                    onClick={() => l.id !== selectedId && guard(() => setSelectedId(l.id))}
                  >
                    <span className="entity-list__main">
                      <span className="entity-list__name">{l.name}</span>
                      <span className="entity-list__meta mono">{l.target_table || "no target table"}</span>
                    </span>
                    {l.value_count === 0 ? (
                      <span className="count-badge count-badge--warn">
                        <Icon name="ring" size={12} />
                        not refreshed
                      </span>
                    ) : (
                      <span className={`count-badge${l.unmapped_count > 0 ? " count-badge--warn" : " count-badge--ok"}`}>
                        <Icon name={l.unmapped_count > 0 ? "ring" : "check"} size={12} />
                        {l.unmapped_count > 0 ? `${l.unmapped_count} unmapped` : "complete"}
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>

        <div className="lookups__detail">
          {selected ? (
            <LookupEditor
              key={selected.id}
              projectId={pid}
              lookup={selected}
              destTables={destQ.data ?? []}
              destError={destQ.isError ? errorMessage(destQ.error) : null}
              onDirtyChange={setDirty}
              onDeleted={() => setSelectedId(null)}
            />
          ) : (
            <div className="panel lookups__empty">
              {lookups.length === 0 && !lookupsQ.isLoading ? "Add a lookup type to start mapping codes." : "Select a lookup type."}
            </div>
          )}
        </div>
      </div>
      {pendingNav && (
        <ConfirmDialog
          title="Discard unsaved changes?"
          body={<p>The open lookup type has edits that have not been saved. Switching away discards them.</p>}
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

interface EditorProps {
  projectId: number;
  lookup: LookupType;
  destTables: SourceTable[];
  destError: string | null;
  onDirtyChange: (d: boolean) => void;
  onDeleted: () => void;
}

function LookupEditor({ projectId, lookup, destTables, destError, onDirtyChange, onDeleted }: EditorProps) {
  const uid = useId();
  const [draft, setDraft] = useState<Draft>(() => toDraft(lookup));
  const [filter, setFilter] = useState<Filter>("all");
  const [refreshed, setRefreshed] = useState<RefreshResult | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => ({ ...d, [k]: v }));

  const saved = toDraft(lookup);
  const dirty = (Object.keys(draft) as (keyof Draft)[]).some((k) => draft[k] !== saved[k]);
  useEffect(() => {
    onDirtyChange(dirty);
    return () => onDirtyChange(false);
  }, [dirty]); // eslint-disable-line react-hooks/exhaustive-deps

  const valuesKey = [...keys.project(projectId), "lookup-values", lookup.id];
  const valuesQ = useQuery({ queryKey: valuesKey, queryFn: () => api<LookupValue[]>(`/api/lookups/${lookup.id}/values`) });
  const targetsQ = useQuery({
    queryKey: [...keys.project(projectId), "lookup-targets", lookup.id, lookup.target_table, lookup.target_key_column, lookup.target_display_column],
    queryFn: () => api<TargetOption[]>(`/api/lookups/${lookup.id}/targets`),
    retry: false,
  });

  const save = useProjectMutation<LookupType, void>(projectId, {
    mutationFn: () => api<LookupType>(`/api/lookups/${lookup.id}`, json("PUT", { ...draft, name: draft.name.trim() })),
  });
  // Refresh reads the stored query, so pending edits are saved first.
  const refresh = useProjectMutation<RefreshResult, void>(projectId, {
    mutationFn: async () => {
      if (dirty) await api<LookupType>(`/api/lookups/${lookup.id}`, json("PUT", { ...draft, name: draft.name.trim() }));
      return api<RefreshResult>(`/api/lookups/${lookup.id}/refresh`, json("POST"));
    },
    onSuccess: setRefreshed,
  });
  const remove = useProjectMutation<void, void>(projectId, {
    mutationFn: () => api<void>(`/api/lookups/${lookup.id}`, { method: "DELETE" }),
    onSuccess: onDeleted,
  });
  const setValue = useProjectMutation<LookupValue, { id: number; body: LookupValueIn }>(projectId, {
    mutationFn: ({ id, body }) => api<LookupValue>(`/api/lookup-values/${id}`, json("PUT", body)),
  });

  const tableNames = destTables.map((t) => `${t.schema}.${t.name}`);
  if (draft.target_table && !tableNames.includes(draft.target_table)) tableNames.unshift(draft.target_table);
  const columns = destTables.find((t) => `${t.schema}.${t.name}` === draft.target_table)?.columns.map((c) => c.name) ?? [];
  for (const c of [draft.target_key_column, draft.target_display_column]) if (c && !columns.includes(c)) columns.push(c);

  const values = valuesQ.data ?? [];
  const shown = values.filter((v) => (filter === "all" ? true : filter === "mapped" ? v.status === "mapped" : v.status === "unmapped"));
  const targets = targetsQ.data ?? [];

  return (
    <>
      <section className="panel lookup-form" aria-label="Lookup definition">
        <div className="lookup-form__grid">
          <div className="field">
            <label className="field__label" htmlFor={`${uid}-name`}>Name</label>
            <input id={`${uid}-name`} className="input" value={draft.name} onChange={(e) => set("name", e.target.value)} />
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${uid}-table`}>Target table</label>
            <select
              id={`${uid}-table`} className="input mono" value={draft.target_table}
              onChange={(e) => setDraft((d) => ({ ...d, target_table: e.target.value, target_key_column: "", target_display_column: "" }))}
            >
              <option value="">Select a destination table…</option>
              {tableNames.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            {destError && <span className="field__hint field__hint--warn">Destination tables unavailable: {destError}</span>}
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${uid}-key`}>Key column</label>
            <select id={`${uid}-key`} className="input mono" value={draft.target_key_column} onChange={(e) => set("target_key_column", e.target.value)}>
              <option value="">Select…</option>
              {columns.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${uid}-display`}>Display column</label>
            <select id={`${uid}-display`} className="input mono" value={draft.target_display_column} onChange={(e) => set("target_display_column", e.target.value)}>
              <option value="">Select…</option>
              {columns.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
        </div>
        <div className="lookup-form__sql">
          <span className="field__label">Source query <span className="subtle">distinct codes, one column</span></span>
          <Suspense fallback={<div className="sql-editor-fallback">Loading editor…</div>}>
            <SqlEditor value={draft.source_query} onChange={(v) => set("source_query", v)} height={130} />
          </Suspense>
        </div>
        <div className="entity-form__actions">
          <button type="button" className="btn" disabled={!dirty || !draft.name.trim() || save.isPending} onClick={() => save.mutate()}>
            {save.isPending ? "Saving…" : dirty ? "Save" : "Saved"}
          </button>
          <button
            type="button" className="btn btn--primary" disabled={!draft.source_query.trim() || refresh.isPending}
            onClick={() => refresh.mutate()}
          >
            {refresh.isPending ? "Refreshing…" : "Refresh values"}
          </button>
          {refreshed && !refresh.isPending && (
            <span className="subtle" role="status">{refreshed.added} new, {refreshed.total} values in total</span>
          )}
          <span className="entity-form__spacer" />
          <button type="button" className="btn btn--ghost entity-form__delete" onClick={() => setConfirmDelete(true)}>Delete lookup</button>
        </div>
        {save.isError && <p className="notice notice--error" role="alert">{errorMessage(save.error)}</p>}
        {refresh.isError && <p className="notice notice--error" role="alert">{errorMessage(refresh.error)}</p>}
      </section>

      <section className="lookup-values" aria-label="Lookup values">
        <div className="lookup-values__head">
          <h3>Values <span className="subtle num">{values.length}</span></h3>
          <label className="lookup-values__filter">
            <span className="field__label">Show</span>
            <select className="input" aria-label="Filter values" value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
              <option value="all">All</option>
              <option value="unmapped">Unmapped</option>
              <option value="mapped">Mapped</option>
            </select>
          </label>
        </div>
        {targetsQ.isError && <p className="notice notice--error" role="alert">Targets unavailable: {errorMessage(targetsQ.error)}</p>}
        {setValue.isError && <p className="notice notice--error" role="alert">{errorMessage(setValue.error)}</p>}
        {valuesQ.isError && <p className="notice notice--error" role="alert">{errorMessage(valuesQ.error)}</p>}
        {values.length === 0 && !valuesQ.isLoading ? (
          <p className="panel lookups__empty">No values yet. Save the definition, then Refresh values.</p>
        ) : (
          <div className="lookup-values__scroll">
            <table className="lookup-values__table">
              <thead>
                <tr><th>Source value</th><th>Target</th><th>Status</th><th>Origin</th><th /></tr>
              </thead>
              <tbody>
                {shown.map((v) => {
                  const opts = v.target_key && !targets.some((t) => t.key === v.target_key)
                    ? [{ key: v.target_key, display: v.target_display ?? v.target_key }, ...targets]
                    : targets;
                  return (
                    <tr key={v.id}>
                      <td className="mono lookup-values__src">{v.source_value}</td>
                      <td>
                        <select
                          className="input" aria-label={`Target for ${v.source_value}`}
                          value={v.status === "mapped" ? v.target_key ?? "" : ""}
                          onChange={(e) =>
                            setValue.mutate({
                              id: v.id,
                              body: e.target.value
                                ? { target_key: e.target.value, status: "mapped" }
                                : { target_key: null, status: "unmapped" },
                            })
                          }
                        >
                          <option value="">— unmapped —</option>
                          {opts.map((t) => <option key={t.key} value={t.key}>{t.display} ({t.key})</option>)}
                        </select>
                      </td>
                      <td>
                        <span className={`chip chip--${v.status === "mapped" ? "accepted" : v.status === "ignored" ? "origin" : "suggested"}`}>
                          <Icon name={v.status === "mapped" ? "check" : v.status === "ignored" ? "x" : "ring"} size={12} />
                          {v.status === "mapped" ? "Mapped" : v.status === "ignored" ? "Ignored" : "Unmapped"}
                        </span>
                      </td>
                      <td>
                        <span className={`chip chip--${v.origin === "ai" ? "ai" : "origin"}`}>{v.origin}</span>
                        {v.confidence != null && (
                          <span className="lookup-values__conf num" title={v.rationale ?? undefined}> {Math.round(v.confidence * 100)}%</span>
                        )}
                        {v.rationale && v.confidence == null && <span className="lookup-values__conf" title={v.rationale}> why</span>}
                      </td>
                      <td className="lookup-values__act">
                        <button
                          type="button" className="btn btn--ghost" aria-label={`Ignore ${v.source_value}`}
                          disabled={v.status === "ignored"}
                          onClick={() => setValue.mutate({ id: v.id, body: { target_key: null, status: "ignored" } })}
                        >Ignore</button>
                      </td>
                    </tr>
                  );
                })}
                {shown.length === 0 && values.length > 0 && (
                  <tr><td colSpan={5} className="subtle lookup-values__none">No {filter} values.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {confirmDelete && (
        <ConfirmDialog
          title="Delete lookup type"
          body={<p>Deletes <strong>{lookup.name}</strong> and its value mappings. Column mappings that use it will need a new lookup type.</p>}
          confirmText={lookup.name}
          actionLabel="Delete lookup"
          busy={remove.isPending}
          error={remove.isError ? errorMessage(remove.error) : null}
          onConfirm={() => remove.mutateAsync().then(() => setConfirmDelete(false)).catch(() => undefined)}
          onCancel={() => setConfirmDelete(false)}
        />
      )}
    </>
  );
}
