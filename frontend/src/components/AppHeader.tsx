import { Link, NavLink, useMatch } from "react-router-dom";
import { useProject } from "../api/queries";
import Icon from "./Icon";
import "./AppHeader.css";

/** Wordmark glyph: source block → destination block. */
function Mark() {
  return (
    <svg width="22" height="16" viewBox="0 0 22 16" aria-hidden="true" className="app-header__mark">
      <rect x="1" y="3" width="7" height="10" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <rect x="14" y="3" width="7" height="10" rx="1.5" fill="currentColor" />
      <path d="M8 8h6" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

export default function AppHeader() {
  const match = useMatch("/projects/:id/*");
  const projectId = match ? Number(match.params.id) : undefined;
  const { data: project } = useProject(projectId);

  return (
    <header className="app-header">
      <div className="app-header__left">
        <Link to="/" className="app-header__brand">
          <Mark />
          <span>Migration Studio</span>
        </Link>
        {projectId !== undefined && (
          <>
            <span className="app-header__sep" aria-hidden="true">/</span>
            <span className="app-header__project" title={project?.name}>
              {project?.name ?? "…"}
            </span>
          </>
        )}
      </div>
      <nav className="app-header__nav" aria-label="Main">
        <NavLink to="/" end className="app-header__link app-header__link--home">Projects</NavLink>
        <NavLink to="/settings" className="app-header__link">
          <Icon name="gear" size={15} />
          Settings
        </NavLink>
      </nav>
    </header>
  );
}
