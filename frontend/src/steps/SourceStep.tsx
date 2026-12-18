import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { api, errorMessage, json } from "../api/client";
import { keys, useProjectMutation } from "../api/queries";
import type {
  ConnectionIn, ConnectionOut, ConnectionRole, CsvFileRecord, Preview, SourceTable, TestResult,
} from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import DataGrid from "../components/DataGrid";
import Icon from "../components/Icon";
import type { StepProps } from "../lib/steps";
import "./SourceStep.css";

const DELIMITER_NAME: Record<string, string> = { ",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe" };

export default function SourceStep({ project }: StepProps) {
  return (
    <div className="source">
      <div className="page__head">
        <div>
          <h1>Source</h1>
          <p className="page__lede">
            Point the studio at the system you are migrating from and the database you are migrating into, then
            browse what the source holds.
          </p>
        </div>
      </div>
      <div className="source__connections">
        <ConnectionForm projectId={project.id} role="source" conn={project.source} />
        <ConnectionForm projectId={project.id} role="destination" conn={project.destination} />
      </div>
      <TableBrowser projectId={project.id} enabled={project.source !== null} />
      <CsvPanel projectId={project.id} />
    </div>
  );
}

// --- connection form ---------------------------------------------------------

interface ConnDraft {
  server: string;
  port: string;
  database_name: string;
  username: string;
  password: string;
  trust_cert: boolean;
}

const fromConn = (c: ConnectionOut | null): ConnDraft => ({
  server: c?.server ?? "",
  port: String(c?.port ?? 1433),
  database_name: c?.database_name ?? "",
  username: c?.username ?? "",
  password: "",
  trust_cert: c?.trust_cert ?? true,
});

function ConnectionForm({ projectId, role, conn }: { projectId: number; role: ConnectionRole; conn: ConnectionOut | null }) {
  const uid = useId();
  const [draft, setDraft] = useState<ConnDraft>(() => fromConn(conn));
  const [result, setResult] = useState<TestResult | null>(null);
  const title = role === "source" ? "Source database" : "Destination database";

  // Re-sync when the saved connection changes (after save/refetch); the password box always clears.
  // Keyed on content, not identity: unrelated refetches must not wipe in-progress edits.
  const connKey = JSON.stringify(conn);
  useEffect(() => { setDraft(fromConn(conn)); }, [connKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = <K extends keyof ConnDraft>(k: K, v: ConnDraft[K]) => { setDraft((d) => ({ ...d, [k]: v })); setResult(null); };

  const payload = (): ConnectionIn => ({
    server: draft.server.trim(),
    port: Number(draft.port) || 1433,
    database_name: draft.database_name.trim(),
    username: draft.username.trim(),
    password: draft.password === "" ? null : draft.password, // blank keeps the stored password
    trust_cert: draft.trust_cert,
  });
  // After a successful save the stored password is the typed one: always empty the box.
  const put = async () => {
    const res = await api<unknown>(`/api/projects/${projectId}/connections/${role}`, json("PUT", payload()));
    setDraft((d) => ({ ...d, password: "" }));
    return res;
  };

  const save = useProjectMutation<unknown, void>(projectId, { mutationFn: put, onSuccess: () => setResult(null) });
  // Test saves first so the test always reflects what is on screen.
  const test = useProjectMutation<TestResult, void>(projectId, {
    mutationFn: async () => {
      await put();
      return api<TestResult>(`/api/projects/${projectId}/connections/${role}/test`, json("POST"));
    },
    onSuccess: setResult,
    onError: (e) => setResult({ ok: false, message: errorMessage(e) }),
  });

  const complete = draft.server.trim() && draft.database_name.trim() && draft.username.trim();
  const onSubmit = (e: FormEvent) => { e.preventDefault(); if (complete) save.mutate(); };

  return (
    <form className="panel conn" onSubmit={onSubmit} aria-label={title}>
      <h2>{title}</h2>
      <div className="conn__grid">
        <div className="field conn__server">
          <label className="field__label" htmlFor={`${uid}-server`}>Server</label>
          <input id={`${uid}-server`} className="input mono" value={draft.server} onChange={(e) => set("server", e.target.value)} autoComplete="off" />
        </div>
        <div className="field conn__port">
          <label className="field__label" htmlFor={`${uid}-port`}>Port</label>
          <input id={`${uid}-port`} className="input mono num" inputMode="numeric" value={draft.port} onChange={(e) => set("port", e.target.value)} />
        </div>
        <div className="field conn__db">
          <label className="field__label" htmlFor={`${uid}-db`}>Database</label>
          <input id={`${uid}-db`} className="input mono" value={draft.database_name} onChange={(e) => set("database_name", e.target.value)} autoComplete="off" />
        </div>
        <div className="field">
          <label className="field__label" htmlFor={`${uid}-user`}>Username</label>
          <input id={`${uid}-user`} className="input mono" value={draft.username} onChange={(e) => set("username", e.target.value)} autoComplete="off" />
        </div>
        <div className="field">
          <label className="field__label" htmlFor={`${uid}-pw`}>Password</label>
          <input
            id={`${uid}-pw`} className="input" type="password" value={draft.password} autoComplete="new-password"
            placeholder={conn?.has_password ? "Leave blank to keep" : ""}
            onChange={(e) => set("password", e.target.value)}
          />
          {conn?.has_password && <span className="field__hint conn__saved"><Icon name="check" size={11} /> Saved password</span>}
        </div>
      </div>
      <label className="conn__check">
        <input type="checkbox" checked={draft.trust_cert} onChange={(e) => set("trust_cert", e.target.checked)} />
        Trust server certificate
      </label>
      <div className="conn__actions">
        <button type="submit" className="btn" disabled={!complete || save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>
        <button type="button" className="btn" disabled={!complete || test.isPending} onClick={() => test.mutate()}>
          {test.isPending ? "Testing…" : "Test connection"}
        </button>
      </div>
      {save.isError && <p className="notice notice--error" role="alert">{errorMessage(save.error)}</p>}
      {result && (
        <p className={`notice ${result.ok ? "notice--success" : "notice--error"}`} role="status">
          <Icon name={result.ok ? "check" : "x"} size={14} />
          <span className="conn__message">{result.message}</span>
        </p>
      )}
    </form>
  );
}

// --- table browser -----------------------------------------------------------

function TableBrowser({ projectId, enabled }: { projectId: number; enabled: boolean }) {
  const tables = useQuery({
    queryKey: [...keys.project(projectId), "source-tables"],
    queryFn: () => api<SourceTable[]>(`/api/projects/${projectId}/source/tables`),
    enabled,
    retry: false,
  });
  const [picked, setPicked] = useState<{ schema: string; name: string } | null>(null);
  const preview = useQuery({
    queryKey: [...keys.project(projectId), "source-preview", picked?.schema, picked?.name],
    queryFn: () => api<Preview>(`/api/projects/${projectId}/source/tables/${encodeURIComponent(picked!.schema)}/${encodeURIComponent(picked!.name)}/preview?limit=50`),
    enabled: picked !== null,
    retry: false,
  });

  return (
    <section className="panel browser" aria-labelledby="browser-h">
      <div className="browser__head">
        <h2 id="browser-h">Source tables</h2>
        {tables.data && <span className="subtle">{tables.data.length} tables</span>}
      </div>
      {!enabled && <p className="browser__note">Save a source connection to browse its tables.</p>}
      {tables.isError && <p className="notice notice--error browser__note" role="alert">{errorMessage(tables.error)}</p>}
      {tables.isLoading && <p className="browser__note subtle">Loading tables…</p>}
      {tables.data && (
        <div className="browser__body">
          <ul className="browser__list">
            {tables.data.map((t) => {
              const active = picked?.schema === t.schema && picked.name === t.name;
              return (
                <li key={`${t.schema}.${t.name}`}>
                  <button
                    type="button"
                    className={`browser__table${active ? " is-selected" : ""}`}
                    aria-pressed={active}
                    onClick={() => setPicked({ schema: t.schema, name: t.name })}
                  >
                    <span className="mono browser__name">{t.schema}.{t.name}</span>
                    <span className="num browser__count">{t.row_count.toLocaleString("en-US")}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="browser__preview">
            {!picked && <p className="subtle">Select a table to preview its first 50 rows.</p>}
            {picked && (
              <>
                <h3 className="mono browser__title">{picked.schema}.{picked.name}</h3>
                {preview.isLoading && <p className="subtle">Loading…</p>}
                {preview.isError && <p className="notice notice--error" role="alert">{errorMessage(preview.error)}</p>}
                {preview.data && <DataGrid columns={preview.data.columns} rows={preview.data.rows} maxHeight={360} />}
              </>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

// --- CSV panel ---------------------------------------------------------------

function CsvPanel({ projectId }: { projectId: number }) {
  const files = useQuery({
    queryKey: [...keys.project(projectId), "csv"],
    queryFn: () => api<CsvFileRecord[]>(`/api/projects/${projectId}/csv`),
  });
  const input = useRef<HTMLInputElement>(null);
  const [previewId, setPreviewId] = useState<number | null>(null);
  const [deleting, setDeleting] = useState<CsvFileRecord | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: [...keys.project(projectId), "csv-preview", previewId],
    queryFn: () => api<Preview>(`/api/csv/${previewId}/preview?limit=50`),
    enabled: previewId !== null,
    retry: false,
  });

  const upload = useProjectMutation<CsvFileRecord, File>(projectId, {
    mutationFn: (file) => {
      const form = new FormData();
      form.append("file", file);
      return api<CsvFileRecord>(`/api/projects/${projectId}/csv`, { method: "POST", body: form });
    },
    onSuccess: (f) => { setPreviewId(f.id); setRowError(null); },
    onSettled: () => { if (input.current) input.current.value = ""; },
  });
  const remove = useProjectMutation<void, number>(projectId, {
    mutationFn: (id) => api<void>(`/api/csv/${id}`, { method: "DELETE" }),
    onSuccess: (_d, id) => { setDeleting(null); setRowError(null); if (previewId === id) setPreviewId(null); },
    onError: (e) => { setDeleting(null); setRowError(errorMessage(e)); }, // 409: file in use by an entity
  });

  return (
    <section className="panel csv" aria-labelledby="csv-h">
      <div className="browser__head">
        <h2 id="csv-h">CSV files</h2>
        <label className={`btn csv__upload${upload.isPending ? " is-disabled" : ""}`}>
          {upload.isPending ? "Uploading…" : "Upload CSV"}
          <input
            ref={input} type="file" accept=".csv,text/csv" className="visually-hidden" disabled={upload.isPending}
            aria-label="Upload CSV file"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); }}
          />
        </label>
      </div>
      {upload.isError && <p className="notice notice--error csv__note" role="alert">{errorMessage(upload.error)}</p>}
      {rowError && <p className="notice notice--error csv__note" role="alert">{rowError}</p>}
      {files.isError && <p className="notice notice--error csv__note" role="alert">{errorMessage(files.error)}</p>}
      {files.data && files.data.length === 0 && (
        <p className="browser__note subtle">No CSV files yet. Upload one to use it as an entity source.</p>
      )}
      {files.data && files.data.length > 0 && (
        <table className="csv__table">
          <thead>
            <tr><th>File</th><th>Encoding</th><th>Delimiter</th><th className="csv__r">Rows</th><th><span className="visually-hidden">Actions</span></th></tr>
          </thead>
          <tbody>
            {files.data.map((f) => (
              <tr key={f.id} className={previewId === f.id ? "is-selected" : undefined}>
                <td className="mono">{f.original_name}</td>
                <td>{f.encoding}</td>
                <td>{DELIMITER_NAME[f.delimiter] ?? JSON.stringify(f.delimiter)}</td>
                <td className="csv__r num">{f.row_count.toLocaleString("en-US")}</td>
                <td className="csv__actions">
                  <button type="button" className="btn btn--ghost" onClick={() => setPreviewId(f.id)}>Preview</button>
                  <button type="button" className="btn btn--ghost csv__delete" onClick={() => setDeleting(f)}>Delete</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {previewId !== null && (
        <div className="csv__preview">
          {preview.isError && <p className="notice notice--error" role="alert">{errorMessage(preview.error)}</p>}
          {preview.data && <DataGrid columns={preview.data.columns} rows={preview.data.rows} maxHeight={300} />}
        </div>
      )}
      {deleting && (
        <ConfirmDialog
          title="Delete CSV file"
          body={<p>Removes <strong>{deleting.original_name}</strong> from this project. Files used by an entity cannot be deleted.</p>}
          confirmText={deleting.original_name}
          actionLabel="Delete file"
          busy={remove.isPending}
          onConfirm={() => remove.mutate(deleting.id)}
          onCancel={() => setDeleting(null)}
        />
      )}
    </section>
  );
}
