import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { InboxView } from "@/components/inbox-view";
import { api } from "@/lib/api";
import type { McpRequest } from "@/lib/types";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      workItems: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      orgActions: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      budgetAlerts: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      orgEgress: vi.fn().mockResolvedValue({ mode: "enforce", ceiling: {}, rules: [], requests: [], can_decide: false }),
      mcpRequests: vi.fn(),
      refuseMcpRequest: vi.fn().mockResolvedValue({}),
    },
  };
});

const ask = (over: Partial<McpRequest> = {}): McpRequest => ({
  id: "mr-1",
  entry_id: "notion",
  url: null,
  title: "Notion",
  status: "requested",
  reason: "for the wiki",
  requested_by: "lea@acme.dev",
  requested_at: new Date().toISOString(),
  ...over,
});

const page = (items: McpRequest[], canDecide: boolean) => ({ items, meta: { has_more: false, next_cursor: null }, can_decide: canDecide });

function view() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InboxView />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("the inbox's MCP server requests (ADR 0267)", () => {
  it("an installer sees the request, and Approve opens the install drawer prefilled", async () => {
    vi.mocked(api.mcpRequests).mockResolvedValue(page([ask(), ask({ id: "mr-2", status: "approved" })], true));
    view();
    const row = await screen.findByTestId("mcp-request-mr-1");
    expect(row.textContent).toContain("Notion");
    expect(row.textContent).toContain("asked by lea@acme.dev");
    expect(within(row).getByRole("link", { name: "Approve" })).toHaveAttribute("href", "/connectors/mcp-servers?request=mr-1");
    expect(screen.queryByTestId("mcp-request-mr-2")).toBeNull();
  });

  it("a plugin asked for opens on its own page, where installing it answers the request", async () => {
    vi.mocked(api.mcpRequests).mockResolvedValue(page([ask({ entry_id: null, plugin: "social-x", title: "social-x" })], true));
    view();
    const row = await screen.findByTestId("mcp-request-mr-1");
    expect(within(row).getByRole("link", { name: "Approve" })).toHaveAttribute("href", "/library/plugins/social-x");
    expect(row.textContent).toContain("A plugin a member asked for");
  });

  it("an installer can refuse", async () => {
    vi.mocked(api.mcpRequests).mockResolvedValue(page([ask()], true));
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Refuse" }));
    await waitFor(() => expect(api.refuseMcpRequest).toHaveBeenCalledWith("acme", "mr-1"));
  });

  it("anyone else does not see the card", async () => {
    vi.mocked(api.mcpRequests).mockResolvedValue(page([ask()], false));
    view();
    await waitFor(() => expect(api.mcpRequests).toHaveBeenCalled());
    expect(screen.queryByTestId("mcp-requests")).toBeNull();
    expect(screen.queryByTestId("mcp-request-mr-1")).toBeNull();
  });
});
