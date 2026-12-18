import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError, errorMessage, json } from "../api/client";
import { invalidateAfterMutation, keys, useProjects } from "../api/queries";
import type { ProjectDetail, ProjectSummary, SampleProjectCreated } from "../api/types";
import ConfirmDialog from "../components/ConfirmDialog";
import Icon from "../components/Icon";
import { formatDateTime } from "../lib/format";
import "./ProjectList.css";

/** The sample project (backend app/demo/sample/project.yaml) and its demo destination. The legacy
 *  arrow name is still matched so samples created before the rename can be replaced too. */
export const SAMPLE_NAME_PREFIX = "Trident to Meridian (sample)";
export const LEGACY_SAMPLE_NAME_PREFIX = "Trident → Meridian (sample)";
export const SAMPLE_DESTINATION_DB = "MeridianERP";
export const SAMPLE_CONFLICT_COPY =
  "A sample project already exists on this destination. Delete it and create a fresh one?";

/** Existing sample projects that write to the demo destination (the cause of a 409). */
async function findConflictingSamples(): Promise<ProjectSummary[]> {
  const all = await api<ProjectSummary[]>("/api/projects");
  const candidates = all.filter((p) => p.name.startsWith(SAMPLE_NAME_PREFIX) || p.name.startsWith(LEGACY_SAMPLE_NAME_PREFIX));
  const details = await Promise.all(candidates.map((p) => api<ProjectDetail>(`/api/projects/${p.id}`)));
  return details.filter((d) => d.destination?.database_name === SAMPLE_DESTINATION_DB);
}

function NewProjectForm({ onCancel }: { onCancel(): void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const create = useMutation({
    mutationFn: () => api<{ id: number }>("/api/projects", json("POST", { name: name.trim(), description })),
    onSuccess: async ({ id }) => {
      await invalidateAfterMutation(qc);
      navigate(`/projects/${id}/source`);
    },
  });

  return (
    <form
      className="panel new-project"
      onSubmit={(e) => {
        e.preventDefault();
        if (name.trim()) create.mutate();
      }}
    >
      <h2 className="new-project__title">New project</h2>
      <div className="new-project__fields">
        <label className="field">
          <span className="field__label">Name</span>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus required />
        </label>
        <label className="field">
          <span className="field__label">Description <span className="subtle">(optional)</span></span>
          <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
      </div>
      {create.isError && <p className="notice notice--error" role="alert">{errorMessage(create.error)}</p>}
      <div className="actions new-project__actions">
        <button type="button" className="btn btn--ghost" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn--primary" disabled={!name.trim() || create.isPending}>
          {create.isPending ? "Creating…" : "Create project"}
        </button>
      </div>
    </form>
  );
}

export default function ProjectList() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const projects = useProjects();
  const [showNew, setShowNew] = useState(false);
  const [toDelete, setToDelete] = useState<ProjectSummary | null>(null);
  const [sampleConflict, setSampleConflict] = useState<ProjectSummary[] | null>(null);

  // POST the sample; on 409 (a sample already owns the demo destination's staging tables) look up the
  // existing sample project(s) so the user can replace them. Other errors surface inline.
  const createSample = useMutation({
    mutationFn: async (): Promise<SampleProjectCreated | { conflict: ProjectSummary[] }> => {
      try {
        return await api<SampleProjectCreated>("/api/demo/sample-project", { method: "POST" });
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          const existing = await findConflictingSamples();
          if (existing.length > 0) return { conflict: existing };
        }
        throw err;
      }
    },
    onSuccess: async (res) => {
      if ("conflict" in res) {
        replaceSample.reset();
        setSampleConflict(res.conflict);
        return;
      }
      await invalidateAfterMutation(qc);
      navigate(`/projects/${res.project_id}/source`);
    },
  });

  const replaceSample = useMutation({
    mutationFn: async (existing: ProjectSummary[]) => {
      for (const p of existing) {
        try {
          await api<void>(`/api/projects/${p.id}`, { method: "DELETE" });
        } catch (err) {
          if (!(err instanceof ApiError && err.status === 404)) throw err; // already gone: fine
        }
      }
      return api<SampleProjectCreated>("/api/demo/sample-project", { method: "POST" });
    },
    onSuccess: async ({ project_id }) => {
      setSampleConflict(null);
      await invalidateAfterMutation(qc);
      navigate(`/projects/${project_id}/source`);
    },
    onSettled: () => invalidateAfterMutation(qc),
  });

  const deleteProject = useMutation({
    mutationFn: (p: ProjectSummary) => api<void>(`/api/projects/${p.id}`, { method: "DELETE" }),
    onSuccess: (_d, p) => {
      setToDelete(null);
      qc.removeQueries({ queryKey: keys.project(p.id) });
      return invalidateAfterMutation(qc);
    },
  });

  const sampleError = createSample.isError ? errorMessage(createSample.error) : null;
  const list = projects.data ?? [];

  return (
    <main className="page">
      <div className="page__head">
        <div>
          <h1>Projects</h1>
          <p className="page__lede">
            Each project moves one source system into one SQL Server destination: source, extraction, lookups,
            load, report and cleanup.
          </p>
        </div>
        <div className="actions">
          <button type="button" className="btn" onClick={() => createSample.mutate()} disabled={createSample.isPending}>
            {createSample.isPending ? "Creating sample…" : "New sample project"}
          </button>
          <button type="button" className="btn btn--primary" onClick={() => setShowNew(true)} disabled={showNew}>
            New project
          </button>
        </div>
      </div>

      {sampleError && <p className="notice notice--error project-list__notice" role="alert">{sampleError}</p>}
      {showNew && <NewProjectForm onCancel={() => setShowNew(false)} />}

      {projects.isPending ? (
        <p className="subtle">Loading projects…</p>
      ) : projects.isError ? (
        <p className="notice notice--error" role="alert">Could not load projects: {errorMessage(projects.error)}</p>
      ) : list.length === 0 ? (
        <div className="panel project-list__empty">
          <h2>No projects yet</h2>
          <p className="muted">
            Create the sample project to walk through a complete Trident ERP v4 → Meridian Cloud ERP migration, or
            start an empty project for your own databases.
          </p>
        </div>
      ) : (
        <div className="panel project-list">
          <table className="project-list__table">
            <thead>
              <tr>
                <th scope="col">Project</th>
                <th scope="col" className="project-list__updated">Last updated</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {list.map((p) => (
                <tr key={p.id}>
                  <td>
                    <Link to={`/projects/${p.id}/source`} className="project-list__name">{p.name}</Link>
                    {p.description && <p className="project-list__desc">{p.description}</p>}
                  </td>
                  <td className="project-list__updated num">{formatDateTime(p.updated_at)}</td>
                  <td className="project-list__actions">
                    <button
                      type="button"
                      className="btn btn--ghost btn--icon"
                      aria-label={`Delete ${p.name}`}
                      title="Delete project"
                      onClick={() => {
                        deleteProject.reset();
                        setToDelete(p);
                      }}
                    >
                      <Icon name="trash" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {toDelete && (
        <ConfirmDialog
          title="Delete project"
          body={
            <p>
              This removes <strong>{toDelete.name}</strong> and its settings, entities, mappings and run history from
              Migration Studio. Data already loaded into the destination is not touched — run Cleanup first to drop
              staging tables.
            </p>
          }
          confirmText={toDelete.name}
          actionLabel="Delete project"
          onConfirm={() => deleteProject.mutate(toDelete)}
          onCancel={() => setToDelete(null)}
          busy={deleteProject.isPending}
          error={deleteProject.isError ? errorMessage(deleteProject.error) : null}
        />
      )}

      {sampleConflict && (
        <ConfirmDialog
          title="Replace the sample project"
          body={
            <>
              <p>{SAMPLE_CONFLICT_COPY}</p>
              <p>These projects will be deleted:</p>
              <ul className="project-list__doomed">
                {sampleConflict.map((p) => <li key={p.id}><strong>{p.name}</strong></li>)}
              </ul>
            </>
          }
          confirmText="REPLACE"
          actionLabel="Delete and recreate"
          onConfirm={() => replaceSample.mutate(sampleConflict)}
          onCancel={() => {
            setSampleConflict(null);
            createSample.reset();
          }}
          busy={replaceSample.isPending}
          error={replaceSample.isError ? errorMessage(replaceSample.error) : null}
        />
      )}
    </main>
  );
}
