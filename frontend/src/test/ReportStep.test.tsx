import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { ProjectDetail } from "../api/types";
import ReportStep from "../steps/ReportStep";
import { mockFetch, renderAt } from "./utils";

const project: ProjectDetail = {
  id: 7, name: "Acme", description: "", updated_at: "2026-12-17T10:00:00", created_at: "2026-12-17T10:00:00",
  source: null, destination: null,
};

function base() {
  return {
    "GET /api/projects/7/status": { body: {} },
    "GET /api/settings": { body: { ai_enabled: false, model: null } },
    "GET /api/projects/7/report/notes": { body: { executive_summary: "Hello", risks: "" } },
    "GET /api/projects/7/report/preview": () => ({ body: "<html><body>PREVIEW</body></html>" }),
  } as Parameters<typeof mockFetch>[0];
}

describe("ReportStep", () => {
  it("renders a sandboxed preview, a disabled AI button and a download link", async () => {
    mockFetch(base());
    renderAt(<ReportStep project={project} />);
    const frame = await screen.findByTitle("Report preview");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame.getAttribute("srcdoc")).toContain("PREVIEW");
    const ai = screen.getByRole("button", { name: /Draft with AI/ });
    expect(ai).toBeDisabled();
    expect(ai).toHaveAttribute("title", "AI drafting is coming in a later release");
    expect(screen.getByRole("link", { name: /Download HTML/ })).toHaveAttribute("href", "/api/projects/7/report.html");
  });

  it("saves notes with PUT and refreshes the preview", async () => {
    let stored: unknown = { executive_summary: "Hello", risks: "" };
    const calls = mockFetch({
      ...base(),
      "GET /api/projects/7/report/notes": () => ({ body: stored }),
      "PUT /api/projects/7/report/notes": ({ body }) => { stored = body; return { body }; },
    });
    renderAt(<ReportStep project={project} />);
    const summary = await screen.findByLabelText("Executive summary");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(summary, " world");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await screen.findByText("Saved");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ executive_summary: "Hello world", risks: "" });
    expect(calls.filter((c) => c.path === "/api/projects/7/report/preview").length).toBeGreaterThan(1);
  });
});
