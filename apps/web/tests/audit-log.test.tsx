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
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/admin/audit" }));

type Entry = AuditPage["items"][number];
const entry = (id: string, actor: string, action: string, extra: Partial<Entry> = {}): Entry =>
  ({
    id: `0000000${id}-aaaa-bbbb-cccc-dddddddddddd`,
    ts: `2026-12-0${id}T10:00:00Z`,
    actor_kind: "user",
    actor_id: actor,
    action,
    target_type: "work_item",
    target_id: `wi-${id}`,
    payload: {},
    ...extra,
  }) as Entry;
const meta = (next: string | null) => ({ has_more: next !== null, next_cursor: next });

function show(person?: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuditLog person={person} />
    </QueryClientProvider>,
  );
}

/** The audit log is a list (OR-1204A-admin-audit, ADR 0265): server filters and pages, a search, no gesture. */
describe("the audit log", () => {
  beforeEach(() => {
    vi.mocked(api.audit).mockReset();
    push.mockReset();
  });

  it("keeps what names one person when a member's page links it, and says how to see the rest", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "u2", "member.invite")], meta: meta(null) });
    show("u2");
    const note = await screen.findByTestId("audit-person");
    expect(within(note).getByRole("link", { name: "Their page" })).toHaveAttribute("href", "/admin/members/u2");
    expect(within(note).getByRole("link", { name: "Show the whole log" })).toHaveAttribute("href", "/admin/audit");
    await waitFor(() => expect(api.audit).toHaveBeenCalledWith(expect.objectContaining({ person: "u2" })));
    // The file is what the list shows: narrowed to the same person.
    expect(screen.getByRole("link", { name: /export/i }).getAttribute("href")).toContain("person=u2");
  });

  it("pages through the server's entries, and has no tick nor Create", async () => {
    vi.mocked(api.audit).mockImplementation(async (params = {}) =>
      params.cursor
        ? { items: [entry("3", "carol@acme.example", "project.delete")], meta: meta(null) }
        : { items: [entry("1", "alice@acme.example", "member.invite"), entry("2", "bob@acme.example", "token.revoke")], meta: meta("c1") },
    );
    show();
    expect(await screen.findByText("alice@acme.example")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("link", { name: /create/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(screen.getByText("carol@acme.example")).toBeInTheDocument());
    expect(api.audit).toHaveBeenLastCalledWith({
      actor: "",
      target_type: "",
      action: "",
      since: "",
      until: "",
      q: "",
      cursor: "c1",
      limit: 50,
    });
  });

  it("filters on the server by actor and target type", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "alice@acme.example", "member.invite")], meta: meta(null) });
    show();
    await screen.findByText("alice@acme.example");
    fireEvent.change(screen.getByPlaceholderText("Actor (e-mail, agent)"), { target: { value: " alice " } });
    fireEvent.change(screen.getByPlaceholderText("Target type (work_item, user…)"), { target: { value: "user" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    await waitFor(() =>
      expect(api.audit).toHaveBeenLastCalledWith({
        actor: "alice",
        target_type: "user",
        action: "",
        since: "",
        until: "",
        q: "",
        cursor: undefined,
        limit: 50,
      }),
    );
  });

  it("shows the trace id, a human label and the outcome, and opens the entry on a click without a copy", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const first = entry("1", "u-1", "org.connector.revoke", {
      actor_name: "Alice Martin",
      actor_email: "alice@acme.example",
      payload: { ok: false, name: "jira" },
    });
    vi.mocked(api.audit).mockResolvedValue({ items: [first], meta: meta(null) });
    show();
    expect(await screen.findByText("00000001")).toBeInTheDocument();
    expect(screen.getByText("Alice Martin")).toBeInTheDocument();
    expect(screen.getByText("Connectors · Revoke")).toBeInTheDocument();
    expect(screen.getByText("org.connector.revoke")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "00000001" })).toHaveAttribute("href", `/admin/audit/${first.id}`);

    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith(first.id);
    expect(push).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText("Alice Martin"));
    expect(push).toHaveBeenCalledWith(`/admin/audit/${first.id}`);
  });

  it("falls back to the e-mail, then the id, for an actor without a name", async () => {
    vi.mocked(api.audit).mockResolvedValue({
      items: [entry("1", "u-1", "x.y", { actor_email: "bob@acme.example" }), entry("2", "u-2", "x.y")],
      meta: meta(null),
    });
    show();
    expect(await screen.findByText("bob@acme.example")).toBeInTheDocument();
    expect(screen.getByText("u-2")).toBeInTheDocument();
  });

  it("shows the organisation only when the loaded rows span several", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "u", "a.b", { org: "acme" })], meta: meta(null) });
    const { unmount } = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuditLog />
      </QueryClientProvider>,
    );
    await screen.findByText("00000001");
    expect(screen.queryByRole("columnheader", { name: /Organisation/ })).toBeNull();
    unmount();
    vi.mocked(api.audit).mockResolvedValue({
      items: [entry("1", "u", "a.b", { org: "acme" }), entry("2", "u", "a.b", { org: "globex" })],
      meta: meta(null),
    });
    show();
    expect(await screen.findByRole("columnheader", { name: /Organisation/ })).toBeInTheDocument();
  });

  it("filters by action family and by dates, sent as the day's bounds", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "u", "a.b")], meta: meta(null) });
    show();
    await screen.findByText("00000001");
    fireEvent.change(screen.getByLabelText("Action family"), { target: { value: "org.connector" } });
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-12-01" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-12-02" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    await waitFor(() => expect(api.audit).toHaveBeenLastCalledWith(expect.objectContaining({ action: "org.connector" })));
    const sent = vi.mocked(api.audit).mock.calls.at(-1)?.[0];
    expect(sent?.since).toBe(new Date("2026-12-01T00:00:00").toISOString());
    expect(sent?.until).toBe(new Date("2026-12-02T23:59:59.999").toISOString());
  });

  it("asks the server for the searched words once two are typed, and says how far back it looked", async () => {
    vi.mocked(api.audit).mockImplementation(async (params = {}) => ({
      items: [entry("1", "u", "a.b")],
      meta: meta(null),
      search_since: params.q ? "2026-09-24T00:00:00Z" : null,
    }));
    show();
    await screen.findByText("00000001");
    const box = screen.getByRole("searchbox", { name: "Search the log" });
    fireEvent.change(box, { target: { value: "j" } });
    fireEvent.change(box, { target: { value: " jira " } });
    await waitFor(() => expect(api.audit).toHaveBeenLastCalledWith(expect.objectContaining({ q: "jira" })));
    expect(vi.mocked(api.audit).mock.calls.map(([params]) => params?.q)).toEqual(["", "jira"]);
    expect(await screen.findByText(/Searching since/)).toBeInTheDocument();
    expect(box).toHaveValue(" jira ");
  });

  it("downloads the server's file of what the filters show", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "u", "a.b")], meta: meta(null) });
    show();
    await screen.findByText("00000001");
    const link = () => screen.getByRole("link", { name: "Export (CSV)" });
    expect(link()).toHaveAttribute("href", "/api/v1/audit/export?format=csv");
    fireEvent.change(screen.getByLabelText("Action family"), { target: { value: "org.connector" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "jira" } });
    await waitFor(() =>
      expect(link()).toHaveAttribute("href", "/api/v1/audit/export?action=org.connector&q=jira&format=csv"),
    );
    expect(screen.getByText(/At most 100,000 entries/)).toBeInTheDocument();
  });

  it("names the platform on an entry of no organisation", async () => {
    vi.mocked(api.audit).mockResolvedValue({ items: [entry("1", "u", "auth.login")], meta: meta(null) });
    show();
    expect(await screen.findByRole("columnheader", { name: /Organisation/ })).toBeInTheDocument();
    expect(screen.getByText("Platform")).toBeInTheDocument();
  });

  it("says a member for somebody else's personal gesture, never an id", async () => {
    vi.mocked(api.audit).mockResolvedValue({
      items: [entry("1", null as unknown as string, "conversation.create", { actor_withheld: true })],
      meta: meta(null),
    });
    show();
    expect(await screen.findByText("A member")).toBeInTheDocument();
  });
});
