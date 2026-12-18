import { useState } from "react";
import { api, errorMessage, json } from "../api/client";
import { useProjectMutation } from "../api/queries";
import type { CleanupResult } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import type { StepProps } from "../lib/steps";
import "./CleanupStep.css";

type Mode = "truncate" | "drop";

const OPTIONS: { mode: Mode; title: string; blurb: string; action: string }[] = [
  {
    mode: "truncate", title: "Clear staging data", action: "Clear staging",
    blurb: "Empties this project's stg_ tables and its rows in lookup_map, rejects and run_log, keeping the tables so you can re-extract.",
  },
  {
    mode: "drop", title: "Drop the etl schema", action: "Drop schema",
    blurb: "Drops this project's staging tables and, when no other project uses it, the whole etl schema from the destination.",
  },
];

export default function CleanupStep({ project }: StepProps) {
  const pid = project.id;
  const dbName = project.destination?.database_name ?? null;
  const [asking, setAsking] = useState<Mode | null>(null);
  const [result, setResult] = useState<CleanupResult | null>(null);
  const [inlineError, setInlineError] = useState<string | null>(null);

  const run = useProjectMutation<CleanupResult, Mode>(pid, {
    mutationFn: (mode) => api<CleanupResult>(`/api/projects/${pid}/cleanup`, json("POST", { mode, confirm: dbName })),
    onSuccess: (res) => { setResult(res); setInlineError(null); setAsking(null); },
  });
  const option = OPTIONS.find((o) => o.mode === asking);

  return (
    <div className="cleanup">
      <div className="page__head">
        <div>
          <h1>Cleanup</h1>
          <p className="page__lede">
            Remove what this project left in the destination database. Your migrated business data is never touched.
          </p>
        </div>
      </div>

      {!dbName && <p className="notice notice--warn">Set a destination connection on the Source step first.</p>}

      <div className="cleanup__options">
        {OPTIONS.map((o) => (
          <section key={o.mode} className="panel cleanup__card">
            <h2>{o.title}</h2>
            <p>{o.blurb}</p>
            <button
              type="button" className={o.mode === "drop" ? "btn btn--danger" : "btn"} disabled={!dbName}
              onClick={() => { run.reset(); setAsking(o.mode); }}
            >
              {o.title}
            </button>
          </section>
        ))}
      </div>

      {inlineError && <p className="notice notice--error" role="alert">{inlineError}</p>}

      {result && (
        <section className="panel cleanup__result" role="region" aria-label="Cleanup result">
          <h2>Cleanup complete</h2>
          <dl>
            <dt>Tables truncated</dt>
            <dd>{result.truncated.length ? result.truncated.map((t) => <code key={t}>{t}</code>) : <span className="subtle">none</span>}</dd>
            <dt>Tables dropped</dt>
            <dd>{result.dropped.length ? result.dropped.map((t) => <code key={t}>{t}</code>) : <span className="subtle">none</span>}</dd>
            <dt>etl schema dropped</dt>
            <dd><strong>{result.schema_dropped ? "Yes" : "No"}</strong></dd>
          </dl>
          {result.schema_kept_reason && <p className="notice notice--warn">{result.schema_kept_reason}</p>}
        </section>
      )}

      {option && dbName && (
        <ConfirmDialog
          title={option.title}
          body={<p>{option.blurb} This cannot be undone.</p>}
          confirmText={dbName}
          actionLabel={option.action}
          busy={run.isPending}
          error={run.isError ? errorMessage(run.error) : null}
          onConfirm={() => run.mutateAsync(option.mode).catch(() => undefined)}
          onCancel={() => { run.reset(); setAsking(null); }}
        />
      )}
    </div>
  );
}
