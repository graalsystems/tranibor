import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskedForCard, sentence } from "@/components/agents/asked-for";
import { api } from "@/lib/api";
import type { CapabilityAsked } from "@/lib/types";

/** S91-24 (ADR 0256 §5, §7): what the agent asked for, and "Add it to the agent". */
vi.mock("next/navigation", () => ({ usePathname: () => "/agents/writer" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, agentCapabilityRequests: vi.fn(), proposeAgentCapability: vi.fn() } };
});

const item = (over: Partial<CapabilityAsked>): CapabilityAsked => ({
  kind: "host",
  name: "api.example.com",
  status: "granted",
  runs: 2,
  reason: "needs the docs",
  first_asked: "2026-12-01T10:00:00Z",
  last_asked: "2026-12-02T10:00:00Z",
  can_propose: true,
  proposed_version: null,
  ...over,
});

const wrap = (canPropose = true) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AskedForCard org="northwind" slug="writer" canPropose={canPropose} />
    </QueryClientProvider>,
  );

beforeEach(() => vi.clearAllMocks());

describe("what it asked for", () => {
  it("says how many runs asked, once per capability", () => {
    expect(sentence({ kind: "host", runs: 1 })).toBe("1 run asked for a host");
    expect(sentence({ kind: "tool", runs: 3 })).toBe("3 runs asked for a tool");
  });

  it("shows the answer, the refusal reason, and the model's words as text", async () => {
    vi.mocked(api.agentCapabilityRequests).mockResolvedValue({
      items: [
        item({}),
        item({ kind: "tool", name: "jira_comment", status: "refused", can_propose: false, reason: "<b>bold</b>", refused_reason: "not for this agent", decided_by: "marie@x.test" }),
        item({ kind: "operation", name: "connector:entra.disable", status: "pending", can_propose: false }),
      ],
    });
    wrap();
    const rows = await screen.findAllByTestId("asked-row");
    expect(rows).toHaveLength(3);
    expect(within(rows[1]!).getByTestId("asked-refused").textContent).toBe("Refused by marie@x.test: not for this agent");
    const reason = within(rows[1]!).getByTestId("asked-reason");
    expect(reason.textContent).toContain("<b>bold</b>");
    expect(reason.querySelector("b")).toBeNull();
    expect(within(rows[1]!).queryByRole("button", { name: "Add it to the agent" })).toBeNull();
    expect(within(rows[2]!).getByText("waiting for an answer")).toBeTruthy();
  });

  it("adds a granted capability to the agent and links the version it saved", async () => {
    vi.mocked(api.agentCapabilityRequests).mockResolvedValue({ items: [item({})] });
    vi.mocked(api.proposeAgentCapability).mockResolvedValue({ version: 4 } as Awaited<ReturnType<typeof api.proposeAgentCapability>>);
    wrap();
    fireEvent.click(await screen.findByRole("button", { name: "Add it to the agent" }));
    await waitFor(() => expect(api.proposeAgentCapability).toHaveBeenCalledWith("northwind", "writer", { kind: "host", name: "api.example.com" }));
    const proposed = await screen.findByTestId("asked-proposed");
    expect(proposed.textContent).toContain("version 4");
    expect(proposed.textContent).toContain("not released");
    expect(proposed.querySelector("a")?.getAttribute("href")).toBe("/agents/writer?tab=history&version=4");
  });

  it("offers nothing to someone who may not publish, and says why", async () => {
    vi.mocked(api.agentCapabilityRequests).mockResolvedValue({ items: [item({})] });
    wrap(false);
    await screen.findByTestId("asked-row");
    expect(screen.queryByRole("button", { name: "Add it to the agent" })).toBeNull();
    expect(screen.getByText("Adding it to the agent needs the right to publish it.")).toBeTruthy();
  });

  it("is plain when nothing was asked", async () => {
    vi.mocked(api.agentCapabilityRequests).mockResolvedValue({ items: [] });
    wrap();
    expect(await screen.findByText("No run asked for anything it lacked.")).toBeTruthy();
  });
});
