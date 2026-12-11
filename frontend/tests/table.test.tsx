import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SWRConfig } from "swr";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ServerTable } from "@/components/table";
import { Risk } from "@/components/ui";

type R = { id: number; name: string };
const list = (rows: R[], meta = {}) => new Response(JSON.stringify({ data: rows, meta: { total: rows.length, pages: 1, data_origin: "synthetic", ...meta } }), { status: 200 });
let api: ReturnType<typeof vi.fn<(url: string) => Promise<Response>>>;
beforeEach(() => { api = vi.fn(); vi.stubGlobal("fetch", api); });
afterEach(() => vi.unstubAllGlobals());

const show = (params = {}) =>
  render(
    <SWRConfig value={{ provider: () => new Map() }}>
      <ServerTable<R> title="Things" path="/things" params={params} rowKey={(r) => r.id} search="Name" columns={[{ key: "n", label: "Name", sort: "name", cell: (r) => r.name }]} />
    </SWRConfig>,
  );

it("shows loading, then rows with their data source", async () => {
  api.mockResolvedValue(list([{ id: 1, name: "Alpha" }]));
  show();
  expect(screen.getByText("Loading")).toBeInTheDocument();
  expect(await screen.findByText("Alpha")).toBeInTheDocument();
  expect(screen.getByTestId("origin")).toHaveTextContent("Synthetic");
});

it("shows an empty state and names the filters the API did not use", async () => {
  api.mockResolvedValue(list([], { ignored_filters: ["supplier_id"] }));
  show();
  expect(await screen.findByText("Nothing matches these filters.")).toBeInTheDocument();
  expect(screen.getByText(/Not applied to this table: supplier id/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /Export CSV/ })).toBeDisabled();
});

it("shows the API's message on an error and can try again", async () => {
  api.mockResolvedValueOnce(new Response(JSON.stringify({ error: { code: "forbidden", message: "not for your role" }, request_id: "abc" }), { status: 403 }));
  api.mockResolvedValue(list([{ id: 1, name: "Alpha" }]));
  show();
  expect(await screen.findByRole("alert")).toHaveTextContent("not for your roleRequest abc");
  fireEvent.click(screen.getByRole("button", { name: /Try again/ }));
  expect(await screen.findByText("Alpha")).toBeInTheDocument();
});

it("sorts, searches and pages in the API, and goes back to page 1 when the list changes", async () => {
  api.mockImplementation(async () => list([{ id: 1, name: "Alpha" }], { total: 60, pages: 3 }));
  show({ market: "Europe" });
  await screen.findByText("Alpha");
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  await waitFor(() => expect(api.mock.lastCall![0]).toContain("page=2"));
  fireEvent.click(screen.getByRole("button", { name: "Name" }));
  await waitFor(() => expect(api.mock.lastCall![0]).toMatch(/market=Europe&sort=-name&page=1/));
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "be" } });
  await waitFor(() => expect(api.mock.lastCall![0]).toContain("q=be"));
});

it("names the risk in words, not only by colour", () => {
  render(<><Risk level="critical" /><Risk level="none" /></>);
  expect(screen.getByText("Critical")).toBeInTheDocument();
  expect(screen.getByText("No loss")).toBeInTheDocument();
});
