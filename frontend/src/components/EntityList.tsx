import type { Entity, Run } from "../api/types";
import RunBadge from "./RunBadge";
import "./EntityList.css";

export interface EntityListProps {
  entities: Entity[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  onAdd: () => void;
  /** Latest extract run per entity id, shown as a small badge. */
  lastRuns?: Record<number, Run | undefined>;
  adding?: boolean;
  /** Hide the Add entity button (steps that only consume entities). */
  hideAdd?: boolean;
}

/** Ordered list of entities (one per target table) with an add button. */
export default function EntityList({ entities, selectedId, onSelect, onAdd, lastRuns, adding, hideAdd }: EntityListProps) {
  return (
    <nav className="entity-list" aria-label="Entities">
      <div className="entity-list__head">
        <h2>Entities</h2>
        {!hideAdd && <button type="button" className="btn" onClick={onAdd} disabled={adding}>Add entity</button>}
      </div>
      {entities.length === 0 ? (
        <p className="entity-list__empty">No entities yet. Add one per destination table you plan to fill.</p>
      ) : (
        <ul>
          {entities.map((e) => {
            const run = lastRuns?.[e.id];
            return (
              <li key={e.id}>
                <button
                  type="button"
                  className={`entity-list__item${e.id === selectedId ? " is-selected" : ""}`}
                  aria-current={e.id === selectedId ? "true" : undefined}
                  onClick={() => onSelect(e.id)}
                >
                  <span className="entity-list__order num">{e.run_order}</span>
                  <span className="entity-list__main">
                    <span className="entity-list__name">{e.name}</span>
                    <span className="entity-list__meta mono">
                      {e.source_kind === "csv" ? "CSV" : "SQL"} → {e.target_table || "no target"}
                    </span>
                  </span>
                  {run && <RunBadge status={run.status} />}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </nav>
  );
}
