/**
 * A partner's page and the app's shell (S112-41, ADR 0391 point 6): what the relay refuses before anything is
 * asked, what the platform's sheet shows and sends, and when the blocks are drawn instead. The browsers' own part
 * (a real frame, an opaque origin, a real press) is `e2e-pages/app-page.spec.ts`.
 */
import type { AppBlock, AppCard, AppChoice, AppScreen, MyApp } from "@tranibor/contracts/api";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { AppPage, ASKS_WITHIN_MS, forgetStrikes } from "@/components/apps/app-page";
import { Sheet } from "@/components/apps/blocks/parts";
import { ARMED_AFTER_MS, marked, toSend } from "@/components/apps/confirm-sheet";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { AppMessagesProvider, loadAppMessages } from "@/lib/apps/i18n";
import { AppRelay, checked, forgetOpens, LIMITS, type Known, type PageHost } from "@/lib/apps/page-relay";

/** A test makes no trusted event: the press's trust is stood in for, and its refusal is tested on its own. */
const press = vi.hoisted(() => ({ trusted: true }));
vi.mock("@/lib/apps/page-relay", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/apps/page-relay")>()),
  realPress: () => press.trusted,
}));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useRouter: () => router,
}));
vi.mock("@/components/apps/registry", () => ({
  BlockView: ({ block }: { block: AppBlock }) => <p data-testid="block">{block.id}</p>,
}));

await loadAppMessages("en");

const known = (): Known => ({
  blocks: new Set(["to-send", "dictate"]),
  screens: new Set(["reminders", "today"]),
  items: new Map([["w1", new Map([["to-send", new Set(["f1"])]])]]),
});
const code = (data: unknown, ports: MessagePort[] = []) => {
  const said = checked(data, ports, known());
  return said.ok ? "ok" : said.code;
};

describe("a message of the page", () => {
  it("is one of the five kinds, with the keys of its kind, on what this channel was given", () => {
    expect(code({ id: 1, kind: "block", block: "to-send", cursor: "c" })).toBe("ok");
    expect(code({ id: 1, kind: "file", item: "w1", file: "f1" })).toBe("ok");
    expect(code({ id: 1, kind: "decide", block: "to-send", item: "w1", choice: "send", values: { message: "x", n: 2, b: true } })).toBe("ok");
    expect(code({ id: 1, kind: "start", block: "dictate", values: {} })).toBe("ok");
    expect(code({ id: 1, kind: "open", screen: "today" })).toBe("ok");

    expect(code({ id: 1, kind: "fetch", url: "https://example.org" })).toBe("unknown_kind");
    expect(code({ id: 1, kind: "block", block: "another-screens" })).toBe("unknown_block");
    expect(code({ id: 1, kind: "block", block: "../me" })).toBe("unknown_block");
    expect(code({ id: 1, kind: "start", block: "another-screens" })).toBe("unknown_block");
    expect(code({ id: 1, kind: "file", item: "w2", file: "f1" })).toBe("unknown_item");
    expect(code({ id: 1, kind: "file", item: "w1", file: "f2" })).toBe("unknown_item");
    expect(code({ id: 1, kind: "decide", block: "to-send", item: "w2", choice: "send" })).toBe("unknown_item");
    expect(code({ id: 1, kind: "decide", block: "dictate", item: "w1", choice: "send" })).toBe("unknown_item");
    expect(code({ id: 1, kind: "open", screen: "admin" })).toBe("unknown_screen");
    expect(code({ id: 1, kind: "open", screen: "today", href: "https://example.org" })).toBe("malformed");
    expect(code({ id: 1, kind: "block", block: "to-send", cursor: 3 })).toBe("malformed");
    expect(code({ id: 1, kind: "decide", block: "to-send", item: "w1", choice: "../x" })).toBe("malformed");
    expect(code({ id: 1, kind: "decide", block: "to-send", item: "w1" })).toBe("malformed");
    // A page cannot say who pressed, or what the person read.
    expect(code({ id: 1, kind: "decide", block: "to-send", item: "w1", choice: "send", seen: "s" })).toBe("malformed");
    expect(code({ id: 1, kind: "decide", block: "to-send", item: "w1", choice: "send", drawn_by: "blocks" })).toBe("malformed");
  });

  it("is a plain object with an id, holds flat values, transfers nothing and is bounded", () => {
    expect(code("block")).toBe("malformed");
    expect(code({ kind: "open", screen: "today" })).toBe("malformed");
    expect(code({ id: 1.5, kind: "open", screen: "today" })).toBe("malformed");
    expect(code({ id: 1, kind: "open", screen: "today" }, [new MessageChannel().port1])).toBe("ports");
    for (const values of [[], "x", { a: { b: 1 } }, { a: [1] }, { a: null }, { a: Number.NaN }, { a: new Date() }]) {
      expect(code({ id: 1, kind: "start", block: "dictate", values })).toBe("malformed");
    }
    expect(code({ id: 1, kind: "start", block: "dictate", values: { a: "x".repeat(LIMITS.messageBytes) } })).toBe("too_large");
  });
});

const settle = (ms = LIMITS.settleMs * 4) => new Promise((done) => setTimeout(done, ms));

function aChannel(over: Partial<PageHost> = {}) {
  const asked: string[] = [];
  const host: PageHost = {
    block: async (block) => (asked.push(`block ${block}`), { id: block, type: "decisions", cards: [] }),
    file: async () => (asked.push("file"), new Blob(["x"])),
    decide: async () => (asked.push("decide"), {}),
    start: async () => (asked.push("start"), {}),
    open: (to) => void asked.push(`open ${to}`),
    ...over,
  };
  const channel = new MessageChannel();
  const closed = vi.fn();
  const relay = new AppRelay(channel.port1, known(), () => host, closed);
  const heard: Record<string, unknown>[] = [];
  channel.port2.onmessage = (event) => heard.push(event.data as Record<string, unknown>);
  return { relay, page: channel.port2, heard, asked, closed };
}

describe("the relay", () => {
  beforeEach(forgetOpens);

  it("asks nothing for a refused message, and closes after too many", async () => {
    const { page, heard, asked, relay, closed } = aChannel();
    page.postMessage({ id: 1, kind: "block", block: "another-screens" });
    page.postMessage({ id: 2, kind: "file", item: "never-given", file: "f1" });
    for (let id = 3; id <= LIMITS.refusals; id += 1) page.postMessage({ id, kind: "subscribe" });
    await vi.waitFor(() => expect(relay.closed).toBe("refused"));
    expect(closed).toHaveBeenCalledWith("refused");
    expect(asked).toEqual([]);
    expect(heard[0]).toMatchObject({ id: 1, ok: false, error: { code: "unknown_block" } });
    expect(heard[1]).toMatchObject({ id: 2, ok: false, error: { code: "unknown_item" } });
  });

  it("closes on a flood before anything of it is asked", async () => {
    const { page, heard, asked, relay } = aChannel();
    for (let id = 1; id <= 50; id += 1) page.postMessage({ id, kind: "block", block: "to-send" });
    await vi.waitFor(() => expect(relay.closed).toBe("flood"));
    await settle();
    expect(asked).toEqual([]);
    expect(heard).toEqual([{ closed: "flood" }]);
  });

  it("gives an item only once a block gave it, and goes on reading while the person is asked", async () => {
    const card = { item: "w9", documents: [{ id: "d9", name: "a.pdf", media_type: "application/pdf", bytes: 1 }] } as unknown as AppCard;
    const { page, heard, asked } = aChannel({
      block: async (block) => ({ id: block, type: "decisions", cards: [card] }),
      decide: () => new Promise(() => {}),
    });
    page.postMessage({ id: 1, kind: "file", item: "w9", file: "d9" });
    await vi.waitFor(() => expect(heard).toHaveLength(1));
    expect(heard[0]).toMatchObject({ ok: false, error: { code: "unknown_item" } });
    page.postMessage({ id: 2, kind: "block", block: "to-send" });
    await vi.waitFor(() => expect(heard).toHaveLength(2));
    page.postMessage({ id: 3, kind: "decide", block: "to-send", item: "w9", choice: "send" });
    page.postMessage({ id: 4, kind: "file", item: "w9", file: "d9" });
    await vi.waitFor(() => expect(heard).toHaveLength(3));
    expect(heard[2]).toMatchObject({ id: 4, ok: true });
    expect(asked).toEqual(["file"]);
  });

  it("does not let two pages send the person back and forth for ever", async () => {
    const { page, heard, asked } = aChannel();
    for (let id = 1; id <= LIMITS.opensPerMinute + 1; id += 1) {
      page.postMessage({ id, kind: "open", screen: "today" });
      await vi.waitFor(() => expect(heard).toHaveLength(id));
    }
    expect(asked).toHaveLength(LIMITS.opensPerMinute);
    expect(heard.at(-1)).toMatchObject({ ok: false, error: { code: "too_many" } });
  });
});

describe("what the sheet shows", () => {
  it("draws every character that hides or turns text, and keeps an emoji's own", () => {
    const codes = (text: string) => marked(text).flatMap((part) => (typeof part === "string" ? [] : [part.code]));
    expect(codes("a\u202Eb\u202Cc\u200Bd\re\tf\uFEFFg\u00ADh\u2066i")).toEqual([
      "U+202E", "U+202C", "U+200B", "U+000D", "U+0009", "U+FEFF", "U+00AD", "U+2066",
    ]);
    expect(codes("tag\u{E0041} blank\u2800 filler \u3164 sep\u2028")).toEqual(["U+E0041", "U+2800", "U+3164", "U+2028"]);
    expect(codes("\u{1F468}\u200D\u{1F469} ❤\uFE0F \u{1F44D}\u{1F3FD}\nélan")).toEqual([]);
    expect(codes("a\uFE0Fb\u200Dc")).toEqual(["U+FE0F", "U+200D"]);
    expect(marked("one\ntwo")).toEqual(["one\ntwo"]);
  });

  it("sends an emptied text as empty, never the card's words in its place", () => {
    const form = { properties: { message: { type: "string" }, days: { type: "number" } } };
    expect(toSend(form, { message: "Card", days: 3 }, {})).toEqual({ sent: { message: "" }, stuck: ["days"] });
    expect(toSend(form, {}, {})).toEqual({ sent: {}, stuck: [] });
  });
});

const app: MyApp = {
  org: "acme",
  slug: "field-desk",
  name: "Field desk",
  customer: "North workshop",
  partner: "Partner Co",
  language: "en",
  currency: "EUR",
  time_zone: "Europe/Paris",
  version: "1.0.0",
  digest: "d",
  role: "owner",
  screens: [{ id: "reminders", title: "Reminders", tab: true, page: true, waiting: 1 }],
  features: ["pages"],
};
const screenDto: AppScreen = {
  id: "reminders",
  title: "Reminders",
  read_at: "2026-12-29T10:00:00Z",
  blocks: [
    { id: "to-send", type: "decisions" },
    { id: "dictate", type: "start" },
  ],
};
const send: AppChoice = {
  id: "send",
  label: "Send",
  tone: "primary",
  done: "Sent",
  needs_reason: false,
  form: {
    type: "object",
    required: ["message"],
    properties: { message: { type: "string", title: "Message", format: "multiline" }, times: { type: "number", title: "Times" } },
  },
  values: { message: "A kind reminder." },
};
const card = (over: Partial<AppCard> = {}): AppCard => ({
  item: "w1",
  title: "Camille",
  status: "waiting",
  seen: "seen-1",
  request_id: "r1",
  choices: [send],
  ...over,
});

/** The page's end: the shell's frame holds one frame, whose window asks for a channel. */
async function framed(): Promise<{ frame: HTMLIFrameElement; page: MessagePort; heard: Record<string, unknown>[]; hello: Record<string, unknown> }> {
  const frame = (await screen.findByTestId("app-page-frame")) as HTMLIFrameElement;
  await act(async () => {}); // the listener is added once the address is drawn
  const outer = document.createElement("iframe");
  document.body.append(outer);
  const source = outer.contentWindow!;
  Object.defineProperty(frame, "contentWindow", { configurable: true, value: { length: 1, 0: source } });
  const answer = vi.spyOn(source, "postMessage").mockImplementation(() => undefined);
  await act(async () => {
    window.dispatchEvent(new MessageEvent("message", { data: { tranibor: "app", ask: "channel", version: 1 }, source }));
  });
  const [hello, , ports] = answer.mock.calls[0]! as unknown as [Record<string, unknown>, string, MessagePort[]];
  const page = ports[0]!;
  const heard: Record<string, unknown>[] = [];
  page.onmessage = (event) => heard.push(event.data as Record<string, unknown>);
  return { frame, page, heard, hello };
}

describe("a sheet that closes", () => {
  it("gives the keyboard back to a button, and not to a frame", () => {
    const button = document.body.appendChild(document.createElement("button"));
    const frame = document.body.appendChild(document.createElement("iframe"));
    for (const [held, back] of [
      [button, button],
      [frame, document.body],
    ] as const) {
      held.focus();
      expect(document.activeElement).toBe(held);
      const sheet = render(<Sheet title="Check">text</Sheet>);
      expect(screen.getByRole("dialog")).toHaveFocus();
      sheet.unmount();
      expect(document.activeElement).toBe(back);
    }
    button.remove();
    frame.remove();
  });
});

describe("a partner's page in the shell", () => {
  let decide: MockInstance<typeof appApi.decide>;
  let item: MockInstance<typeof appApi.item>;

  beforeEach(() => {
    press.trusted = true;
    forgetStrikes();
    window.sessionStorage.clear();
    vi.spyOn(appApi, "openPage").mockResolvedValue({ url: "https://pages.example.net/s/t", expires_at: "2026-12-29T10:05:00Z", library: "1.0.0" });
    vi.spyOn(appApi, "block").mockImplementation(async (_o, _a, _s, block) => ({ id: block, type: "decisions", cards: [card()] }));
    item = vi.spyOn(appApi, "item").mockImplementation(async () => card());
    decide = vi.spyOn(appApi, "decide").mockResolvedValue({ card: card({ status: "done", choices: [] }) });
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.restoreAllMocks();
    document.body.innerHTML = "";
  });

  const view = () =>
    render(
      <AppMessagesProvider language="en">
        <AppPage org="acme" app={app} screen={screenDto} />
      </AppMessagesProvider>,
    );
  /** The page reads its block, then asks for the decision. */
  async function asking(values?: Record<string, unknown>) {
    view();
    const channel = await framed();
    await act(async () => channel.page.postMessage({ id: 1, kind: "block", block: "to-send" }));
    await waitFor(() => expect(channel.heard).toHaveLength(1));
    const ask = (id: number) =>
      act(async () => channel.page.postMessage({ id, kind: "decide", block: "to-send", item: "w1", choice: "send", ...(values ? { values } : {}) }));
    await ask(2);
    return { ...channel, ask };
  }
  const button = () => screen.getByRole("button", { name: "Send" });
  const armed = () => waitFor(() => expect(button()).toBeEnabled(), { timeout: ARMED_AFTER_MS + 2000 });

  it("frames the page and tells it what it is shown", async () => {
    view();
    const { frame, hello } = await framed();
    expect(frame.getAttribute("src")).toBe("https://pages.example.net/s/t?mode=light");
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts allow-same-origin");
    expect(hello).toMatchObject({ tranibor: "app", answer: "channel", available: true, language: "en", screen: "reminders", features: ["pages"] });
  });

  it("shows the card of now and what will be sent, marked, and sends it once by one press", async () => {
    const { frame, heard } = await asking({ message: "Pay \u202E999 EUR" });
    const sheet = await screen.findByRole("dialog", { name: "Check before it leaves" });
    expect(item).toHaveBeenCalledWith("acme", "field-desk", "w1", { screen: "reminders", block: "to-send" });
    expect(frame.hasAttribute("inert")).toBe(true);
    await waitFor(() => expect(sheet.contains(document.activeElement)).toBe(true)); // given once it is drawn
    expect(screen.getByTestId("sheet-sent")).toHaveTextContent("Pay U+202E999 EUR");
    expect(screen.getByTestId("sheet-sent").textContent).not.toContain("\u202E");
    expect(sheet).toHaveTextContent("Not what the card says");
    // The button does nothing at first: a press meant for the page.
    expect(button()).toBeDisabled();
    fireEvent.click(button());
    expect(decide).not.toHaveBeenCalled();
    await armed();
    await act(async () => fireEvent.click(button()));
    expect(decide).toHaveBeenCalledTimes(1);
    expect(decide.mock.calls[0]![3]).toEqual({
      screen: "reminders", block: "to-send", choice: "send", request_id: "r1", seen: "seen-1",
      values: { message: "Pay \u202E999 EUR" }, attested: false, drawn_by: "page",
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("status")).toHaveTextContent("Sent");
    await waitFor(() => expect(heard.some((said) => said.id === 2 && said.ok === true)).toBe(true));
  });

  it("sends what the person made of it, and no mark for what is the card's own", async () => {
    await asking();
    await screen.findByRole("dialog");
    expect(screen.getByRole("dialog")).not.toHaveTextContent("Not what the card says");
    fireEvent.change(screen.getByRole("textbox", { name: "Message" }), { target: { value: "My own words" } });
    expect(screen.getByTestId("sheet-sent")).toHaveTextContent("My own words");
    await armed();
    await act(async () => fireEvent.click(button()));
    expect(decide.mock.calls[0]![3]).toMatchObject({ values: { message: "My own words" } });
  });

  it("gets nothing from a press no person made", async () => {
    await asking();
    await screen.findByRole("dialog");
    await armed();
    press.trusted = false;
    await act(async () => fireEvent.click(button()));
    expect(decide).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("refuses, with no sheet, a value the form cannot show as it is, a choice the card does not offer now", async () => {
    const { heard } = await asking({ times: "three" });
    await waitFor(() => expect(heard).toHaveLength(2));
    expect(heard[1]).toMatchObject({ id: 2, ok: false, error: { code: "invalid" } });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("refuses a decision on a card that no longer waits", async () => {
    item.mockResolvedValue(card({ status: "working", choices: [] }));
    const { heard } = await asking();
    await waitFor(() => expect(heard).toHaveLength(2));
    expect(heard[1]).toMatchObject({ ok: false, error: { code: "not_offered" } });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("asks once at a time, and after three refusals covers the frame until the person presses", async () => {
    const { ask, heard, frame } = await asking();
    await screen.findByRole("dialog");
    await ask(3);
    await ask(4);
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
    await waitFor(() => expect(heard.filter((said) => said.ok === false)).toHaveLength(2));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Cancel" })));
    expect(screen.getByText("This page keeps asking. Continue?")).toBeInTheDocument();
    expect(frame.hasAttribute("inert")).toBe(true);
    await ask(5);
    await waitFor(() => expect(heard.find((said) => said.id === 5)).toMatchObject({ error: { code: "paused" } }));
    expect(screen.queryByRole("dialog")).toBeNull();
    press.trusted = false;
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText("This page keeps asking. Continue?")).toBeInTheDocument();
    press.trusted = true;
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await ask(6);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows the card again when it changed, and sends only after a new press", async () => {
    decide.mockRejectedValueOnce(
      new ApiError(409, { title: "Conflict", code: "changed_since", card: card({ seen: "seen-2", title: "Camille Martin" }) } as never),
    );
    await asking();
    await screen.findByRole("dialog");
    await armed();
    await act(async () => fireEvent.click(button()));
    expect(screen.getByRole("dialog")).toHaveTextContent("Camille Martin");
    expect(screen.getByRole("alert")).toHaveTextContent("This changed. Look again");
    expect(button()).toBeDisabled();
    await armed();
    await act(async () => fireEvent.click(button()));
    expect(decide.mock.calls[1]![3]).toMatchObject({ seen: "seen-2" });
  });

  it("starts work from the sheet too, with one key", async () => {
    const start = vi.spyOn(appApi, "start").mockResolvedValue({ item: "w2", done: "On its way", screen: null });
    vi.mocked(appApi.block).mockImplementation(async () => ({
      id: "dictate",
      type: "start",
      start: { label: "Prepare the quote", photos: 0, form: { type: "object", properties: { client: { type: "string", title: "Client" } } } },
    }));
    view();
    const channel = await framed();
    await act(async () => channel.page.postMessage({ id: 1, kind: "start", block: "dictate", values: { client: "Lefort" } }));
    await screen.findByRole("dialog");
    const press_ = () => screen.getByRole("button", { name: "Prepare the quote" });
    await waitFor(() => expect(press_()).toBeEnabled(), { timeout: 3000 });
    await act(async () => fireEvent.click(press_()));
    expect(start.mock.calls[0]!.slice(0, 3)).toEqual(["acme", "field-desk", { screen: "reminders", block: "dictate", values: { client: "Lefort" } }]);
    expect(start.mock.calls[0]![3]).toMatch(/^[0-9a-f]{32}$/);
    await waitFor(() => expect(channel.heard.find((said) => said.id === 1)).toMatchObject({ ok: true, value: { item: "w2" } }));
  });

  it("draws the blocks when pages are off", async () => {
    vi.mocked(appApi.openPage).mockRejectedValue(new ApiError(409, { title: "Conflict", code: "pages_off" } as never));
    view();
    await waitFor(() => expect(screen.getAllByTestId("block")).toHaveLength(2));
    expect(screen.queryByTestId("app-page-frame")).toBeNull();
  });

  it("draws the blocks when the page has not asked for its channel in time", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    view();
    await screen.findByTestId("app-page-frame");
    await act(async () => {});
    await act(async () => void vi.advanceTimersByTime(ASKS_WITHIN_MS - 500));
    expect(screen.queryByTestId("block")).toBeNull();
    await act(async () => void vi.advanceTimersByTime(600));
    expect(screen.getAllByTestId("block")).toHaveLength(2);
  });

  it("draws the blocks on the person's ask, and keeps that for the screen", async () => {
    const first = view();
    await screen.findByTestId("app-page-frame");
    fireEvent.click(screen.getByRole("button", { name: "Simple view" }));
    expect(screen.getAllByTestId("block")).toHaveLength(2);
    first.unmount();
    vi.mocked(appApi.openPage).mockClear();
    view();
    expect(screen.getAllByTestId("block")).toHaveLength(2);
    expect(appApi.openPage).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Show the page" }));
    expect(await screen.findByTestId("app-page-frame")).toBeInTheDocument();
  });
});
