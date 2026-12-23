// SPDX-License-Identifier: Apache-2.0
import { LOCALE_KEY } from "@/lib/i18n";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConversationView } from "@/components/assistants/conversation-view";
import { AskThread } from "@/components/ask/ask-thread";
import { api, ApiError } from "@/lib/api";
import { en } from "@/lib/i18n/en";
import { handOver } from "@/lib/ask-handoff";
import { hasReport, reportLinkOf } from "@/lib/research";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/conversations/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  conversationJobs: vi.fn(),
  startConversationJob: vi.fn(),
  confirmAction: vi.fn(),
  refuseAction: vi.fn(),
  myAssistants: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const summary = { id: "c1", title: "Salaries", agent: "ask", agent_version: 1, status: "open", turns: 1, cost_usd: 0, created_at: "2026-12-01T08:00:00Z", last_activity_at: "2026-12-01T08:05:00Z" };
const job = (over: Record<string, unknown> = {}) => ({
  id: "w1",
  key: "ME-7",
  task: "research",
  state: "gather",
  status: "running",
  step: "Gathering the sources",
  counts: { steps: 21, sources_read: 9, searches: 12 },
  started_at: "2026-12-01T08:00:00Z",
  elapsed_seconds: 360,
  budget_usd: 2,
  ...over,
});
const LINK = "https://acme.example/api/v1/work-items/w1/artifacts/report@1/content";
// The shape GET /me/conversations/{id} returns: the quoted report message is never in `messages`; its parsed
// summary and sources ride on the notice as `report` (apps/api/tests/test_task_inputs.py proves the server side).
const REPORT = {
  summary: "Lyon pays 4 percent less than Paris [1].\nThe gap closes with seniority [2].",
  sources: [
    { n: 1, kind: "web", title: "Pay survey 2027, https://survey.example/pay, 2026-11-02", url: "https://survey.example/pay", read_at: "2026-12-01T08:05:00Z" },
    { n: 2, kind: "web", title: "Internal grid", url: "", read_at: "2026-12-01T08:05:00Z" },
  ],
  link: LINK,
};
const NOTICE = { role: "assistant", content: `The task \`research\` ended: [read its report](${LINK}).`, report: REPORT };
const done = {
  ...summary,
  messages: [
    { role: "user", content: "Salary benchmark Lyon vs Paris" },
    { role: "assistant", content: "A quick answer.", response: 1 },
    NOTICE,
  ],
};

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.conversationJobs.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
});
afterEach(() => vi.useRealTimers());

describe("the Research switch", () => {
  it("sends the question as a research job, not as a turn, and switches itself off", async () => {
    mocks.startConversationJob.mockResolvedValue(job());
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    const toggle = screen.getByRole("switch", { name: "Research" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-checked", "true");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Benchmark salaries" } });
    fireEvent.click(screen.getByRole("button", { name: "Start research" }));
    await waitFor(() => expect(mocks.startConversationJob).toHaveBeenCalledExactlyOnceWith("c1", { task: "research", question: "Benchmark salaries" }));
    expect(mocks.streamTurn).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole("switch", { name: "Research" })).toHaveAttribute("aria-checked", "false"));
  });

  it("sends a normal turn while it is off", async () => {
    mocks.streamTurn.mockResolvedValue(undefined);
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hello" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.startConversationJob).not.toHaveBeenCalled();
  });

  it("says so when the research could not be started, and keeps the switch on", async () => {
    mocks.startConversationJob.mockRejectedValue(new Error("Forbidden"));
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.click(screen.getByRole("switch", { name: "Research" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "q" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByText("Forbidden")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Research" })).toHaveAttribute("aria-checked", "true");
  });

  it("gives the question back when the research could not be started", async () => {
    mocks.startConversationJob.mockRejectedValue(new Error("Forbidden"));
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.click(screen.getByRole("switch", { name: "Research" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "A long question to keep" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await screen.findByText("Forbidden");
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveValue("A long question to keep"));
  });

  it("is named in French", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
      expect(screen.getByRole("switch", { name: "Recherche" })).toBeInTheDocument();
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });
});

describe("research asked for on the Ask home (ADR 0361 §1)", () => {
  it("starts the job with the handed-over text, and runs no turn", async () => {
    mocks.startConversationJob.mockResolvedValue(job());
    handOver("c1", { text: "Benchmark salaries", files: [], research: true });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    await waitFor(() => expect(mocks.startConversationJob).toHaveBeenCalledExactlyOnceWith("c1", { task: "research", question: "Benchmark salaries" }));
    expect(mocks.streamTurn).not.toHaveBeenCalled();
  });

  it("gives the text back with the switch on when the job could not be started", async () => {
    mocks.startConversationJob.mockRejectedValue(new Error("Forbidden"));
    handOver("c1", { text: "Benchmark salaries", files: [], research: true });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    expect(await screen.findByText("Forbidden")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Message")).toHaveValue("Benchmark salaries"));
    expect(screen.getByRole("switch", { name: "Research" })).toHaveAttribute("aria-checked", "true");
  });
});

describe("the live research card", () => {
  it("shows the step, the counts and the time, and is read again every 5 s while the job runs", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.conversationJobs.mockResolvedValue({ items: [job()] });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    const card = await screen.findByTestId("research-card");
    expect(card).toHaveTextContent("Gathering the sources");
    expect(card).toHaveTextContent("Searches: 12 · Pages read: 9");
    expect(card).toHaveTextContent("6 min");
    expect(card).toHaveTextContent("You can close this page");
    expect(mocks.conversationJobs).toHaveBeenCalledTimes(1);
    mocks.conversationJobs.mockResolvedValue({ items: [job({ step: "Writing the report", elapsed_seconds: 365 })] });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4500);
    });
    expect(mocks.conversationJobs).toHaveBeenCalledTimes(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    await waitFor(() => expect(screen.getByTestId("research-card")).toHaveTextContent("Writing the report"));
    expect(mocks.conversationJobs).toHaveBeenCalledTimes(2);
  });

  it("stops polling when no job runs, and shows no card for an ended one", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.conversationJobs.mockResolvedValue({ items: [job({ status: "ended", ended_at: "2026-12-01T08:08:00Z" })] });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    await waitFor(() => expect(mocks.conversationJobs).toHaveBeenCalledTimes(1));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000);
    });
    expect(mocks.conversationJobs).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("research-card")).not.toBeInTheDocument();
  });

  it("stops the work item with its own stop action", async () => {
    const stop = vi.spyOn(api, "stopWorkItem").mockResolvedValue({});
    mocks.conversationJobs.mockResolvedValue({ items: [job()] });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "Stop research" }));
    await waitFor(() => expect(stop).toHaveBeenCalledExactlyOnceWith("w1", "Stopped from the discussion"));
    stop.mockRestore();
  });

  it("says a failed stop in the catalogue's words, never the server's text (S63-113)", async () => {
    const stop = vi.spyOn(api, "stopWorkItem").mockRejectedValue(new ApiError(404, { title: "Not found", detail: "work item w1 is gone (db shard 7)" }));
    mocks.conversationJobs.mockResolvedValue({ items: [job()] });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "Stop research" }));
    const card = await screen.findByTestId("research-card");
    await waitFor(() => expect(card).toHaveTextContent(en["ask.error.not_found"]));
    expect(card.textContent).not.toContain("db shard");
    stop.mockRestore();
  });

  it("reads the discussion again when the job ends, so the report arrives", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.conversationJobs.mockResolvedValue({ items: [job()] });
    mocks.conversation.mockResolvedValue(done);
    wrap(<ConversationView id="c1" />);
    await screen.findByTestId("research-card");
    const before = mocks.conversation.mock.calls.length;
    mocks.conversationJobs.mockResolvedValue({ items: [job({ status: "ended" })] });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5500);
    });
    await waitFor(() => expect(screen.queryByTestId("research-card")).not.toBeInTheDocument());
    await waitFor(() => expect(mocks.conversation.mock.calls.length).toBeGreaterThan(before));
  });
});

describe("the suggested research", () => {
  const proposal = {
    id: "a9",
    conversation_id: "c1",
    need: "research",
    operation: "start",
    arguments: { inputs: { question: "Benchmark salaries Lyon vs Paris" } },
    summary: "run the task `research` of `ask`",
    status: "proposed",
    kind: "launch",
    target: { task: "research", installation: "ask" },
  };

  async function open() {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [{ role: "user", content: "hi" }] });
    mocks.conversationActions.mockResolvedValue({ items: [proposal] });
    wrap(<ConversationView id="c1" />);
    return screen.findByTestId("research-suggestion");
  }

  it("says what Research reads and starts nothing until Start is clicked", async () => {
    const card = await open();
    expect(card).toHaveTextContent("Research reads the web and your documents")
    expect(card).not.toHaveTextContent(/\d+ minutes/);
    expect(card).toHaveTextContent("Benchmark salaries Lyon vs Paris");
    expect(screen.queryByText("I would like to start a piece of work")).not.toBeInTheDocument();
    expect(mocks.confirmAction).not.toHaveBeenCalled();
    mocks.confirmAction.mockResolvedValue({ ...proposal, status: "executed" });
    fireEvent.click(within(card).getByRole("button", { name: "Start research" }));
    await waitFor(() => expect(mocks.confirmAction).toHaveBeenCalledExactlyOnceWith("c1", "a9"));
    await waitFor(() => expect(mocks.conversationJobs.mock.calls.length).toBeGreaterThan(1));
  });

  it("is offered in the side panel too: AskThread alone shows the card", async () => {
    mocks.conversationActions.mockResolvedValue({ items: [proposal] });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [{ role: "user", content: "hi" }] } as never} />);
    const card = await screen.findByTestId("research-suggestion");
    mocks.confirmAction.mockResolvedValue({ ...proposal, status: "executed" });
    fireEvent.click(within(card).getByRole("button", { name: "Start research" }));
    await waitFor(() => expect(mocks.confirmAction).toHaveBeenCalledExactlyOnceWith("c1", "a9"));
  });

  it("Not now refuses it, with a reason", async () => {
    const card = await open();
    mocks.refuseAction.mockResolvedValue({ ...proposal, status: "refused" });
    fireEvent.click(within(card).getByRole("button", { name: "Not now" }));
    await waitFor(() => expect(mocks.refuseAction).toHaveBeenCalledExactlyOnceWith("c1", "a9", "Not now"));
    expect(mocks.confirmAction).not.toHaveBeenCalled();
  });

  it("says a refused start in the catalogue's words, never the server's text (S63-113)", async () => {
    const card = await open();
    mocks.confirmAction.mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "caller lacks scope research:start" }));
    fireEvent.click(within(card).getByRole("button", { name: "Start research" }));
    await waitFor(() => expect(card).toHaveTextContent(en["ask.error.no_access"]));
    expect(card.textContent).not.toContain("caller lacks scope");
  });

  it("says the research could not be started for a failure with no code of its own (S63-113)", async () => {
    const card = await open();
    mocks.confirmAction.mockRejectedValue(new Error("socket hang up: ECONNRESET 10.1.2.3"));
    fireEvent.click(within(card).getByRole("button", { name: "Start research" }));
    await waitFor(() => expect(card).toHaveTextContent("The research could not be started."));
    expect(card.textContent).not.toContain("ECONNRESET");
  });

  it("is a normal proposal card for any other launch", async () => {
    mocks.conversation.mockResolvedValue({ ...summary, messages: [] });
    mocks.conversationActions.mockResolvedValue({ items: [{ ...proposal, target: { workflow: "w", project: "p" } }] });
    wrap(<ConversationView id="c1" />);
    expect(await screen.findByTestId("proposal-card")).toBeInTheDocument();
    expect(screen.queryByTestId("research-suggestion")).not.toBeInTheDocument();
  });
});

describe("the report in the thread", () => {
  it("shows the summary with numbered sources and the full report, from the notice, with no 'You' card", () => {
    wrap(<AskThread id="c1" conversation={done as never} />);
    const card = screen.getByTestId("report-summary");
    expect(card).toHaveTextContent("Lyon pays 4 percent less than Paris");
    expect(within(card).getByRole("link", { name: "Source 1" })).toHaveAttribute("href", "#r2-source-1");
    const list = within(card).getByLabelText("Sources");
    expect(within(list).getByRole("link", { name: /Pay survey 2027/ })).toHaveAttribute("href", "https://survey.example/pay");
    expect(within(list).getByText(/Internal grid/)).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Open the full report" })).toHaveAttribute("href", "/api/v1/work-items/w1/artifacts/report@1/content");
    expect(screen.queryByText(/read its report/)).not.toBeInTheDocument();
    // The report is neither a question to edit nor an answer to retry.
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
  });

  it("never links an address that is not safe, in the sources or in the summary", () => {
    const report = {
      summary: "[bad](javascript:alert(1)) Lyon pays 4 percent less than Paris [1].",
      sources: [{ ...REPORT.sources[0]!, title: "[Pay", url: "javascript:alert(1)" }],
      link: LINK,
    };
    const unsafe = { ...done, messages: [done.messages[0], done.messages[1], { ...NOTICE, report }] };
    wrap(<AskThread id="c1" conversation={unsafe as never} />);
    const card = screen.getByTestId("report-summary");
    expect(within(card).queryByRole("link", { name: "bad" })).toBeNull();
    expect(within(within(card).getByLabelText("Sources")).queryAllByRole("link")).toHaveLength(0);
  });

  it("offers Save to ticket, which asks the assistant for a proposal through the discussion's own send path", async () => {
    mocks.streamTurn.mockResolvedValue(undefined);
    wrap(<AskThread id="c1" conversation={done as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Save to ticket" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(1));
    expect(mocks.streamTurn.mock.calls[0]![1]).toContain("research w1");
    expect(mocks.startConversationJob).not.toHaveBeenCalled();
  });

  it("is in French when the locale is French", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      wrap(<AskThread id="c1" conversation={done as never} />);
      const card = screen.getByTestId("report-summary");
      expect(within(card).getByRole("link", { name: "Ouvrir le rapport complet" })).toBeInTheDocument();
      expect(within(card).getByRole("button", { name: "Enregistrer sur le ticket" })).toBeInTheDocument(); // lang: fr-ok
      mocks.streamTurn.mockResolvedValue(undefined);
      fireEvent.click(within(card).getByRole("button", { name: "Enregistrer sur le ticket" })); // lang: fr-ok
      expect(mocks.streamTurn.mock.calls[0]![1]).toBe("Enregistre le rapport de la recherche w1 sur un ticket : propose-le et je confirmerai."); // lang: fr-ok
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });
});

describe("the notice of a finished task, without a report to show (S63-111)", () => {
  // S63-94: the notice's only parameter is its link; the task is never named to the person.
  const phrase = { key: "notice.task_ended", params: { link: LINK } };
  const bare = { role: "assistant", content: `The task \`research\` ended: [read its report](${LINK}).`, phrase };

  it("is said from the catalogue in French, with its link, and in the server's English when the key is unknown", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      wrap(<AskThread id="c1" conversation={{ ...done, messages: [done.messages[0], bare] } as never} />);
      expect(screen.getByRole("link", { name: "lire son rapport" })).toHaveAttribute("href", LINK); // lang: fr-ok
      expect(screen.getByText(/lancé depuis cette discussion est terminé/)).toBeInTheDocument(); // lang: fr-ok
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });

  it("keeps the server's English for a key the catalogue does not know", () => {
    const unknown = { ...bare, phrase: { key: "notice.something_new", params: {} } };
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      wrap(<AskThread id="c1" conversation={{ ...done, messages: [done.messages[0], unknown] } as never} />);
      expect(screen.getByText(/ended/)).toBeInTheDocument();
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });
});

describe("reading a report message", () => {
  it("recognises the notice that carries a report, and nothing a person could type", () => {
    expect(hasReport(NOTICE as never)).toBe(true);
    expect(hasReport({ role: "user", content: "x", report: REPORT } as never)).toBe(false);
    expect(hasReport({ role: "assistant", content: "I read the report for you." } as never)).toBe(false);
    expect(hasReport({ role: "assistant", content: "x", report: null } as never)).toBe(false);
  });

  it("shows an old notice, with no report on it, as the ordinary line with its link", () => {
    const old = { ...done, messages: [done.messages[0], { role: "assistant", content: NOTICE.content }] };
    wrap(<AskThread id="c1" conversation={old as never} />);
    expect(screen.queryByTestId("report-summary")).not.toBeInTheDocument();
    expect(screen.getByText(/read its report/)).toBeInTheDocument();
  });

  it("takes the work item and the path of the report from the link, whatever the host", () => {
    expect(reportLinkOf(LINK)).toEqual({ id: "w1", href: "/api/v1/work-items/w1/artifacts/report@1/content" });
    expect(reportLinkOf("no link")).toBeNull();
  });
});
