import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import McpCataloguePage from "@/app/connectors/mcp-servers/page";
import { openFirst, openOf } from "@/components/catalogue/mcp-requests";
import { LOCALE_KEY, setLocale } from "@/lib/i18n";
import { loadCatalogue } from "@/lib/i18n/core";
import type { McpCatalogue, McpCatalogueEntry, McpRequest } from "@/lib/types";
import file from "../src/mocks/mcp-catalogue.json";

const { push, ask, list, approve, refuse, state } = vi.hoisted(() => ({
  push: vi.fn(),
  ask: vi.fn(),
  list: vi.fn(),
  approve: vi.fn(),
  refuse: vi.fn(),
  // Who is looking: an installer or a plain member.
  state: { canDecide: false },
}));

vi.mock("next/navigation", () => ({ usePathname: () => "/connectors/mcp-servers", useSearchParams: () => new URLSearchParams(window.location.search), useRouter: () => ({ push }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      mcpCatalogue: vi.fn(async () => withRights()),
      orgConnectors: vi.fn(async () => ({ items: [], meta: { has_more: false, next_cursor: null } })),
      requestMcpServer: ask,
      mcpRequests: list,
      approveMcpRequest: approve,
      refuseMcpRequest: refuse,
    },
  };
});

function withRights(): McpCatalogue {
  const entries = (file.entries as unknown as McpCatalogueEntry[]).map((entry) => ({
    ...structuredClone(entry),
    can: { install: state.canDecide && entry.install !== "needs_hosting", configure_projects: [], enable_projects: [] },
    cannot_reason: state.canDecide ? null : "Only administrators install servers.",
    enablement: [],
  }));
  return { ...structuredClone(file), entries } as unknown as McpCatalogue;
}

const waiting: McpRequest = {
  id: "mr-1",
  entry_id: null,
  url: "https://mcp.pending.test/sse",
  title: "mcp.pending.test",
  status: "requested",
  reason: "our tickets",
  requested_by: "lea@acme.dev",
  requested_at: new Date().toISOString(),
};

function answer(items: McpRequest[]) {
  list.mockResolvedValue({ items, meta: { has_more: false, next_cursor: null }, can_decide: state.canDecide });
}

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <McpCataloguePage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  for (const fn of [push, ask, list, approve, refuse]) fn.mockReset();
  state.canDecide = false;
  answer([]);
});
afterEach(cleanup);

describe("the requests' pure parts", () => {
  it("puts the waiting requests first, newest first", () => {
    const old = { ...waiting, id: "a", requested_at: "2026-01-01T00:00:00Z" };
    const fresh = { ...waiting, id: "b", requested_at: "2026-02-01T00:00:00Z" };
    const done = { ...waiting, id: "c", status: "approved" as const, requested_at: "2026-03-01T00:00:00Z" };
    expect(openFirst([done, old, fresh]).map((r) => r.id)).toEqual(["b", "a", "c"]);
    expect(openOf([done, old]).map((r) => r.id)).toEqual(["a"]);
  });
});

describe("a member asks for a server", () => {
  it("sees Request on a card's drawer, and sends it", async () => {
    ask.mockResolvedValue({ ...waiting, id: "mr-9", entry_id: "notion", title: "Notion" });
    page();
    fireEvent.click(await screen.findByTestId("open-notion"));
    const drawer = screen.getByRole("dialog");
    fireEvent.click(await within(drawer).findByRole("button", { name: "Request" }));
    fireEvent.change(screen.getByLabelText("Why you need it (optional)"), { target: { value: "for the wiki" } });
    fireEvent.click(screen.getByRole("button", { name: "Send the request" }));
    await waitFor(() => expect(ask).toHaveBeenCalledWith("acme", { entry_id: "notion", reason: "for the wiki" }));
    expect(await screen.findByTestId("request-sent")).toBeTruthy();
  });

  it("asks for an address the library does not list", async () => {
    ask.mockResolvedValue({ ...waiting, id: "mr-9" });
    page();
    fireEvent.click(await screen.findByRole("button", { name: "Request a server" }));
    const send = screen.getByRole("button", { name: "Send the request" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByPlaceholderText("https://mcp.example.com/mcp"), {
      target: { value: "https://mcp.pending.test/sse" },
    });
    fireEvent.click(send);
    await waitFor(() => expect(ask).toHaveBeenCalledWith("acme", { url: "https://mcp.pending.test/sse", reason: "" }));
  });

  it("sees a server already asked for as Requested, and cannot ask twice", async () => {
    answer([{ ...waiting, entry_id: "notion", url: null, title: "Notion" }]);
    page();
    fireEvent.click(await screen.findByTestId("open-notion"));
    const button = (await within(screen.getByRole("dialog")).findByRole("button", { name: "Requested" })) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
  });

  it("shows the Requests (n) tab with the member's own asks, and no Approve", async () => {
    answer([waiting]);
    page();
    fireEvent.click(await screen.findByRole("tab", { name: "Requests (1)" }));
    expect(await screen.findByTestId("mcp-request-mr-1")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });
});

describe("an installer answers", () => {
  beforeEach(() => {
    state.canDecide = true;
    answer([waiting]);
  });

  it("does not see Request, and refuses from the tab", async () => {
    refuse.mockResolvedValue({ ...waiting, status: "refused" });
    page();
    expect(screen.queryByRole("button", { name: "Request a server" })).toBeNull();
    fireEvent.click(await screen.findByRole("tab", { name: "Requests (1)" }));
    fireEvent.click(await screen.findByRole("button", { name: "Refuse" }));
    await waitFor(() => expect(refuse).toHaveBeenCalledWith("acme", "mr-1"));
  });

  it("approves an address: the install drawer opens, nothing is decided yet", async () => {
    page();
    fireEvent.click(await screen.findByRole("tab", { name: "Requests (1)" }));
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
    expect(approve).not.toHaveBeenCalled();
  });

  it("says so when the asked-for server left the library", async () => {
    answer([{ ...waiting, entry_id: "no-such-server", url: null }]);
    page();
    fireEvent.click(await screen.findByRole("tab", { name: "Requests (1)" }));
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/no longer in the library/)).toBeTruthy();
  });
});

describe("in French", () => {
  it("translates the tab and the button", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    setLocale("fr");
    await loadCatalogue("fr");
    answer([waiting]);
    page();
    expect(await screen.findByRole("button", { name: /Demander un serveur/ })).toBeTruthy();
    expect(await screen.findByRole("tab", { name: /Demandes \(1\)/ })).toBeTruthy();
    setLocale("en");
    window.localStorage.removeItem(LOCALE_KEY);
  });
});
