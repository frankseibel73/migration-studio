import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ProjectDetail } from "../api/types";
import LoadStep from "../steps/LoadStep";
import { mockFetch, renderAt } from "./utils";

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
  id: 3, project_id: 7, name: "Orders", run_order: 1, source_kind: "sql", csv_file_id: null,
  extract_sql: "SELECT 1", load_sql: null, staging_table: "stg_orders", target_table: "dbo.Orders",
};
const okRun = {
  id: 31, project_id: 7, entity_id: 3, phase: "load", status: "succeeded", started_at: "2026-12-17T10:00:00",
  ended_at: "2026-12-17T10:00:01", rows_staged: 10, rows_loaded: 8, rows_rejected: 2, error_text: null,
};
const mapping = {
  id: 1, entity_id: 3, position: 0, target_table: "dbo.Orders", target_column: "StatusId", kind: "column",
  source_expression: "st", lookup_type_id: null, status: "accepted", origin: "manual", confidence: null, rationale: null,
};

function routes(extra: Record<string, unknown> = {}) {
  return {
    "GET /api/projects/7/entities": { body: [entity] },
    "GET /api/projects/7/lookups": { body: [{ id: 2, project_id: 7, name: "Order status", source_query: "", target_table: "", target_key_column: "", target_display_column: "", unmapped_count: 4, value_count: 6 }] },
    "GET /api/projects/7/runs": { body: [] },
    "GET /api/projects/7/status": { body: {} },
    "GET /api/projects/7/validation": { body: [{ entity_id: 3, entity: "Orders", source_rows: 10, staged: 10, loaded: 8, rejected: 2, last_extract: null, last_load: null, balanced: true }] },
    "GET /api/entities/3/mappings": { body: [mapping] },
    ...extra,
  } as Parameters<typeof mockFetch>[0];
}

describe("LoadStep", () => {
  it("shows the unmapped banner on 409 and Load anyway re-calls with allow_unmapped=true", async () => {
    const calls = mockFetch(routes({
      "POST /api/projects/7/load": { status: 409, body: { detail: "4 lookup values are unmapped", unmapped_count: 4, unrefreshed_types: [] } },
      "POST /api/projects/7/load?allow_unmapped=true": { body: [okRun] },
    }));
    renderAt(<LoadStep project={project} />);
    await userEvent.click(await screen.findByRole("button", { name: "Run all" }));
    expect(await screen.findByText(/4 lookup values are unmapped — those rows will be rejected/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Load anyway" }));
    expect(await screen.findByText("Succeeded")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.path === "/api/projects/7/load?allow_unmapped=true")).toBe(true);
    expect(screen.queryByText(/those rows will be rejected/)).not.toBeInTheDocument();
  });

  it("blocks with a refresh banner (no Load anyway) when lookup types were never refreshed", async () => {
    const calls = mockFetch(routes({
      "POST /api/projects/7/load": {
        status: 409,
        body: { detail: "lookup values haven't been collected", unmapped_count: 0, unrefreshed_types: ["OrderStatus", "Warehouse"] },
      },
    }));
    renderAt(<LoadStep project={project} />, { path: "/", route: "/" });
    await userEvent.click(await screen.findByRole("button", { name: "Run all" }));
    expect(await screen.findByText(
      "Lookup values haven't been collected for: OrderStatus, Warehouse — refresh them on the Lookups step",
    )).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Lookups" })).toHaveAttribute("href", "/projects/7/lookups");
    expect(screen.queryByRole("button", { name: "Load anyway" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.path.includes("allow_unmapped"))).toBe(false);
  });

  it("surfaces a 422 against the offending mapping row", async () => {
    mockFetch(routes({
      "PUT /api/entities/3/mappings": { status: 422, body: { detail: "lookup mapping needs a lookup type", index: 0 } },
    }));
    renderAt(<LoadStep project={project} />);
    const kind = await screen.findByLabelText("Kind for StatusId");
    await userEvent.selectOptions(kind, "lookup");
    await userEvent.click(screen.getByRole("button", { name: "Save mapping" }));
    const msg = await screen.findByText("lookup mapping needs a lookup type");
    expect(msg.closest("tr")).not.toBeNull();
    expect(within(msg.closest("tr") as HTMLElement).getByLabelText("Kind for StatusId")).toBeInTheDocument();
  });
});

describe("MappingGrid", () => {
  it("shows Accept/Reject only for suggested rows and clears source when set to unmapped", async () => {
    const { default: MappingGrid } = await import("../components/MappingGrid");
    const onChange = vi.fn();
    const rows = [
      { target_table: "dbo.Orders", target_column: "A", kind: "column" as const, source_expression: "x", status: "accepted" as const },
      { target_table: "dbo.Orders", target_column: "B", kind: "column" as const, source_expression: "y", status: "suggested" as const },
    ];
    renderAt(<MappingGrid rows={rows} lookupTypes={[]} onChange={onChange} />);
    expect(screen.queryByLabelText("Accept A")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Accept B")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Kind for A"), "unmapped");
    expect(onChange.mock.calls[0][0][0]).toMatchObject({ kind: "unmapped", source_expression: null });
  });
});
