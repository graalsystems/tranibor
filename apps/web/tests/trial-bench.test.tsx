import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TrialBench } from "@/components/agents/trial";
import { api } from "@/lib/api";
import type { AgentTrial, AgentTrialConversation } from "@/lib/types";

/** Talking with a draft, turn by turn, under one cap (S91-28). */
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "dev", name: "Dev" }], meta: { has_more: false } }),
      allProjects: vi.fn().mockResolvedValue([{ slug: "dev", name: "Dev" }]),
      startAgentTrial: vi.fn(),
      agentTrialConversation: vi.fn(),
      run: vi.fn(),
      runEvents: vi.fn(),
    },
  };
});

const trial = (turn: number, remaining: number, budget = 0.25): AgentTrial => ({
  run_id: `wi-${turn}-trial-1`,
  work_item_id: `wi-${turn}`,
  project: "dev",
  budget_usd: budget,
  status: "queued",
  evals: [],
  turn,
  remaining_usd: remaining,
});

const state = (committed: number): AgentTrialConversation => ({
  conversation: "c",
  cap_usd: 0.5,
  committed_usd: committed,
  remaining_usd: Math.round((0.5 - committed) * 100) / 100,
  turns: [],
});

function bench() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TrialBench spec={{ instructions: "Answer." }} />
    </QueryClientProvider>,
  );
}

async function say(message: string, button: string) {
  fireEvent.change(await screen.findByLabelText(/Sample body|Your message/), { target: { value: message } });
  fireEvent.click(screen.getByRole("button", { name: button }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.projects).mockResolvedValue({ items: [{ slug: "dev", name: "Dev" }], meta: { has_more: false } } as never);
  vi.mocked(api.allProjects).mockResolvedValue([{ slug: "dev", name: "Dev" }] as never);
  vi.mocked(api.run).mockImplementation(
    async (id: string) => ({ id, status: "succeeded", cost_usd: 0.04, result: { status: "done", summary: `Answer to ${id}` } }) as never,
  );
  vi.mocked(api.runEvents).mockResolvedValue([
    { seq: 1, type: "session/update", ts: "2026-12-02T10:00:00Z", payload: { update: { sessionUpdate: "tool_call", toolCallId: "t1", title: "Search the docs", status: "pending" } } },
    { seq: 2, type: "session/update", ts: "2026-12-02T10:00:02Z", payload: { update: { sessionUpdate: "tool_call_update", toolCallId: "t1", status: "completed" } } },
  ] as never);
  vi.mocked(api.agentTrialConversation).mockResolvedValue(state(0.25));
});

describe("the trial conversation", () => {
  it("sends each turn with what was said, in one conversation", async () => {
    vi.mocked(api.startAgentTrial).mockResolvedValueOnce(trial(1, 0.25)).mockResolvedValueOnce(trial(2, 0));
    bench();
    fireEvent.change(await screen.findByLabelText("Sample title"), { target: { value: "Chat" } });
    await say("Hello", "Try it");
    await screen.findByText("Answer to wi-1-trial-1");
    await say("And a refund?", "Send");

    await waitFor(() => expect(api.startAgentTrial).toHaveBeenCalledTimes(2));
    const [first, second] = vi.mocked(api.startAgentTrial).mock.calls.map((c) => c[1]);
    expect(first?.history).toEqual([]);
    expect(second?.history).toEqual([
      { role: "user", content: "Hello" },
      { role: "agent", content: "Answer to wi-1-trial-1" },
    ]);
    expect(second?.input.body).toBe("And a refund?");
    expect(first?.conversation).toMatch(/^trial-/);
    expect(second?.conversation).toBe(first?.conversation);
    expect(await screen.findAllByTestId("trial-turn")).toHaveLength(2);
  });

  it("shows what each turn did and spent: the answer, the tool calls, the cost", async () => {
    vi.mocked(api.startAgentTrial).mockResolvedValueOnce(trial(1, 0.25));
    bench();
    fireEvent.change(await screen.findByLabelText("Sample title"), { target: { value: "Chat" } });
    await say("Hello", "Try it");
    const result = await screen.findByTestId("trial-result");
    await within(result).findByText("Answer to wi-1-trial-1");
    expect(result).toHaveTextContent("spent US$0.04");
    const calls = await within(result).findByRole("list", { name: "Tool calls of turn 1" });
    expect(calls).toHaveTextContent("Search the docs");
    expect(calls).toHaveTextContent("completed");
  });

  it("stops at the cap: no more turns, until a new conversation", async () => {
    vi.mocked(api.startAgentTrial).mockResolvedValueOnce(trial(1, 0, 0.5));
    vi.mocked(api.agentTrialConversation).mockResolvedValue(state(0.5));
    bench();
    fireEvent.change(await screen.findByLabelText("Sample title"), { target: { value: "Chat" } });
    await say("Hello", "Try it");
    await screen.findByText("Answer to wi-1-trial-1");

    expect(await screen.findByText(/The cap of this conversation is used/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.getByTestId("trial-cap")).toHaveTextContent("US$0.50 spent or reserved of US$0.50");

    fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.queryByTestId("trial-turn")).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Try it" })).toBeInTheDocument();
  });

  it("says why the API refused a turn", async () => {
    vi.mocked(api.startAgentTrial).mockRejectedValueOnce(new Error("this conversation has used its trial cap of $0.50"));
    bench();
    fireEvent.change(await screen.findByLabelText("Sample title"), { target: { value: "Chat" } });
    await say("Hello", "Try it");
    expect(await screen.findByText(/has used its trial cap/)).toBeInTheDocument();
    expect(screen.queryByTestId("trial-turn")).not.toBeInTheDocument();
  });
});
