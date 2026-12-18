import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import Stepper, { type StepItem } from "../components/Stepper";

const steps: StepItem[] = [
  { key: "source", label: "Source", status: "done" },
  { key: "extraction", label: "Extraction", status: "done" },
  { key: "lookups", label: "Lookups", status: "warning" },
  { key: "load", label: "Load", status: "todo" },
  { key: "report", label: "Report", status: "todo" },
  { key: "cleanup", label: "Cleanup", status: "todo" },
];

describe("Stepper", () => {
  it("renders the six steps in spec order", () => {
    render(<Stepper steps={steps} active="source" onSelect={() => {}} />);
    const nav = screen.getByRole("navigation", { name: /migration steps/i });
    const items = within(nav).getAllByRole("button");
    expect(items.map((b) => b.getAttribute("aria-label")!.split(",")[0])).toEqual([
      "Source", "Extraction", "Lookups", "Load", "Report", "Cleanup",
    ]);
  });

  it("labels a warning step as needing attention and done steps as complete", () => {
    render(<Stepper steps={steps} active="source" onSelect={() => {}} />);
    expect(screen.getByRole("button", { name: /lookups/i })).toHaveAttribute(
      "aria-label", expect.stringContaining("needs attention"));
    expect(screen.getByRole("button", { name: /^source/i }).getAttribute("aria-label")).toMatch(/complete/);
    expect(screen.getByRole("button", { name: /^load/i }).getAttribute("aria-label")).toMatch(/not started/);
  });

  it("marks the active step and calls onSelect with the key on click", async () => {
    const onSelect = vi.fn();
    render(<Stepper steps={steps} active="lookups" onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: /lookups/i })).toHaveAttribute("aria-current", "step");
    await userEvent.click(screen.getByRole("button", { name: /report/i }));
    expect(onSelect).toHaveBeenCalledWith("report");
  });
});
