import type { ColumnMappingIn, LookupType, MappingKind } from "../api/types";
import Icon from "./Icon";
import "./MappingGrid.css";

export interface MappingGridProps {
  rows: ColumnMappingIn[];
  lookupTypes: LookupType[];
  onChange: (rows: ColumnMappingIn[]) => void;
  /** Row index the server rejected, with its message (from a 422 `{detail, index}`). */
  error?: { index: number; message: string } | null;
}

const KINDS: { value: MappingKind; label: string }[] = [
  { value: "column", label: "Column" },
  { value: "expression", label: "Expression" },
  { value: "lookup", label: "Lookup" },
  { value: "constant", label: "Constant" },
  { value: "unmapped", label: "Unmapped" },
];

const STATUS_LABEL = { suggested: "Suggested", accepted: "Accepted", rejected: "Rejected" } as const;

const sourceHint = (k: MappingKind) =>
  k === "column" ? "staging column" : k === "expression" ? "T-SQL expression" : k === "lookup" ? "staging column to look up" : "value";

/** Editable target-column to source mapping grid. One row per destination column. */
export default function MappingGrid({ rows, lookupTypes, onChange, error }: MappingGridProps) {
  const patch = (i: number, p: Partial<ColumnMappingIn>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...p } : r)));
  const showAi = rows.some((r) => r.origin === "ai" || r.confidence != null || r.rationale);
  const showOrigin = showAi || rows.some((r) => r.origin && r.origin !== "manual");

  if (rows.length === 0) {
    return <p className="mapping-grid__empty">No column mappings yet. Scaffold from the target table to start.</p>;
  }
  return (
    <div className="mapping-grid">
      <table className="mapping-grid__table">
        <thead>
          <tr>
            <th>Target column</th>
            <th>Kind</th>
            <th>Source</th>
            <th>Lookup type</th>
            <th>Status</th>
            {showOrigin && <th>Origin</th>}
            {showAi && <th title="Confidence">Conf.</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const bad = error?.index === i;
            const noSource = r.kind === "unmapped";
            return (
              <tr key={`${r.target_column}-${i}`} className={bad ? "is-invalid" : undefined} aria-invalid={bad || undefined}>
                <td className="mono mapping-grid__target">{r.target_column}</td>
                <td>
                  <select
                    className="input" aria-label={`Kind for ${r.target_column}`} value={r.kind}
                    onChange={(e) => {
                      const kind = e.target.value as MappingKind;
                      patch(i, {
                        kind,
                        lookup_type_id: kind === "lookup" ? r.lookup_type_id ?? null : null,
                        ...(kind === "unmapped" ? { source_expression: null } : {}),
                      });
                    }}
                  >
                    {KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
                  </select>
                </td>
                <td>
                  <input
                    className="input mono" aria-label={`Source for ${r.target_column}`} placeholder={noSource ? "" : sourceHint(r.kind)}
                    disabled={noSource} value={r.source_expression ?? ""}
                    onChange={(e) => patch(i, { source_expression: e.target.value })}
                  />
                </td>
                <td>
                  {r.kind === "lookup" ? (
                    <select
                      className="input" aria-label={`Lookup type for ${r.target_column}`} value={r.lookup_type_id ?? ""}
                      onChange={(e) => patch(i, { lookup_type_id: e.target.value ? Number(e.target.value) : null })}
                    >
                      <option value="">Select…</option>
                      {lookupTypes.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                    </select>
                  ) : (
                    <span className="subtle">—</span>
                  )}
                </td>
                <td>
                  {r.status ? (
                    <div className="mapping-grid__status">
                      <span className={`chip chip--${r.status}`}>
                        {r.status === "accepted" && <Icon name="check" size={12} />}
                        {r.status === "rejected" && <Icon name="x" size={12} />}
                        {r.status === "suggested" && <Icon name="ring" size={12} />}
                        {STATUS_LABEL[r.status]}
                      </span>
                      {r.status === "suggested" && (
                        <>
                          <button
                            type="button" className="btn btn--ghost" aria-label={`Accept ${r.target_column}`}
                            onClick={() => patch(i, { status: "accepted" })}
                          >Accept</button>
                          <button
                            type="button" className="btn btn--ghost" aria-label={`Reject ${r.target_column}`}
                            onClick={() => patch(i, { status: "rejected" })}
                          >Reject</button>
                        </>
                      )}
                    </div>
                  ) : (
                    <span className="subtle">—</span>
                  )}
                  {bad && <p className="mapping-grid__error" role="alert">{error.message}</p>}
                </td>
                {showOrigin && <td><span className="chip chip--origin">{r.origin ?? "manual"}</span></td>}
                {showAi && (
                  <td title={r.rationale ?? undefined} className="num">
                    {r.confidence != null ? `${Math.round(r.confidence * 100)}%` : "—"}
                    {r.rationale && <span className="mapping-grid__why"> why</span>}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
