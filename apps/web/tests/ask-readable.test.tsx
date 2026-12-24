// SPDX-License-Identifier: Apache-2.0
/**
 * S63-91: a readable discussion. Messages without boxes or labels, one row of small actions, the waiting
 * requests in one folded bar in plain words, one composer with a paperclip, the effort chip and a Send that follows the theme,
 * files dropped or pasted anywhere on the thread, a typing indicator and a way back to the end.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { Composer } from "@/components/ask/composer";
import { ModeChip } from "@/components/ask/mode-chip";
import { MarkdownView } from "@/components/markdown-view";
import { api } from "@/lib/api";
import { LOCALE_KEY } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1", useParams: () => ({ id: "c1" }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  conversationFiles: vi.fn(),
  uploadConversationFile: vi.fn(),
  myAssistants: vi.fn(),
  conversationFeedback: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const summary = { id: "c1", title: "Rates", agent: "analyst", agent_version: 1, status: "open", turns: 2, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };
const source = { n: 1, kind: "document", title: "Rate policy", version: "3", url: "https://docs.example.com/rate-policy", read_at: "2026-11-10T08:01:00Z" };
const two = {
  ...summary,
  messages: [
    { role: "user", content: "Why did rates move?" },
    { role: "assistant", content: "Rates rose [1].", sources: [source], response: 1 },
    { role: "user", content: "And then?" },
    { role: "assistant", content: "Flat.", response: 2 },
  ],
};
const BUDGET =
  "the gateway refused the run's key: {'code': -32603, 'message': 'Internal error: Budget has been exceeded! Key=run-1 (sk-proj-A1b2C3d4A1b2C3d4) Current cost: 0.74'}";
const step = (id: string, key: string, what: string) => ({
  kind: "human_step",
  id,
  what,
  where: { work_item_id: `w-${id}`, work_item_key: key },
  since: "2026-11-10T08:00:00Z",
  decision: { method: "POST", path: `/work-items/w-${id}/decisions`, url: `/tickets/${key}` },
});

function wrap(ui: React.ReactNode, container?: HTMLElement) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>, container ? { container } : undefined);
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.conversationFiles.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  vi.spyOn(api, "myPending").mockResolvedValue({ items: [] } as never);
});

afterEach(() => {
  vi.restoreAllMocks();
  window.localStorage.removeItem(LOCALE_KEY);
});

describe("the messages", () => {
  it("carry no box and no visible You or Assistant label: a bubble on the right, prose beside a mark", () => {
    const { container } = wrap(<AskThread id="c1" conversation={two as never} />);
    // the speakers are named for a screen reader only
    for (const label of [...screen.getAllByText("You"), ...screen.getAllByText("Assistant")]) expect(label).toHaveClass("sr-only");
    expect(container.querySelector("section, [data-eyebrow]")).toBeNull();
    const questions = screen.getAllByTestId("question");
    expect(questions).toHaveLength(2);
    expect(questions[0]).toHaveClass("items-end");
    const answers = screen.getAllByTestId("answer");
    expect(answers).toHaveLength(2);
    expect(within(answers[0]!).getByTestId("markdown-view")).toHaveClass("text-[15px]");
    // the reading column
    expect(screen.getByTestId("ask-thread")).toHaveClass("max-w-3xl", "mx-auto");
  });

  it("name each message by a level-2 heading, under the discussion's title (h1): no level is skipped", async () => {
    let push: (chunk: string) => void = () => undefined;
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      push = h.onDelta!;
      await new Promise<void>((resolve) => (finish = resolve));
      h.onDone!({ status: "completed" });
    });
    const { container } = wrap(<AskThread id="c1" conversation={two as never} />);
    // axe's heading-order flagged an h3 right under the page's h1 (the conversation title, ConversationView).
    expect(screen.getAllByRole("heading", { level: 2, name: "You" })).toHaveLength(2);
    expect(screen.getAllByRole("heading", { level: 2, name: "Assistant" })).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "why?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    await act(async () => push("Rates"));
    expect(within(screen.getByTestId("answer-live")).getByRole("heading", { level: 2, name: "Assistant" })).toBeInTheDocument();
    expect(container.querySelector("h3, h4, h5, h6")).toBeNull();
    await act(async () => finish());
  });

  it("end the tooltips of the person's row with their buttons, so the last never runs past the screen's edge", () => {
    wrap(<AskThread id="c1" conversation={two as never} />);
    const questions = screen.getAllByTestId("question");
    const row = within(questions.at(-1)!).getByTestId("message-actions");
    // a centred tip on the row's last button ran 6 px past a 390 px screen (the page scrolled sideways)
    const tip = within(row).getByRole("button", { name: "Edit" }).nextElementSibling!;
    expect(tip).toHaveClass("right-0");
    expect(tip).not.toHaveClass("-translate-x-1/2");
    // an answer's row starts at the column's start: its tips stay centred
    const answer = within(screen.getAllByTestId("answer").at(-1)!).getByRole("button", { name: "Copy" }).nextElementSibling!;
    expect(answer).toHaveClass("-translate-x-1/2");
  });

  it("put every action of an answer in one row of small buttons, always shown under the last answer only", () => {
    wrap(<AskThread id="c1" conversation={two as never} />);
    const [first, last] = screen.getAllByTestId("answer").map((answer) => within(answer).getByTestId("message-actions"));
    for (const name of ["Copy", "Good answer", "Bad answer"]) {
      expect(within(first!).getByRole("button", { name })).toBeInTheDocument();
      expect(within(last!).getByRole("button", { name })).toBeInTheDocument();
    }
    expect(within(last!).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    // the row of an earlier answer waits for hover or focus; the last answer's is always there
    expect(first).toHaveClass("opacity-0");
    expect(first).toHaveClass("focus-within:opacity-100");
    expect(last).toHaveAttribute("data-always");
    expect(last).not.toHaveClass("opacity-0");
    // the person's messages: Copy under each, Edit under the last only, in a row of their own under the bubble
    const [earlier, latest] = screen.getAllByTestId("question").map((question) => within(question).getByTestId("message-actions"));
    expect(within(earlier!).getByRole("button", { name: "Copy" })).toBeInTheDocument();
    expect(within(earlier!).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(latest!).getByRole("button", { name: "Copy" })).toBeInTheDocument();
    expect(within(latest!).getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });

  it("shows the chosen thumb pressed and keeps the row in view while it is commented", () => {
    wrap(<AskThread id="c1" conversation={two as never} />);
    const first = within(screen.getAllByTestId("answer")[0]!).getByTestId("message-actions");
    fireEvent.click(within(first).getByRole("button", { name: "Bad answer" }));
    expect(within(first).getByRole("button", { name: "Bad answer" })).toHaveAttribute("aria-pressed", "true");
    expect(within(first).getByRole("button", { name: "Good answer" })).toHaveAttribute("aria-pressed", "false");
    expect(first).toHaveAttribute("data-always");
    expect(screen.getByLabelText("Comment")).toHaveFocus();
  });

  it("records a thumb when it is pressed, and the comment replaces the same feedback (S63-168)", async () => {
    mocks.conversationFeedback.mockResolvedValue({});
    wrap(<AskThread id="c1" conversation={two as never} />);
    const answer = screen.getAllByTestId("answer")[0]!;
    fireEvent.click(within(answer).getByRole("button", { name: "Good answer" }));
    await waitFor(() => expect(mocks.conversationFeedback).toHaveBeenCalledWith("c1", { rating: "up", comment: null, response: 1 }));
    expect(within(answer).getByRole("button", { name: "Good answer" })).toHaveAttribute("aria-pressed", "true");

    // the other thumb changes it
    fireEvent.click(within(answer).getByRole("button", { name: "Bad answer" }));
    await waitFor(() => expect(mocks.conversationFeedback).toHaveBeenLastCalledWith("c1", { rating: "down", comment: null, response: 1 }));
    expect(within(answer).getByRole("button", { name: "Good answer" })).toHaveAttribute("aria-pressed", "false");

    fireEvent.change(within(answer).getByLabelText("Comment"), { target: { value: " too short " } });
    fireEvent.click(within(answer).getByRole("button", { name: "Send feedback" }));
    expect(await within(answer).findByText("Thank you for your feedback.")).toBeInTheDocument();
    expect(mocks.conversationFeedback).toHaveBeenLastCalledWith("c1", { rating: "down", comment: "too short", response: 1 });
    expect(mocks.conversationFeedback).toHaveBeenCalledTimes(3);
  });

  it("un-presses a thumb that could not be stored and says so, keeping the one already stored (S63-168)", async () => {
    mocks.conversationFeedback.mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce({}).mockRejectedValue(new Error("down"));
    wrap(<AskThread id="c1" conversation={two as never} />);
    const answer = screen.getAllByTestId("answer")[0]!;
    const thumb = (name: string) => within(answer).getByRole("button", { name });
    fireEvent.click(thumb("Good answer"));
    expect(await within(answer).findByText("Your feedback could not be sent.")).toBeInTheDocument();
    expect(thumb("Good answer")).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(thumb("Good answer"));
    await waitFor(() => expect(mocks.conversationFeedback).toHaveBeenCalledTimes(2));
    expect(within(answer).queryByText("Your feedback could not be sent.")).toBeNull();
    fireEvent.click(thumb("Bad answer"));
    expect(await within(answer).findByText("Your feedback could not be sent.")).toBeInTheDocument();
    expect(thumb("Bad answer")).toHaveAttribute("aria-pressed", "false");
    expect(thumb("Good answer")).toHaveAttribute("aria-pressed", "true");
  });

  it("shows the sources as numbered chips, with a card on hover", () => {
    wrap(<AskThread id="c1" conversation={two as never} />);
    const chips = screen.getByLabelText("Sources");
    expect(within(chips).getByLabelText("Source 1")).toHaveTextContent("1");
    // the card is drawn by CSS from its attributes on hover and focus: no second copy of the title to read
    const card = within(chips).getByTestId("source-card");
    expect(card).toHaveAttribute("data-title", "Rate policy");
    expect(card).toHaveAttribute("data-place", "docs.example.com");
    expect(card).toHaveClass("hidden", "group-hover/src:block");
    expect(card).toBeEmptyDOMElement();
  });
});

describe("the requests waiting for the person", () => {
  it("are one folded bar that counts them, each one line in plain words once opened", async () => {
    vi.spyOn(api, "myPending").mockResolvedValue({ items: [step("r1", "REC-14", BUDGET), step("r2", "REC-12", "Ship 1.2?")] } as never);
    wrap(<AskThread id="c1" conversation={two as never} />);
    const bar = await screen.findByRole("button", { name: "2 waiting for your decision" });
    expect(bar).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Prepare my answer" })).toBeNull();
    fireEvent.click(bar);
    expect(bar).toHaveAttribute("aria-expanded", "true");
    const lines = screen.getAllByTestId("waiting-what");
    expect(lines.map((l) => l.textContent)).toEqual(["The budget of this ticket is spent.", "Ship 1.2?"]);
    expect(screen.getAllByRole("button", { name: "Prepare my answer" })).toHaveLength(2);
  });

  it("list every request the bar counts, however many: none is left out of reach", async () => {
    const items = Array.from({ length: 8 }, (_, i) => step(`r${i}`, `REC-${i + 1}`, `Merge change ${i + 1}?`));
    vi.spyOn(api, "myPending").mockResolvedValue({ items } as never);
    wrap(<AskThread id="c1" conversation={two as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "8 waiting for your decision" }));
    const lines = screen.getAllByTestId("waiting-what");
    expect(lines, "the bar said 8: the list shows 8").toHaveLength(8);
    expect(lines.at(-1)).toHaveTextContent("Merge change 8?");
    expect(screen.getAllByRole("button", { name: "Prepare my answer" })).toHaveLength(8);
    // the list scrolls rather than grow past the box
    expect(lines[0]!.closest("ul")).toHaveClass("max-h-64", "overflow-y-auto");
  });

  it("never show a machine's error raw: the detail is behind Details, with the key cut out", async () => {
    vi.spyOn(api, "myPending").mockResolvedValue({ items: [step("r1", "REC-14", BUDGET)] } as never);
    const { container } = wrap(<AskThread id="c1" conversation={two as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "1 waiting for your decision" }));
    expect(container.textContent).not.toContain("-32603");
    expect(container.textContent).not.toContain("gateway");
    fireEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(container.textContent).toContain("-32603");
    expect(container.textContent, "a key-shaped string is never shown").not.toContain("sk-proj-A1b2C3d4");
    expect(screen.getByRole("button", { name: "Hide details" })).toHaveAttribute("aria-expanded", "true");
  });

  it("are never cut short: the sentence wraps instead of ending in an ellipsis", async () => {
    vi.spyOn(api, "myPending").mockResolvedValue({ items: [step("r1", "REC-14", BUDGET), step("r2", "REC-12", "Ship 1.2?")] } as never);
    wrap(<AskThread id="c1" conversation={two as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "2 waiting for your decision" }));
    // jsdom has no layout: the width on a phone is proven by `e2e-assistants/assistants.spec.ts`.
    for (const line of screen.getAllByTestId("waiting-what")) {
      expect(line).not.toHaveClass("truncate");
      expect(line.className).not.toMatch(/line-clamp|text-ellipsis|whitespace-nowrap/);
    }
  });

  it("are counted in French for a French reader", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    vi.spyOn(api, "myPending").mockResolvedValue({ items: [step("r1", "REC-14", BUDGET), step("r2", "REC-12", "Ship 1.2?"), step("r3", "REC-9", "Merge?")] } as never);
    wrap(<AskThread id="c1" conversation={two as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "3 en attente de votre décision" })); // lang: fr-ok
    expect(screen.getByText("Le budget de ce ticket est épuisé.")).toBeInTheDocument(); // lang: fr-ok
  });

  it("word the platform's own refusal of a stage for a French reader, the original behind Details", async () => {
    // What `stage_refusals` and `RefusalsMixin._refused` put in the request's question, sent as `what` by `/me/pending`.
    window.localStorage.setItem(LOCALE_KEY, "fr");
    const budget = "the stage `implement` did not start: 0.02 $ left (bound by ticket; stage 0.50 $, ticket 0.02 $)";
    const cap = "the stage `implement` did not start: the work item already ran 5 agent stages, the policy's max_stages_per_ticket is 5";
    vi.spyOn(api, "myPending").mockResolvedValue({ items: [step("r1", "REC-14", budget), step("r2", "REC-12", cap)] } as never);
    wrap(<AskThread id="c1" conversation={two as never} />);
    fireEvent.click(await screen.findByRole("button", { name: "2 en attente de votre décision" })); // lang: fr-ok
    const lines = screen.getAllByTestId("waiting-what");
    expect(lines.map((l) => l.textContent)).toEqual([
      "Le budget de ce ticket est épuisé.", // lang: fr-ok
      "Ce ticket a utilisé toutes les étapes auxquelles il a droit.", // lang: fr-ok
    ]);
    const list = lines[0]!.closest("ul")!;
    for (const word of ["$", "agent", "policy", "max_stages_per_ticket"]) expect(list.textContent, word).not.toContain(word);
    expect(screen.getAllByRole("button", { name: "Détails" })).toHaveLength(2); // lang: fr-ok
  });
});

describe("the composer", () => {
  it("is one box: the hint is a description and a tooltip, not a sentence under it, and the + menu opens the picker", () => {
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    const box = screen.getByLabelText("Message");
    expect(box).toHaveAccessibleDescription(/Enter to send, Shift\+Enter for a new line\./);
    expect(screen.getByText(/^Enter to send/)).toHaveClass("sr-only");
    const input = screen.getByTestId<HTMLInputElement>("composer-file-input");
    const click = vi.spyOn(input, "click");
    fireEvent.click(screen.getByTestId("plus-menu"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Add files" }));
    expect(click).toHaveBeenCalledOnce();
  });

  it("says a file's size and state on its chip", async () => {
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    fireEvent.drop(screen.getByTestId("composer"), { dataTransfer: { files: [new File(["x".repeat(2048)], "plan.pdf", { type: "application/pdf" })], types: ["Files"] } });
    const chip = (await screen.findByText("plan.pdf")).closest("li")!;
    expect(chip).toHaveTextContent("2 kB");
    expect(chip).toHaveTextContent("Uploading…");
  });

  it("holds the reasoning effort as a chip, with no separate select row", () => {
    wrap(<AskThread id="c1" conversation={{ ...two, effort: "high" } as never} />);
    expect(screen.queryByRole("combobox", { name: "Reasoning effort" })).toBeNull();
    const chip = screen.getByRole("button", { name: /^Mode: Custom/ });
    expect(screen.getByTestId("composer")).toContainElement(chip);
  });

  it("chooses an effort level on Enter, and Enter on a level never sends the message being written", () => {
    const onSend = vi.fn();
    const onChange = vi.fn();
    wrap(<Composer onSend={onSend} tools={<ModeChip models={undefined} model={null} effort={null} onChange={onChange} />} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "half-written draft" } });
    fireEvent.click(screen.getByRole("button", { name: "Mode: Balanced" }));
    const high = screen.getByRole("menuitemradio", { name: "High" });
    // `fireEvent` answers false when the default action (here the form's implicit submission) is prevented.
    expect(fireEvent.keyDown(high, { key: "Enter" }), "Enter on a level must not submit the composer").toBe(false);
    expect(onChange).toHaveBeenCalledExactlyOnceWith({ effort: "high" });
    expect(screen.queryByRole("menuitemradio", { name: "High" }), "the levels close once one is chosen").toBeNull();
    expect(onSend).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Message")).toHaveValue("half-written draft");
  });

  it("moves between effort levels with the arrows without choosing any, and chooses the focused one on Enter", () => {
    const onChange = vi.fn();
    wrap(<ModeChip models={undefined} model={null} effort={null} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "Mode: Balanced" }));
    const current = screen.getByRole("menuitemradio", { name: "Default" });
    expect(current).toHaveAttribute("aria-checked", "true");
    expect(current, "Tab reaches the level in force, and only it").toHaveAttribute("tabindex", "0");
    current.focus();
    fireEvent.keyDown(current, { key: "ArrowDown" });
    expect(screen.getByRole("menuitemradio", { name: "Auto" })).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(screen.getByRole("menuitemradio", { name: "Low" })).toHaveFocus();
    expect(onChange, "an arrow only moves the focus: it saves nothing").not.toHaveBeenCalled();
    expect(screen.getAllByRole("menuitemradio"), "and the levels stay open").toHaveLength(6);
    fireEvent.keyDown(document.activeElement!, { key: "ArrowUp" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowUp" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowUp" });
    expect(screen.getByRole("menuitemradio", { name: "Max" }), "the arrows wrap around").toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    fireEvent.keyDown(document.activeElement!, { key: "Enter" });
    expect(onChange).toHaveBeenCalledExactlyOnceWith({ effort: "low" });
    expect(screen.queryByRole("menuitemradio"), "the levels close once one is chosen").toBeNull();
  });

  it("sends only from the text: Enter in another field of the box does not submit it", () => {
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} tools={<input type="checkbox" aria-label="Another control" />} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "half-written draft" } });
    expect(fireEvent.keyDown(screen.getByRole("checkbox", { name: "Another control" }), { key: "Enter" })).toBe(false);
    expect(fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" })).toBe(false);
    expect(onSend).toHaveBeenCalledExactlyOnceWith("half-written draft");
  });

  it("takes a file dropped anywhere on the thread, not only on the box", async () => {
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    wrap(<AskThread id="c1" conversation={two as never} />);
    const answer = screen.getAllByTestId("answer")[0]!;
    fireEvent.drop(answer, { dataTransfer: { files: [new File(["a"], "notes.md", { type: "text/markdown" })], types: ["Files"] } });
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("notes.md")).toBeInTheDocument();
  });

  it("takes a file pasted on the thread outside the box, and only once when pasted in the box", async () => {
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    wrap(<AskThread id="c1" conversation={two as never} />);
    const file = new File(["a"], "shot.md", { type: "text/markdown" });
    fireEvent.paste(screen.getAllByRole("button", { name: "Copy" })[0]!, { clipboardData: { files: [file], getData: () => "" } });
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1));
    fireEvent.paste(screen.getByLabelText("Message"), { clipboardData: { files: [new File(["b"], "two.md", { type: "text/markdown" })], getData: () => "" } });
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(2));
  });
});

describe("a file pasted while the focus is outside the thread", () => {
  // In a browser a paste goes to the focused element: after a click on an answer's text, that is the page's
  // <main> or the body, outside the thread. `e2e-assistants/assistants.spec.ts` proves it in Chromium.
  const paste = (target: Element, name: string, text = "") =>
    fireEvent.paste(target, { clipboardData: { files: [new File(["a"], name, { type: "text/markdown" })], getData: () => text } });

  it("goes to the box when the thread is the page's own (in <main>)", async () => {
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    const main = document.body.appendChild(document.createElement("main"));
    const { unmount } = wrap(
      <>
        <h1>Rates</h1>
        <AskThread id="c1" conversation={two as never} />
      </>,
      main,
    );
    paste(document.body, "shot.md");
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("shot.md")).toBeInTheDocument();
    expect(paste(screen.getByRole("heading", { name: "Rates", level: 1 }), "heading.md"), "a paste on the page's text is the page's thread's").toBe(false);
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(2));
    unmount();
    main.remove();
  });

  it("is not taken by the side panel's thread when it is aimed at the page under it", async () => {
    // The Ask panel stays open over every page: a file pasted on that page is not the panel's discussion's.
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    const main = document.body.appendChild(document.createElement("main"));
    main.tabIndex = -1;
    main.innerHTML = "<h1>Assistants</h1><p>Plain text of the page.</p>";
    const aside = document.body.appendChild(document.createElement("aside"));
    aside.tabIndex = -1;
    const { unmount } = wrap(<AskThread id="c1" conversation={two as never} />, aside);
    expect(paste(main, "meant-for-page.md"), "the page's <main> keeps its paste").toBe(true);
    expect(paste(main.querySelector("p")!, "meant-for-text.md"), "and its text").toBe(true);
    expect(paste(document.body, "on-body.md"), "the body is the page's, not the panel's").toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
    // aimed inside the panel (its frame, outside the thread), it is the panel's discussion's
    expect(paste(aside, "in-panel.md")).toBe(false);
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("in-panel.md")).toBeInTheDocument();
    unmount();
    main.remove();
    aside.remove();
  });

  it("is taken by one thread only when two are mounted", async () => {
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    const main = document.body.appendChild(document.createElement("main"));
    const aside = document.body.appendChild(document.createElement("aside"));
    const page = wrap(<AskThread id="c1" conversation={two as never} />, main);
    const panel = wrap(<AskThread id="c2" conversation={{ ...two, id: "c2" } as never} />, aside);
    paste(within(aside).getAllByTestId("answer")[0]!, "panel.md");
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(1));
    expect(mocks.uploadConversationFile.mock.calls[0]![0]).toBe("c2");
    paste(main, "page.md");
    await waitFor(() => expect(mocks.uploadConversationFile).toHaveBeenCalledTimes(2));
    expect(mocks.uploadConversationFile.mock.calls[1]![0]).toBe("c1");
    page.unmount();
    panel.unmount();
    main.remove();
    aside.remove();
  });

  it("stays in another field of the page, and a paste that carries text is left to the browser", async () => {
    mocks.uploadConversationFile.mockImplementation(() => new Promise(() => undefined));
    const search = document.createElement("input");
    document.body.appendChild(search);
    const { unmount } = wrap(<AskThread id="c1" conversation={two as never} />);
    expect(paste(search, "into-search.md"), "the field keeps its paste").toBe(true);
    expect(paste(document.body, "cells.png", "a\tb"), "text plus an image is the text's").toBe(true);
    unmount();
    expect(paste(document.body, "after.md"), "once the thread is gone, nothing listens").toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(mocks.uploadConversationFile).not.toHaveBeenCalled();
    search.remove();
  });
});

describe("while an answer streams", () => {
  it("shows a typing indicator until the first words, then the words", async () => {
    let push: (chunk: string) => void = () => undefined;
    let finish: () => void = () => undefined;
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, h: Record<string, (x: unknown) => void>) => {
      push = h.onDelta!;
      await new Promise<void>((resolve) => (finish = resolve));
      h.onDone!({ status: "completed" });
    });
    wrap(<AskThread id="c1" conversation={{ ...summary, messages: [] } as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "why?" } });
    fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    expect(await screen.findByTestId("typing")).toHaveTextContent("Thinking…");
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    await act(async () => push("Rates"));
    expect(screen.queryByTestId("typing")).toBeNull();
    expect(screen.getByTestId("answer-live")).toHaveTextContent("Rates");
    await act(async () => finish());
  });

  it("offers a way back to the end once the person scrolls up, and takes them there", async () => {
    const box = document.createElement("div");
    box.style.overflowY = "auto";
    document.body.appendChild(box);
    let top = 0;
    Object.defineProperty(box, "scrollHeight", { configurable: true, value: 1000 });
    Object.defineProperty(box, "clientHeight", { configurable: true, value: 400 });
    Object.defineProperty(box, "scrollTop", { configurable: true, get: () => top, set: (v: number) => (top = v) });
    box.scrollTo = ((options: ScrollToOptions) => (top = options.top ?? top)) as typeof box.scrollTo;
    wrap(<AskThread id="c1" conversation={two as never} />, box);
    expect(screen.queryByRole("button", { name: "Go to the latest message" })).toBeNull();
    top = 100;
    fireEvent.scroll(box);
    fireEvent.click(await screen.findByRole("button", { name: "Go to the latest message" }));
    expect(top).toBe(1000);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Go to the latest message" })).toBeNull());
    box.remove();
  });
});

describe("an answer's text, set for reading", () => {
  it("gives a table a header band, zebra rows and its own scroll", () => {
    render(<MarkdownView prose text={"| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |"} />);
    const table = screen.getByRole("table");
    expect(table.parentElement).toHaveClass("overflow-x-auto");
    expect(screen.getAllByRole("row")[2]).toHaveClass("even:bg-surface-muted/50");
  });

  it("gives a code block its language and a Copy button", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<MarkdownView prose text={"```bash\nmake test\n```"} />);
    expect(screen.getByText("bash")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    expect(writeText).toHaveBeenCalledWith("make test");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("leaves the other screens' markdown as it was", () => {
    render(<MarkdownView text={"```bash\nmake test\n```"} />);
    expect(screen.queryByRole("button", { name: "Copy code" })).toBeNull();
  });
});

describe("the page around the discussion", () => {
  it("gives an open discussion the whole width of a small screen, with a way back to the list", async () => {
    const { default: AskLayout } = await import("@/app/ask/layout");
    const { ConversationView } = await import("@/components/assistants/conversation-view");
    mocks.conversation.mockResolvedValue(two);
    const { container } = wrap(
      <AskLayout>
        <ConversationView id="c1" />
      </AskLayout>,
    );
    // The list is a column from 1024 px and a drawer below (S63-90).
    expect(container.querySelector("aside")).toHaveClass("hidden", "lg:flex");
    expect(await screen.findByRole("heading", { level: 1, name: "Rates" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All conversations" })).toHaveClass("lg:hidden");
  });
});
