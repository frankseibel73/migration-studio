import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, errorMessage, json } from "../api/client";
import { invalidateAfterMutation, useAppSettings } from "../api/queries";
import type { DemoResetResult } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import Icon from "../components/Icon";
import "./Settings.css";

export const AI_OFF_COPY = "AI assistance is coming in a later release.";

export default function Settings() {
  const qc = useQueryClient();
  const settings = useAppSettings();
  const [confirming, setConfirming] = useState(false);
  const reset = useMutation({
    mutationFn: () => api<DemoResetResult>("/api/demo/reset", json("POST", { confirm: "RESET" })),
    onSuccess: () => setConfirming(false),
    onSettled: () => invalidateAfterMutation(qc),
  });

  const ai = settings.data;
  return (
    <main className="page settings">
      <div className="page__head">
        <div>
          <h1>Settings</h1>
          <p className="page__lede">Environment status and demo housekeeping.</p>
        </div>
      </div>

      <section className="panel settings__card" aria-labelledby="ai-heading">
        <div className="settings__card-head">
          <h2 id="ai-heading">AI assistance</h2>
          {ai && (
            <span className={`settings__pill ${ai.ai_enabled ? "is-on" : "is-off"}`}>
              <Icon name={ai.ai_enabled ? "check" : "ring"} size={12} />
              {ai.ai_enabled ? "On" : "Off"}
            </span>
          )}
        </div>
        {settings.isPending ? (
          <p className="subtle">Checking…</p>
        ) : settings.isError ? (
          <p className="notice notice--error" role="alert">{errorMessage(settings.error)}</p>
        ) : ai?.ai_enabled ? (
          <p className="muted">
            AI suggestions are available for mappings and lookups{ai.model ? <> using <code>{ai.model}</code></> : null}.
          </p>
        ) : (
          <p className="muted">{AI_OFF_COPY}</p>
        )}
      </section>

      <section className="panel settings__card" aria-labelledby="demo-heading">
        <div className="settings__card-head">
          <h2 id="demo-heading">Demo databases</h2>
        </div>
        <p className="muted">
          Drops and recreates the fictional <code>TridentERP</code> source and <code>MeridianERP</code> destination
          from their seed scripts. Projects stay in Migration Studio, but anything loaded or staged in the demo
          destination is lost.
        </p>
        {reset.isSuccess && (
          <p className="notice notice--success settings__result" role="status">
            Demo databases reset: {reset.data.databases.join(", ")}.
          </p>
        )}
        <div className="settings__card-actions">
          <button
            type="button"
            className="btn"
            onClick={() => {
              reset.reset();
              setConfirming(true);
            }}
          >
            Reset demo databases
          </button>
        </div>
      </section>

      {confirming && (
        <ConfirmDialog
          title="Reset demo databases"
          body={
            <p>
              TridentERP and MeridianERP will be dropped and rebuilt from scratch. This takes a few seconds and cannot
              be undone.
            </p>
          }
          confirmText="RESET"
          actionLabel="Reset databases"
          onConfirm={() => reset.mutate()}
          onCancel={() => setConfirming(false)}
          busy={reset.isPending}
          error={reset.isError ? errorMessage(reset.error) : null}
        />
      )}
    </main>
  );
}
