import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AgentReads } from "@/components/agents/reads";
import { api } from "@/lib/api";
import type { Agent, AgentReadList } from "@/lib/types";

/**
 * Who read a personal agent, shown to its owner (S105-21, ADR 0348 §13): every read by someone else (an
 * administrator for audit, whoever decides its promotion) with who, what and when. Nobody else sees the card,
 * and it asks the server nothing for them.
 */
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    me: { email: "lea@acme.dev", memberships: [] },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, agentReads: vi.fn() } };
});

const agent = (over: Partial<Agent> = {}): Agent => ({
  slug: "summariser",
  kind: "internal",
  display_name: "Summariser",
  status: "active",
  latest_version: 2,
  lifecycle: "active",
  scope: "personal",
  project: null,
  owner: "lea@acme.dev",
  versions: [],
  ...over,
});

function wrap(node: ReactNode) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{node}</QueryClientProvider>,
  );
}

const reads = vi.mocked(api.agentReads);

describe("AgentReads", () => {
  beforeEach(() => {
    reads.mockReset();
  });

  it("shows the owner who read the agent, what and when", async () => {
    reads.mockResolvedValue({
      items: [
        {
          at: "2026-12-26T09:30:00Z",
          reader: "admin@acme.dev",
          read: "source_file",
          version: 2,
          path: "prompt.md",
        },
        {
          at: "2026-12-25T08:00:00Z",
          reader: null,
          read: "export",
          version: null,
          path: null,
        },
      ],
      more: true,
    } satisfies AgentReadList);
    wrap(<AgentReads org="acme" agent={agent()} />);
    expect(await screen.findByText("admin@acme.dev")).toBeTruthy();
    expect(
      screen.getByText("read a source file (v2 · prompt.md)"),
    ).toBeTruthy();
    expect(screen.getByText("A former member")).toBeTruthy();
    expect(screen.getByText("exported it")).toBeTruthy();
    expect(
      screen.getByText(/older reads are in the organisation's audit log/i),
    ).toBeTruthy();
    expect(reads).toHaveBeenCalledWith("acme", "summariser");
  });

  it("says when nobody else read it", async () => {
    reads.mockResolvedValue({ items: [], more: false });
    wrap(<AgentReads org="acme" agent={agent()} />);
    expect(
      await screen.findByText("Nobody else has read this agent."),
    ).toBeTruthy();
    expect(screen.queryByText(/audit log/i)).toBeNull();
  });

  it("is shown to nobody but the owner of a personal agent, and asks nothing for them", () => {
    const { container, rerender } = wrap(
      <AgentReads org="acme" agent={agent({ owner: "admin@acme.dev" })} />,
    );
    expect(container.querySelector("[data-testid=agent-reads]")).toBeNull();
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <AgentReads org="acme" agent={agent({ scope: "org" })} />
      </QueryClientProvider>,
    );
    expect(container.querySelector("[data-testid=agent-reads]")).toBeNull();
    expect(reads).not.toHaveBeenCalled();
  });

  it("shows the server's refusal as it is", async () => {
    reads.mockRejectedValue(
      new Error("only the agent's owner reads who read it"),
    );
    wrap(<AgentReads org="acme" agent={agent()} />);
    expect(
      await screen.findByText("only the agent's owner reads who read it"),
    ).toBeTruthy();
  });
});
