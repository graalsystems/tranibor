// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuditLog } from "@/components/admin/audit-log";
import { api } from "@/lib/api";
import type { AuditPage } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, audit: vi.fn() } };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/admin/audit" }));

type Entry = AuditPage["items"][number];
const entry = (id: string, actor: string, action: string): Entry =>
  ({ id, ts: `2026-12-0${id}T10:00:00Z`, actor_kind: "user", actor_id: actor, action, target_type: "work_item", target_id: `wi-${id}` }) as Entry;
const meta = (next: string | null) => ({ has_more: next !== null, next_cursor: next });

function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuditLog />
    </QueryClientProvider>,
  );
}

const bodyRows = () => within(screen.getAllByRole("rowgroup")[1]!).getAllByRole("row");

/** The audit log is a list (OR-1204A-admin-audit, ADR 0265): server filters and pages, a search, no gesture. */
describe("the audit log", () => {
  beforeEach(() => vi.mocked(api.audit).mockReset());

  it("searches the loaded entries, pages through the server's, and has no tick nor Create", async () => {
    vi.mocked(api.audit).mockImplementation(async (params = {}) =>
      params.cursor
        ? { items: [entry("3", "carol@acme.example", "project.delete")], meta: meta(null) }
        : { items: [entry("1", "alice@acme.example", "member.invite"), entry("2", "bob@acme.example", "token.revoke")], meta: meta("c1") },
    );
    show();
    expect(await screen.findByText("alice@acme.example")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("link", { name: /create/i })).toBeNull();

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "revoke" } });
    expect(bodyRows()).toHaveLength(1);
    expect(screen.getByTestId("search-loaded-only")).toHaveTextContent("2 rows loaded");
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(screen.getByText("carol@acme.example")).toBeInTheDocument());
    expect(api.audit).toHaveBeenLastCalledWith({ actor: "", target_type: "", cursor: "c1", limit: 50 });
    expect(screen.getByRole("button", { name: /Export the 3 rows/ })).toBeEnabled();
  });

  it("filters on the server by actor and target type", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "alice@acme.example", "member.invite")], meta: meta(null) });
    show();
    await screen.findByText("alice@acme.example");
    fireEvent.change(screen.getByPlaceholderText("Actor (e-mail, agent)"), { target: { value: " alice " } });
    fireEvent.change(screen.getByPlaceholderText("Target type (work_item, user…)"), { target: { value: "user" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    await waitFor(() =>
      expect(api.audit).toHaveBeenLastCalledWith({ actor: "alice", target_type: "user", cursor: undefined, limit: 50 }),
    );
  });
});
