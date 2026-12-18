import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, errorMessage, json } from "../api/client";
import { keys, useAppSettings, useProjectMutation } from "../api/queries";
import type { ReportNotes } from "../api/types";
import type { StepProps } from "../lib/steps";
import "./ReportStep.css";

const AI_HINT = "AI drafting is coming in a later release";

export default function ReportStep({ project }: StepProps) {
  const pid = project.id;
  const qc = useQueryClient();
  const settings = useAppSettings();
  const notesKey = [...keys.project(pid), "report-notes"];
  const previewKey = [...keys.project(pid), "report-preview"];
  const notesQ = useQuery({ queryKey: notesKey, queryFn: () => api<ReportNotes>(`/api/projects/${pid}/report/notes`) });
  const previewQ = useQuery({
    queryKey: previewKey,
    queryFn: () => api<string>(`/api/projects/${pid}/report/preview`),
    gcTime: 0,
  });

  const [draft, setDraft] = useState<ReportNotes | null>(null);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (draft === null && notesQ.data) setDraft(notesQ.data);
  }, [notesQ.data, draft]);
  const dirty = !!draft && !!notesQ.data
    && (draft.executive_summary !== notesQ.data.executive_summary || draft.risks !== notesQ.data.risks);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const save = useProjectMutation<ReportNotes, ReportNotes>(pid, {
    mutationFn: (notes) => api<ReportNotes>(`/api/projects/${pid}/report/notes`, json("PUT", notes)),
    onSuccess: (notes) => {
      qc.setQueryData(notesKey, notes);
      setDraft(notes);
      setSaved(true);
      void qc.invalidateQueries({ queryKey: previewKey });
    },
  });

  // The download is a plain link; the server logs report_generated, so refresh status afterwards.
  const onDownload = () => {
    window.setTimeout(() => void qc.invalidateQueries({ queryKey: keys.project(pid) }), 1500);
  };

  const aiOn = settings.data?.ai_enabled === true;

  return (
    <div className="report">
      <div className="page__head">
        <div>
          <h1>Report</h1>
          <p className="page__lede">
            Add your own summary and open risks, then download a single self-contained HTML report to share.
          </p>
        </div>
        <a className="btn btn--primary report__download" href={`/api/projects/${pid}/report.html`} onClick={onDownload}>
          Download HTML
        </a>
      </div>

      <div className="report__cols">
        <section className="panel report__notes">
          {!draft && <p className="subtle">Loading notes…</p>}
          {draft && <>
          <label className="field">
            <span className="field__label">Executive summary</span>
            <textarea
              className="textarea" rows={7} value={draft?.executive_summary ?? ""}
              onChange={(e) => { setSaved(false); setDraft((d) => ({ ...(d ?? { risks: "" }), executive_summary: e.target.value })); }}
            />
          </label>
          <label className="field">
            <span className="field__label">Risks &amp; open items</span>
            <textarea
              className="textarea" rows={7} value={draft?.risks ?? ""}
              onChange={(e) => { setSaved(false); setDraft((d) => ({ ...(d ?? { executive_summary: "" }), risks: e.target.value })); }}
            />
          </label>
          </>}
          <p className="subtle report__hint">Paragraphs and '- ' bullets are supported</p>
          {save.isError && <p className="notice notice--error" role="alert">{errorMessage(save.error)}</p>}
          <div className="actions report__actions">
            <button
              type="button" className="btn btn--primary" disabled={!dirty || save.isPending}
              onClick={() => draft && save.mutate(draft)}
            >
              {save.isPending ? "Saving…" : "Save"}
            </button>
            {dirty && <span className="subtle">Unsaved changes</span>}
            {!dirty && saved && <span className="subtle" role="status">Saved</span>}
            <span className="report__spacer" />
            <button type="button" className="btn" disabled={!aiOn} title={aiOn ? undefined : AI_HINT}>
              Draft with AI
            </button>
          </div>
        </section>

        <section className="report__preview">
          <h2>Preview</h2>
          {previewQ.isError ? (
            <p className="notice notice--error" role="alert">{errorMessage(previewQ.error)}</p>
          ) : previewQ.data === undefined ? (
            <p className="subtle">Building preview…</p>
          ) : (
            <iframe title="Report preview" className="report__frame" sandbox="" srcDoc={previewQ.data} />
          )}
        </section>
      </div>
    </div>
  );
}
