import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import ProjectList from "../pages/ProjectList";
import { mockFetch, renderAt } from "./utils";

const SAMPLE = "Trident to Meridian (sample)";
const projects = [
  { id: 3, name: SAMPLE, description: "Sample migration", updated_at: "2026-12-17T10:00:00" },
  { id: 5, name: "Acme rollout", description: "Pilot", updated_at: "2026-12-16T09:00:00" },
];
const conn = (db: string) => ({ server: "sqlserver", port: 1433, database_name: db, username: "sa",
  trust_cert: true, has_password: true });
const detail = (p: (typeof projects)[number], dest: string) => ({
  ...p, created_at: p.updated_at, source: conn("TridentERP"), destination: conn(dest) });

describe("ProjectList", () => {
  it("lists the projects", async () => {
    mockFetch({ "GET /api/projects": { body: projects } });
    renderAt(<ProjectList />);
    expect(await screen.findByText(SAMPLE)).toBeInTheDocument();
    expect(screen.getByText("Acme rollout")).toBeInTheDocument();
  });

  it("New sample project POSTs to /api/demo/sample-project and opens its source step", async () => {
    const calls = mockFetch({
      "GET /api/projects": { body: [] },
      "POST /api/demo/sample-project": { status: 201, body: { project_id: 42 } },
    });
    renderAt(<ProjectList />);
    await userEvent.click(await screen.findByRole("button", { name: /new sample project/i }));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/projects/42/source"));
    expect(calls.some((c) => c.method === "POST" && c.path === "/api/demo/sample-project")).toBe(true);
  });

  it("on 409 offers to replace the existing sample, deletes it, retries and navigates", async () => {
    const calls = mockFetch({
      "GET /api/projects": { body: projects },
      "GET /api/projects/3": { body: detail(projects[0], "MeridianERP") },
      "GET /api/projects/5": { body: detail(projects[1], "MeridianERP") },
      "DELETE /api/projects/3": { status: 204 },
      "POST /api/demo/sample-project": [
        { status: 409, body: { detail: "staging table owned by another project" } },
        { status: 201, body: { project_id: 9 } },
      ],
    });
    renderAt(<ProjectList />);
    await userEvent.click(await screen.findByRole("button", { name: /new sample project/i }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "A sample project already exists on this destination. Delete it and create a fresh one?");
    const action = screen.getByRole("button", { name: /delete and recreate/i });
    expect(action).toBeDisabled();
    expect(within(dialog).getByRole("listitem")).toHaveTextContent(SAMPLE);
    await userEvent.type(screen.getByRole("textbox", { name: /type/i }), "REPLACE");
    expect(action).toBeEnabled();
    await userEvent.click(action);
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/projects/9/source"));
    const del = calls.filter((c) => c.method === "DELETE");
    expect(del.map((c) => c.path)).toEqual(["/api/projects/3"]); // not the unrelated project 5
    const posts = calls.filter((c) => c.method === "POST" && c.path === "/api/demo/sample-project");
    expect(posts).toHaveLength(2);
    expect(calls.indexOf(del[0])).toBeLessThan(calls.indexOf(posts[1]));
  });

  it("delete asks for the project name before deleting", async () => {
    const calls = mockFetch({
      "GET /api/projects": { body: projects },
      "DELETE /api/projects/5": { status: 204 },
    });
    renderAt(<ProjectList />);
    await userEvent.click(await screen.findByRole("button", { name: /delete acme rollout/i }));
    const action = screen.getByRole("button", { name: /delete project/i });
    expect(action).toBeDisabled();
    await userEvent.type(screen.getByRole("textbox", { name: /type/i }), "Acme rollout");
    await userEvent.click(action);
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/projects/5")).toBe(true));
  });

  it("replace also matches legacy arrow-named samples and treats a DELETE 404 as already gone", async () => {
    const legacy = { id: 4, name: "Trident → Meridian (sample) 2", description: "", updated_at: "2026-12-15T09:00:00" };
    const both = [projects[0], legacy, projects[1]];
    const calls = mockFetch({
      "GET /api/projects": { body: both },
      "GET /api/projects/3": { body: detail(projects[0], "MeridianERP") },
      "GET /api/projects/4": { body: detail(legacy, "MeridianERP") },
      "DELETE /api/projects/3": { status: 404, body: { detail: "project not found" } },
      "DELETE /api/projects/4": { status: 204 },
      "POST /api/demo/sample-project": [
        { status: 409, body: { detail: "staging table owned by another project" } },
        { status: 201, body: { project_id: 11 } },
      ],
    });
    renderAt(<ProjectList />);
    await userEvent.click(await screen.findByRole("button", { name: /new sample project/i }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getAllByRole("listitem").map((li) => li.textContent)).toEqual([SAMPLE, legacy.name]);
    await userEvent.type(screen.getByRole("textbox", { name: /type/i }), "REPLACE");
    await userEvent.click(screen.getByRole("button", { name: /delete and recreate/i }));
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/projects/11/source"));
    expect(calls.filter((c) => c.method === "DELETE").map((c) => c.path)).toEqual(["/api/projects/3", "/api/projects/4"]);
  });
});
