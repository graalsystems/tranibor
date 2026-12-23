// SPDX-License-Identifier: Apache-2.0
/** `@` names an object and `/` lists six gestures (S63-175, ADR 0361 §4 and §5). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerAssist } from "@/components/ask/assist/composer-assist";
import { AskThread } from "@/components/ask/ask-thread";
import { AskStart } from "@/components/ask/ask-start";
import { Composer } from "@/components/ask/composer";
import { handOver, takeHandOver } from "@/lib/ask-handoff";
import { LOCALE_KEY } from "@/lib/i18n";
import { mentionsIn, tokenOf, type Mention } from "@/lib/mentions";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { id: "u1", memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  search: vi.fn(),
  workItem: vi.fn(),
  openDiscussion: vi.fn(),
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("@/lib/search-api", async (original) => ({ ...(await original<typeof import("@/lib/search-api")>()), searchOrganisation: mocks.search }));
vi.mock("@/lib/ask-api", async (original) => ({ ...(await original<typeof import("@/lib/ask-api")>()), openDiscussion: mocks.openDiscussion }));
vi.mock("@/lib/api", async (original) => {
  const real = await original<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, workItem: mocks.workItem } };
});
vi.mock("@/lib/assistants-api", async (original) => {
  const real = await original<typeof import("@/lib/assistants-api")>();
  return {
    ...real,
    assistantsApi: { ...real.assistantsApi, conversation: mocks.conversation, conversationActions: mocks.conversationActions },
    streamTurn: mocks.streamTurn,
  };
});

const item: Mention = { kind: "work_item", ref: "w1", title: "ACME-12 Export the ledger" };
const project: Mention = { kind: "project", ref: "billing", title: "Billing API" };
const found = {
  q: "ac",
  groups: [
    { kind: "project", items: [{ kind: "project", key: "billing", title: "Billing API", detail: "billing" }], more: false },
    { kind: "work_item", items: [{ kind: "work_item", key: "w1", title: "Export the ledger", detail: "ACME-12 · Open", project: "billing" }], more: false },
    { kind: "agent", items: [{ kind: "agent", key: "acme-bot", title: "Acme bot" }], more: false },
  ],
};

function wrap(ui: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

const field = () => screen.getByLabelText<HTMLTextAreaElement>("Message");

/** Types `value` with the cursor at its end. */
function type(value: string) {
  fireEvent.focus(field());
  fireEvent.change(field(), { target: { value, selectionStart: value.length, selectionEnd: value.length } });
}

const press = (key: string, more: Record<string, unknown> = {}) => fireEvent.keyDown(field(), { key, ...more });
const options = () => within(screen.queryByTestId("composer-assist") ?? document.createElement("div")).queryAllByRole("option").map((o) => o.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  localStorage.clear();
  mocks.search.mockResolvedValue(found);
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.workItem.mockResolvedValue({ id: "w1", project_slug: "billing", tracker_key: "ACME-12" });
  mocks.streamTurn.mockResolvedValue(undefined);
});

describe("mention tokens", () => {
  it("are read from the object, and found only as whole words", () => {
    expect(tokenOf(item)).toBe("@ACME-12");
    expect(tokenOf(project)).toBe('@"Billing API"');
    expect(mentionsIn('see @ACME-12, then @"Billing API".', [item, project])).toEqual([item, project]);
    expect(mentionsIn("see @ACME-123 and me@ACME-12", [item])).toEqual([]);
  });
});

describe("@", () => {
  const box = (onSend = vi.fn()) => wrap(<Composer onSend={onSend} assist={ComposerAssist} />);

  it("searches the four kinds, and sends the reference with a readable token", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("status of @");
    expect(screen.getByRole("status")).toHaveTextContent("Type a name");
    type("status of @ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    expect(mocks.search).toHaveBeenCalledWith("acme", "ac", 5, expect.any(AbortSignal));
    expect(screen.queryByText("Acme bot")).toBeNull();
    expect(screen.getByText("Results: 2")).toHaveAttribute("aria-live", "polite");
    // The text field announces the list, and the arrows move in it.
    expect(field()).toHaveAttribute("role", "combobox");
    expect(field()).toHaveAttribute("aria-expanded", "true");
    expect(field()).toHaveAttribute("aria-autocomplete", "list");
    expect(field()).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
    press("ArrowDown");
    const chosen = within(screen.getByRole("listbox")).getAllByRole("option")[1]!;
    expect(chosen).toHaveAttribute("aria-selected", "true");
    expect(field()).toHaveAttribute("aria-activedescendant", chosen.id);
    press("Enter");
    expect(onSend).not.toHaveBeenCalled();
    expect(field()).toHaveValue("status of @ACME-12 ");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(field()).not.toHaveAttribute("role");
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("status of @ACME-12", { files: [], images: [], mentions: [item] });
  });

  it("does not send a mention whose token was removed", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Tab");
    expect(field()).toHaveValue('@"Billing API" ');
    type("never mind");
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("never mind");
  });

  it("does not open inside an address, closes on Escape alone, and takes a tap", async () => {
    box();
    type("write to jo@ac");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Escape");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    expect(field()).toHaveValue("@ac");
    type("@acm");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    type("@ac and @ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    fireEvent.click(within(screen.getByRole("listbox")).getAllByRole("option")[0]!);
    expect(field()).toHaveValue('@ac and @"Billing API" ');
  });

  it("never sends on Enter while the list is being filled", () => {
    const onSend = vi.fn();
    mocks.search.mockReturnValue(new Promise(() => undefined));
    box(onSend);
    type("@ac");
    press("Enter");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("never sends on Enter while it waits for a name, and never picks a result of the former words", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("ping @");
    press("Enter");
    expect(onSend).not.toHaveBeenCalled();
    type("ping @ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    type("ping @acz");
    press("Enter");
    expect(field()).toHaveValue("ping @acz");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("sends one object of a name when another of the same name left the text", async () => {
    const onSend = vi.fn();
    const base: Mention = { kind: "knowledge_base", ref: "kb", title: "Billing API" };
    wrap(<Composer onSend={onSend} assist={ComposerAssist} initialMentions={[base]} initial="" />);
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Enter");
    press("Enter");
    expect(onSend).toHaveBeenCalledWith('@"Billing API"', { files: [], images: [], mentions: [project] });
  });

  it("leaves the keys to an input method while it composes", async () => {
    box();
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Enter", { isComposing: true });
    expect(field()).toHaveValue("@ac");
  });

  it("says the eleventh object rather than dropping it", async () => {
    const many = Array.from({ length: 10 }, (_, i) => ({ kind: "project" as const, ref: `p${i}`, title: `p${i}` }));
    wrap(<Composer onSend={vi.fn()} assist={ComposerAssist} initialMentions={many} initial={many.map(tokenOf).join(" ")} />);
    const text = `${field().value} @ac`;
    type(text);
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Enter");
    expect(screen.getByRole("status")).toHaveTextContent("ten objects at most");
    expect(field()).toHaveValue(text);
  });

  it("opens nothing for a token the text already names", async () => {
    const onSend = vi.fn();
    wrap(<Composer onSend={onSend} assist={ComposerAssist} initialMentions={[item]} initial="see @ACME-12" focusOnMount />);
    await waitFor(() => expect(field()).toHaveFocus());
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("see @ACME-12", { files: [], images: [], mentions: [item] });
  });

  it("is written by the + menu, with a space before it when needed", () => {
    wrap(<Composer onSend={vi.fn()} assist={ComposerAssist} />);
    type("about");
    fireEvent.blur(field());
    fireEvent.focus(field());
    fireEvent.click(screen.getByTestId("plus-menu"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Mention an object" }));
    return waitFor(() => {
      expect(field()).toHaveValue("about @");
      expect(screen.getByRole("status")).toHaveTextContent("Type a name");
    });
  });

  it("keeps its mentions with the unsent text, and takes them back with a refused message", async () => {
    const onSend = vi.fn();
    const first = wrap(<Composer onSend={onSend} assist={ComposerAssist} kept="c9" />);
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Enter");
    first.unmount();
    wrap(<Composer onSend={onSend} assist={ComposerAssist} kept="c9" />);
    press("Enter");
    expect(onSend).toHaveBeenCalledWith('@"Billing API"', { files: [], images: [], mentions: [project] });
  });
});

describe("/", () => {
  function Box({ onSend = vi.fn() }: { onSend?: (text: string) => void }) {
    const [on, setOn] = useState(false);
    return <Composer onSend={onSend} assist={ComposerAssist} research={{ on, onChange: setOn }} />;
  }

  it("lists six gestures at the start of an empty message, filtered as one types", () => {
    wrap(<Box />);
    type("/");
    expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(6);
    type("/s");
    expect(options()).toEqual(["/summarySummarise "]);
  });

  it("stays plain text for a path, an unknown command, or later in a message", () => {
    const onSend = vi.fn();
    wrap(<Box onSend={onSend} />);
    for (const text of ["/home/x", "/nothing", "see /ticket"]) {
      type(text);
      expect(screen.queryByRole("listbox")).toBeNull();
    }
    type("/home/x");
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("/home/x");
  });

  it("writes a sentence without sending it, and Research only turns its switch on", () => {
    const onSend = vi.fn();
    wrap(<Box onSend={onSend} />);
    type("/blo");
    press("Enter");
    expect(field()).toHaveValue("What is blocked, and why?");
    expect(onSend).not.toHaveBeenCalled();
    type("/res");
    press("Enter");
    expect(field()).toHaveValue("");
    expect(screen.getByRole("button", { name: "Remove Research" })).toBeInTheDocument();
  });

  it("is said in the person's language, and an accent need not be typed", () => {
    localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<Box />);
    type("/resu");
    expect(options()).toEqual(["/résuméRésume "]); // lang: fr-ok
  });
});

describe("in a discussion", () => {
  const said = {
    id: "c1",
    org: "acme",
    title: "Ledger",
    status: "open",
    turns: 1,
    messages: [
      { role: "user", content: 'state of @ACME-12 and @"Billing API"\n\n[Objects this message is about. data]', mentions: [item, project] },
      { role: "assistant", content: "Open. @ACME-12 waits.", response: 1 },
    ],
  } as never;

  it("draws a mention of the person's bubble as a link, and leaves the answer alone", async () => {
    wrap(<AskThread id="c1" conversation={said} />);
    const bubble = screen.getByTestId("question");
    expect(screen.getByRole("link", { name: '@"Billing API"' })).toHaveAttribute("href", "/p/billing");
    await waitFor(() => expect(bubble.querySelector('a[href="/p/billing/items/w1"]')).toHaveTextContent("@ACME-12"));
    expect(bubble).not.toHaveTextContent("Objects this message");
    expect(screen.getByTestId("answer").querySelector("a")).toBeNull();
  });

  it("leaves a plain token when the work item cannot be read", async () => {
    mocks.workItem.mockRejectedValue(new Error("no"));
    wrap(<AskThread id="c1" conversation={said} />);
    await waitFor(() => expect(mocks.workItem).toHaveBeenCalled());
    expect(screen.getByTestId("question")).toHaveTextContent("state of @ACME-12");
    expect(screen.queryByRole("link", { name: "@ACME-12" })).toBeNull();
  });

  async function edit(value: string) {
    wrap(<AskThread id="c1" conversation={said} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const box = screen.getAllByLabelText<HTMLTextAreaElement>("Message")[0]!;
    fireEvent.change(box, { target: { value } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    return mocks.streamTurn.mock.calls[0]![4];
  }

  it("sends an edited question with the mentions its text still names", async () => {
    expect(await edit("only @ACME-12")).toMatchObject({ replaceLast: true, mentions: [item] });
  });

  it("says none when an edit removes the last one, so the server keeps none", async () => {
    expect(await edit("never mind")).toMatchObject({ replaceLast: true, mentions: [] });
  });

  it("opens the editor again on an edit the API refused, which then names only what it writes", async () => {
    const { ApiError } = await import("@/lib/api");
    const unwritten: Mention = { kind: "artifact", ref: "a9", title: "Elsewhere" };
    mocks.streamTurn.mockRejectedValueOnce(new ApiError(422, { code: "mention_unreadable" }));
    const messages = (said as { messages: { mentions?: Mention[] }[] }).messages.map((m, i) => (i === 0 ? { ...m, mentions: [item, unwritten] } : m));
    wrap(<AskThread id="c1" conversation={{ ...(said as object), messages } as never} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    const editor = () => screen.getAllByLabelText<HTMLTextAreaElement>("Message")[0]!;
    fireEvent.change(editor(), { target: { value: "a long new text on @ACME-12" } });
    fireEvent.keyDown(editor(), { key: "Enter" });
    await waitFor(() => expect(editor()).toHaveValue("a long new text on @ACME-12"));
    expect(mocks.streamTurn.mock.calls[0]![4]).toMatchObject({ mentions: [item, unwritten] });
    fireEvent.keyDown(editor(), { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(2));
    expect(mocks.streamTurn.mock.calls[1]![4]).toMatchObject({ replaceLast: true, mentions: [item] });
  });

  it("recalls a retried question with what it names, which the retry itself leaves to the server", async () => {
    mocks.streamTurn.mockReturnValue(new Promise(() => undefined));
    wrap(<AskThread id="c1" conversation={said} />);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalled());
    expect(mocks.streamTurn.mock.calls[0]![4].mentions).toBeUndefined();
    expect(await screen.findByRole("link", { name: '@"Billing API"' })).toBeInTheDocument();
  });

  it("gives a refused first message back with its mentions", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.streamTurn.mockRejectedValueOnce(new ApiError(422, { code: "mention_unreadable" }));
    handOver("c2", { text: "about @ACME-12", files: [], mentions: [item] });
    wrap(<AskThread id="c2" conversation={{ id: "c2", org: "acme", status: "open", turns: 0, messages: [] } as never} />);
    await waitFor(() => expect(field()).toHaveValue("about @ACME-12"));
    expect(screen.getByRole("alert")).toHaveTextContent("can no longer be read");
    fireEvent.keyDown(field(), { key: "Enter" });
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(2));
    for (const call of mocks.streamTurn.mock.calls) expect(call[4]).toMatchObject({ mentions: [item] });
  });
});

describe("on the home", () => {
  it("hands the mentions over to the discussion's first message", async () => {
    mocks.openDiscussion.mockResolvedValue({ id: "c3", messages: [] });
    wrap(<AskStart />);
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(2));
    press("Enter");
    press("Enter");
    await waitFor(() => expect(mocks.openDiscussion).toHaveBeenCalled());
    await waitFor(() => expect(takeHandOver("c3")).toMatchObject({ text: '@"Billing API"', mentions: [project] }));
  });
});
