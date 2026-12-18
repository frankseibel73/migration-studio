import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { ProjectDetail } from "../api/types";
import CleanupStep from "../steps/CleanupStep";
import { mockFetch, renderAt } from "./utils";

const conn = { server: "mssql", port: 1433, database_name: "MeridianERP", username: "sa", trust_cert: true, has_password: true };
const project: ProjectDetail = {
  id: 7, name: "Acme", description: "", updated_at: "2026-12-17T10:00:00", created_at: "2026-12-17T10:00:00",
  source: null, destination: conn,
};

describe("CleanupStep", () => {
  it("keeps Drop disabled until the database name is typed exactly, then shows the result with the kept reason", async () => {
    const calls = mockFetch({
      "GET /api/projects/7/status": { body: {} },
      "POST /api/projects/7/cleanup": {
        body: { truncated: [], dropped: ["stg_customers", "lookup_map"], schema_dropped: false, schema_kept_reason: "Other projects still have staging tables in etl" },
      },
    });
    renderAt(<CleanupStep project={project} />);
    await userEvent.click(screen.getByRole("button", { name: "Drop the etl schema" }));
    const dialog = await screen.findByRole("dialog");
    const action = within(dialog).getByRole("button", { name: "Drop schema" });
    expect(action).toBeDisabled();
    const input = within(dialog).getByRole("textbox");
    await userEvent.type(input, "meridianerp");
    expect(action).toBeDisabled();
    await userEvent.clear(input);
    await userEvent.type(input, "MeridianERP");
    expect(action).toBeEnabled();
    await userEvent.click(action);
    expect(await screen.findByText(/Other projects still have staging tables/)).toBeInTheDocument();
    expect(screen.getByText("stg_customers")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ mode: "drop", confirm: "MeridianERP" });
  });

  it("shows a 409 inline when there is no destination", async () => {
    mockFetch({
      "GET /api/projects/7/status": { body: {} },
      "POST /api/projects/7/cleanup": { status: 409, body: { detail: "no destination connection configured for this project" } },
    });
    renderAt(<CleanupStep project={project} />);
    await userEvent.click(screen.getByRole("button", { name: "Clear staging data" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByRole("textbox"), "MeridianERP");
    await userEvent.click(within(dialog).getByRole("button", { name: "Clear staging" }));
    expect(await screen.findByText(/no destination connection configured/)).toBeInTheDocument();
  });

  it("disables both options without a destination", () => {
    mockFetch({});
    renderAt(<CleanupStep project={{ ...project, destination: null }} />);
    expect(screen.getByRole("button", { name: "Clear staging data" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Drop the etl schema" })).toBeDisabled();
  });
});
