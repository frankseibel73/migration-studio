import Icon from "./Icon";
import "./RunBadge.css";

const LABEL: Record<string, string> = { running: "Running", succeeded: "Succeeded", failed: "Failed" };

/** Status pill for an extract/load run: glyph + word, colour is secondary. */
export default function RunBadge({ status }: { status: string | null | undefined }) {
  const s = status ?? "none";
  const label = LABEL[s] ?? (status ? status : "Not run");
  return (
    <span className={`run-badge run-badge--${s}`}>
      {s === "succeeded" && <Icon name="check" size={12} />}
      {s === "failed" && <Icon name="x" size={12} />}
      {s === "running" && <Icon name="spinner" size={12} className="run-badge__spin" />}
      {s !== "succeeded" && s !== "failed" && s !== "running" && <Icon name="ring" size={12} />}
      {label}
    </span>
  );
}
