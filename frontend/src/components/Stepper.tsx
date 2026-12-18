import type { StepStatus } from "../api/types";
import Icon from "./Icon";
import "./Stepper.css";

export interface StepItem {
  key: string;
  label: string;
  status: StepStatus;
}

export interface StepperProps {
  steps: StepItem[];
  active: string;
  onSelect(key: string): void;
}

const STATUS_TEXT: Record<StepStatus, string> = {
  done: "Done",
  warning: "Needs attention",
  todo: "Not started",
};

/** Vertical pipeline rail: numbered nodes, status glyph + word per step (never colour alone). */
export default function Stepper({ steps, active, onSelect }: StepperProps) {
  return (
    <nav className="stepper" aria-label="Migration steps">
      <ol className="stepper__list">
        {steps.map((s, i) => {
          const isActive = s.key === active;
          const ariaStatus = s.status === "warning" ? "needs attention" : s.status === "done" ? "complete" : "not started";
          return (
            <li key={s.key} className={`stepper__item stepper__item--${s.status}`}>
              <button
                type="button"
                className={`stepper__btn${isActive ? " is-active" : ""}`}
                aria-current={isActive ? "step" : undefined}
                aria-label={`${s.label}, step ${i + 1} of ${steps.length}, ${ariaStatus}`}
                onClick={() => onSelect(s.key)}
              >
                <span className="stepper__node" aria-hidden="true">
                  {s.status === "done" ? (
                    <Icon name="check" size={14} />
                  ) : s.status === "warning" ? (
                    <Icon name="alert" size={14} />
                  ) : (
                    <span className="stepper__num">{i + 1}</span>
                  )}
                </span>
                <span className="stepper__text">
                  <span className="stepper__label">{s.label}</span>
                  <span className="stepper__status">{STATUS_TEXT[s.status]}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
