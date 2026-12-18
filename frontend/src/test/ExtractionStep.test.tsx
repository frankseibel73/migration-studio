import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ProjectDetail } from "../api/types";
import ExtractionStep from "../steps/ExtractionStep";
import { mockFetch, renderAt } from "./utils";

// Monaco cannot run in jsdom; swap the editor for a plain textarea.
vi.mock("../components/SqlEditor", () => ({
  default: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <textarea aria-label="SQL editor" value={value} onChange={(e) => onChange(e.target.value)} />
  ),
}));

const project: ProjectDetail = {
  id: 7, name: "Acme", description: "", updated_at: "2026-12-17T10:00:00", created_at: "2026-12-17T10:00:00",
  source: null, destination: null,
};
const entity = {
  id: 3, project_id: 7, name: "Customers", run_order: 1, source_kind: "sql", csv_file_id: null,
  extract_sql: "SELECT * FROM dbo.CUSTMAST", load_sql: null, staging_table: "stg_customers", target_table: "dbo.Customer",
};
const failedRun = {
  id: 11, project_id: 7, entity_id: 3, phase: "extract", status: "failed", started_at: "2026-12-17T10:00:00",
  ended_at: "2026-12-17T10:00:01", rows_staged: null, rows_loaded: null, rows_rejected: null,
  error_text: "Invalid object name 'dbo.CUSTMAST'.",
};

function routes() {
  return {
    "GET /api/projects/7/entities": { body: [entity] },
    "GET /api/projects/7/csv": { body: [{ id: 5, original_name: "stock.csv", columns: ["a"], row_count: 4, encoding: "utf-8", delimiter: "," }] },
    "GET /api/projects/7/destination/tables": { body: [{ schema: "dbo", name: "Customer", row_count: 0, columns: [] }] },
    "GET /api/projects/7/runs": { body: [] },
    "GET /api/projects/7/status": { body: {} },
    "GET /api/entities/3/staging/preview": { status: 404, body: { detail: "not extracted yet" } },
    "POST /api/entities/3/extract": { body: failedRun },
  };
}

describe("ExtractionStep", () => {
  it("shows a failed run with its error text and a failed badge", async () => {
    mockFetch(routes());
    renderAt(<ExtractionStep project={project} />);
    await userEvent.click(await screen.findByRole("button", { name: /Customers/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Run extract" }));
    const result = await screen.findByRole("region", { name: "Run result" });
    expect(within(result).getByText("Failed")).toBeInTheDocument();
    expect(result.querySelector(".run-badge--failed")).not.toBeNull();
    expect(within(result).getByText(/Invalid object name 'dbo.CUSTMAST'/)).toBeInTheDocument();
  });

  it("switching source kind to csv hides the SQL editor and shows the file picker", async () => {
    mockFetch(routes());
    renderAt(<ExtractionStep project={project} />);
    await userEvent.click(await screen.findByRole("button", { name: /Customers/ }));
    expect(await screen.findByLabelText("SQL editor")).toBeInTheDocument();
    expect(screen.queryByLabelText("CSV file")).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Source kind"), "csv");
    expect(screen.queryByLabelText("SQL editor")).not.toBeInTheDocument();
    expect(screen.getByLabelText("CSV file")).toBeInTheDocument();
  });
});
