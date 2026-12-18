import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import "./ConfirmDialog.css";

export interface ConfirmDialogProps {
  title: string;
  body: ReactNode;
  /** The user must type exactly this before the action button enables. */
  confirmText: string;
  actionLabel: string;
  onConfirm(): void | Promise<unknown>;
  onCancel(): void;
  busy?: boolean;
  error?: string | null;
  /** "danger" (default) for destructive actions. */
  tone?: "danger" | "primary";
}

/** Typed-confirmation modal used for every destructive action (delete, cleanup, reset). */
export default function ConfirmDialog({
  title, body, confirmText, actionLabel, onConfirm, onCancel, busy = false, error, tone = "danger",
}: ConfirmDialogProps) {
  const [typed, setTyped] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const inputId = useId();
  const matches = typed === confirmText;

  // Remember the trigger before moving focus into the dialog; give focus back on close.
  useEffect(() => {
    const prev = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    inputRef.current?.focus();
    return () => {
      if (prev && prev.isConnected) prev.focus();
    };
  }, []);

  // Escape cancels; Tab / Shift+Tab cycle within the dialog (it is aria-modal).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (!busy) onCancel();
        return;
      }
      if (e.key !== "Tab" || !dialogRef.current) return;
      const focusables = Array.from(
        dialogRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        ),
      );
      if (focusables.length === 0) {
        e.preventDefault();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      const inside = active instanceof Node && dialogRef.current.contains(active);
      if (e.shiftKey && (active === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()}>
      <div ref={dialogRef} className="dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (matches && !busy) void onConfirm();
          }}
        >
          <h2 id={titleId} className="dialog__title">{title}</h2>
          <div className="dialog__body">{body}</div>
          <label className="field dialog__field" htmlFor={inputId}>
            <span className="field__label">
              Type <strong className="dialog__phrase">{confirmText}</strong> to confirm
            </span>
            <input
              id={inputId}
              ref={inputRef}
              className="input mono"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              disabled={busy}
            />
          </label>
          {error && <p className="notice notice--error dialog__error" role="alert">{error}</p>}
          <div className="dialog__actions">
            <button type="button" className="btn btn--ghost" onClick={onCancel} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className={`btn btn--${tone}`} disabled={!matches || busy}>
              {busy ? "Working…" : actionLabel}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
