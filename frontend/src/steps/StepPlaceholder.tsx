import "./StepPlaceholder.css";

/** Temporary body for steps that later tasks implement. */
export default function StepPlaceholder({ title, summary }: { title: string; summary: string }) {
  return (
    <section className="step-placeholder">
      <h1>{title}</h1>
      <p className="step-placeholder__summary">{summary}</p>
      <p className="step-placeholder__note">Coming in a later task</p>
    </section>
  );
}
