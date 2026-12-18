import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { ProjectDetail } from "../api/types";
import { findCdnReferences } from "../lib/cdnGuard";
import ExtractionStep from "../steps/ExtractionStep";
import SourceStep from "../steps/SourceStep";
import { mockFetch, renderAt } from "./utils";

vi.mock("../components/SqlEditor", () => ({
  default: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <textarea aria-label="SQL editor" value={value} onChange={(e) => onChange(e.target.value)} />
  ),
}));

const conn = { server: "sql", port: 1433, database_name: "TridentERP", username: "sa", trust_cert: true, has_password: true };
const project: ProjectDetail = {
  id: 7, name: "Acme", description: "", updated_at: "", created_at: "",
  source: conn, destination: { ...conn, database_name: "MeridianERP" },
};
const ent = (id: number, name: string) => ({
  id, project_id: 7, name, run_order: id, source_kind: "sql", csv_file_id: null, extract_sql: "SELECT 1",
  load_sql: null, staging_table: `stg_${name}`, target_table: "",
});

describe("fix round 1", () => {
  it("cdn guard flags files that mention a CDN", () => {
    expect(findCdnReferences({ a: "ok", b: "x https://cdn.jsdelivr.net/y", c: "unpkg.com" })).toEqual(["b", "c"]);
  });

  it("prompts before switching entities with a dirty draft; cancel keeps the draft", async () => {
    mockFetch({
      "GET /api/projects/7/entities": { body: [ent(1, "Alpha"), ent(2, "Beta")] },
      "GET /api/projects/7/csv": { body: [] },
      "GET /api/projects/7/destination/tables": { body: [] },
      "GET /api/projects/7/runs": { body: [] },
      "GET /api/entities/1/staging/preview": { status: 404, body: { detail: "x" } },
      "GET /api/entities/2/staging/preview": { status: 404, body: { detail: "x" } },
    });
    renderAt(<ExtractionStep project={project} />);
    const name = await screen.findByLabelText("Name");
    await userEvent.type(name, "X");
    await userEvent.click(screen.getByRole("button", { name: /Beta/ }));
    const dlg = await screen.findByRole("dialog");
    expect(within(dlg).getByText("Discard unsaved changes?")).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
    expect(screen.getByLabelText("Name")).toHaveValue("AlphaX");
    await userEvent.click(screen.getByRole("button", { name: /Beta/ }));
    await userEvent.type(screen.getByRole("textbox", { name: /type/i }), "discard");
    await userEvent.click(screen.getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByDisplayValue("Beta")).toBeInTheDocument();
  });

  it("saving one connection keeps edits in the other and clears the password box", async () => {
    mockFetch({
      "GET /api/projects/7/source/tables": { body: [] },
      "GET /api/projects/7/csv": { body: [] },
      "PUT /api/projects/7/connections/source": { body: project },
    });
    renderAt(<SourceStep project={project} />);
    const src = screen.getByRole("form", { name: "Source database" });
    const dst = screen.getByRole("form", { name: "Destination database" });
    await userEvent.type(within(dst).getByLabelText("Server"), "-edited");
    await userEvent.type(within(src).getByLabelText("Password"), "secret");
    await userEvent.click(within(src).getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(within(src).getByLabelText("Password")).toHaveValue(""));
    expect(within(dst).getByLabelText("Server")).toHaveValue("sql-edited");
  });
});
