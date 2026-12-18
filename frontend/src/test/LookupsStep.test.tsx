import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ProjectDetail } from "../api/types";
import LookupsStep from "../steps/LookupsStep";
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
const lookup = {
  id: 2, project_id: 7, name: "Order status", source_query: "SELECT DISTINCT st FROM stg_orders",
  target_table: "dbo.OrderStatus", target_key_column: "Id", target_display_column: "Name", unmapped_count: 1, value_count: 2,
};
const col = (name: string) => ({ name, data_type: "int", max_length: null, nullable: false });
const values = [
  { id: 21, lookup_type_id: 2, source_value: "H", target_key: null, target_display: null, status: "unmapped", origin: "manual", confidence: null, rationale: null },
  { id: 22, lookup_type_id: 2, source_value: "S", target_key: "3", target_display: "Shipped", status: "mapped", origin: "sample", confidence: null, rationale: null },
];

function routes() {
  return {
    "GET /api/projects/7/lookups": { body: [lookup] },
    "GET /api/projects/7/destination/tables": { body: [{ schema: "dbo", name: "OrderStatus", row_count: 0, columns: [col("Id"), col("Name")] }] },
    "GET /api/projects/7/status": { body: {} },
    "GET /api/lookups/2/values": { body: values },
    "GET /api/lookups/2/targets": { body: [{ key: "1", display: "Open" }, { key: "3", display: "Shipped" }] },
    "PUT /api/lookup-values/21": { body: { ...values[0], target_key: "1", target_display: "Open", status: "mapped" } },
  };
}

describe("LookupsStep", () => {
  it("shows the unmapped count in text and the Unmapped filter hides mapped rows", async () => {
    mockFetch(routes());
    renderAt(<LookupsStep project={project} />);
    const nav = await screen.findByRole("navigation", { name: "Lookup types" });
    expect(await within(nav).findByText("1 unmapped")).toBeInTheDocument();
    await screen.findByText("S");
    expect(screen.getByText("H")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Filter values"), "unmapped");
    expect(screen.queryByText("S")).not.toBeInTheDocument();
    expect(screen.getByText("H")).toBeInTheDocument();
  });

  it("choosing a target PUTs the value as mapped immediately", async () => {
    const calls = mockFetch(routes());
    renderAt(<LookupsStep project={project} />);
    const select = await screen.findByLabelText("Target for H");
    await within(select).findByRole("option", { name: /Open/ });
    await userEvent.selectOptions(select, "1");
    await vi.waitFor(() => {
      const put = calls.find((c) => c.method === "PUT" && c.path === "/api/lookup-values/21");
      expect(put?.body).toEqual({ target_key: "1", status: "mapped" });
    });
  });

  it("Refresh all POSTs once for the project and reports per-type results", async () => {
    const pending = { ...lookup, id: 4, name: "Warehouse", unmapped_count: 0, value_count: 0 };
    const calls = mockFetch({
      ...routes(),
      "GET /api/projects/7/lookups": { body: [lookup, pending] },
      "POST /api/projects/7/lookups/refresh": {
        body: [
          { lookup_type_id: 2, name: "Order status", ok: true, added: 2, total: 5, error: null },
          { lookup_type_id: 4, name: "Warehouse", ok: false, added: 0, total: 0, error: "Invalid object name" },
        ],
      },
    });
    renderAt(<LookupsStep project={project} />);
    const nav = await screen.findByRole("navigation", { name: "Lookup types" });
    expect(await within(nav).findByText("not refreshed")).toBeInTheDocument();
    expect(screen.getByText("1 not refreshed, 1 unmapped")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Refresh all" }));
    const status = await screen.findByText(/Refreshed 1 of 2 lookup types, 2 new values/);
    expect(status).toHaveTextContent("Warehouse: Invalid object name");
    expect(calls.filter((c) => c.method === "POST")).toEqual([
      { method: "POST", path: "/api/projects/7/lookups/refresh", body: undefined },
    ]);
  });
});
