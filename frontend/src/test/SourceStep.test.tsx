import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { ProjectDetail } from "../api/types";
import SourceStep from "../steps/SourceStep";
import { mockFetch, renderAt } from "./utils";

const conn = { server: "sql", port: 1433, database_name: "TridentERP", username: "sa", trust_cert: true, has_password: true };
const project: ProjectDetail = {
  id: 7, name: "Acme", description: "", updated_at: "2026-12-17T10:00:00", created_at: "2026-12-17T10:00:00",
  source: conn, destination: { ...conn, database_name: "MeridianERP" },
};

describe("SourceStep", () => {
  it("tests a connection with a blank password sent as null and shows the result inline", async () => {
    const calls = mockFetch({
      "GET /api/projects/7/source/tables": { body: [] },
      "GET /api/projects/7/csv": { body: [] },
      "PUT /api/projects/7/connections/source": { body: project },
      "POST /api/projects/7/connections/source/test": { body: { ok: true, message: "connected to TridentERP on sql" } },
    });
    renderAt(<SourceStep project={project} />);
    const form = screen.getByRole("form", { name: "Source database" });
    expect(within(form).getByText("Saved password")).toBeInTheDocument();
    await userEvent.click(within(form).getByRole("button", { name: "Test connection" }));
    expect(await within(form).findByText("connected to TridentERP on sql")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PUT")?.body).toMatchObject({ password: null });
  });

  it("shows the 409 from deleting a CSV file that is in use", async () => {
    mockFetch({
      "GET /api/projects/7/source/tables": { body: [] },
      "GET /api/projects/7/csv": { body: [{ id: 5, original_name: "stock.csv", columns: ["a"], row_count: 4, encoding: "utf-8", delimiter: ";" }] },
      "DELETE /api/csv/5": { status: 409, body: { detail: "csv file is used by an entity" } },
    });
    renderAt(<SourceStep project={project} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    await userEvent.type(screen.getByRole("textbox", { name: /type/i }), "stock.csv");
    await userEvent.click(screen.getByRole("button", { name: "Delete file" }));
    expect(await screen.findByText("csv file is used by an entity")).toBeInTheDocument();
  });
});
