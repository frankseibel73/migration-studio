import { Navigate, useNavigate, useParams } from "react-router-dom";
import { errorMessage } from "../api/client";
import { useProject, useProjectStatus } from "../api/queries";
import Stepper from "../components/Stepper";
import { isStepKey, STEPS } from "../lib/steps";
import "./ProjectWorkspace.css";

export default function ProjectWorkspace() {
  const params = useParams<{ id: string; step: string }>();
  const navigate = useNavigate();
  const projectId = Number(params.id);
  const project = useProject(projectId);
  const status = useProjectStatus(projectId);

  if (!Number.isInteger(projectId)) return <Navigate to="/" replace />;
  if (!isStepKey(params.step)) return <Navigate to={`/projects/${projectId}/source`} replace />;

  const active = STEPS.find((s) => s.key === params.step)!;
  const StepComponent = active.component;
  const steps = STEPS.map((s) => ({ key: s.key, label: s.label, status: status.data?.[s.key] ?? "todo" }));

  return (
    <div className="workspace">
      <aside className="workspace__rail">
        <Stepper steps={steps} active={active.key} onSelect={(key) => navigate(`/projects/${projectId}/${key}`)} />
        {status.isError && <p className="workspace__status-error">Step status unavailable</p>}
      </aside>
      <main className="workspace__main">
        {project.isPending ? (
          <p className="subtle">Loading project…</p>
        ) : project.isError ? (
          <div className="notice notice--error" role="alert">
            Could not open this project: {errorMessage(project.error)}
          </div>
        ) : (
          <StepComponent key={active.key} project={project.data} />
        )}
      </main>
    </div>
  );
}
