import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import ProjectWorkspace from "../pages/ProjectWorkspace";
import Settings, { AI_OFF_COPY } from "../pages/Settings";
import { mockFetch, renderAt } from "./utils";

const project = { id: 7, name: "Acme", description: "", updated_at: "2026-12-17T10:00:00",
  created_at: "2026-12-17T10:00:00", source: null, destination: null };
const status = { source: "done", extraction: "warning", lookups: "todo", load: "todo", report: "todo", cleanup: "todo" };

describe("ProjectWorkspace", () => {
  it("renders the stepper from /status and the active step, and switches steps", async () => {
    mockFetch({ "GET /api/projects/7": { body: project }, "GET /api/projects/7/status": { body: status } });
    renderAt(<ProjectWorkspace />, { path: "/projects/:id/:step", route: "/projects/7/source" });
    expect(await screen.findByRole("heading", { name: "Source" })).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^extraction/i }).getAttribute("aria-label")).toMatch(/needs attention/));
    await userEvent.click(screen.getByRole("button", { name: /^lookups/i }));
    expect(screen.getByTestId("location")).toHaveTextContent("/projects/7/lookups");
    expect(await screen.findByRole("heading", { name: "Lookups" })).toBeInTheDocument();
  });

  it("redirects an unknown step to source", async () => {
    mockFetch({ "GET /api/projects/7": { body: project }, "GET /api/projects/7/status": { body: status } });
    renderAt(<ProjectWorkspace />, { path: "/projects/:id/:step", route: "/projects/7/bogus" });
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/projects/7/source"));
  });
});

describe("Settings", () => {
  it("shows AI off copy and resets demo databases behind RESET", async () => {
    const calls = mockFetch({
      "GET /api/settings": { body: { ai_enabled: false, model: null } },
      "POST /api/demo/reset": { body: { status: "reset", databases: ["TridentERP", "MeridianERP"] } },
    });
    renderAt(<Settings />, { path: "/settings", route: "/settings" });
    expect(await screen.findByText(AI_OFF_COPY)).toBeInTheDocument();
    expect(AI_OFF_COPY).toBe("AI assistance is coming in a later release.");
    await userEvent.click(screen.getByRole("button", { name: "Reset demo databases" }));
    const action = screen.getByRole("button", { name: "Reset databases" });
    expect(action).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: /type/i }), "RESET");
    await userEvent.click(action);
    expect(await screen.findByRole("status")).toHaveTextContent("TridentERP, MeridianERP");
    expect(calls.find((c) => c.path === "/api/demo/reset")?.body).toEqual({ confirm: "RESET" });
  });
});
