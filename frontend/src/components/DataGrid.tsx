import "./DataGrid.css";

export interface DataGridProps {
  columns: string[];
  rows: unknown[][];
  maxHeight?: number;
}

function Cell({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <td className="grid__null">NULL</td>;
  if (typeof value === "number") return <td className="grid__num">{value.toLocaleString("en-US", { maximumFractionDigits: 6 })}</td>;
  if (typeof value === "boolean") return <td>{value ? "true" : "false"}</td>;
  if (typeof value === "object") return <td>{JSON.stringify(value)}</td>;
  const s = String(value);
  return <td title={s.length > 40 ? s : undefined}>{s}</td>;
}

/** Compact monospace data grid with a sticky header; NULL renders muted. */
export default function DataGrid({ columns, rows, maxHeight = 420 }: DataGridProps) {
  return (
    <div className="grid" style={{ maxHeight }} tabIndex={0} role="region" aria-label="Data preview">
      <table className="grid__table">
        <thead>
          <tr>
            <th className="grid__rownum" scope="col"><span className="visually-hidden">Row</span></th>
            {columns.map((c, i) => (
              <th key={`${c}-${i}`} scope="col">{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td className="grid__empty" colSpan={columns.length + 1}>No rows</td>
            </tr>
          ) : (
            rows.map((r, i) => (
              <tr key={i}>
                <td className="grid__rownum">{i + 1}</td>
                {columns.map((_, j) => (
                  <Cell key={j} value={r[j]} />
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
