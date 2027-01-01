// SPDX-License-Identifier: Apache-2.0
/** The blocks of a screen of an app (S112-31), drawn from the DTO alone, in the app's language. */
import type { AppBlock, AppCard, AppChoice, MyApp } from "@tranibor/contracts/api";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";
import { BlockView } from "@/components/apps/blocks/block-view";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { AppMessagesProvider, loadAppMessages } from "@/lib/apps/i18n";

await loadAppMessages("en");
await loadAppMessages("fr");

/** A press as a finger gives it: the element takes the focus, then the click. */
const press = (element: HTMLElement) =>
  act(async () => {
    element.focus();
    fireEvent.click(element);
  });
const userEvent = {
  click: press,
  dblClick: async (element: HTMLElement) => {
    await press(element);
    fireEvent.click(element);
  },
  type: async (element: HTMLElement, text: string) => {
    fireEvent.change(element, { target: { value: (element as HTMLInputElement).value + text } });
  },
  clear: async (element: HTMLElement) => {
    fireEvent.change(element, { target: { value: "" } });
  },
};
const key = (name: string, shiftKey = false) => fireEvent.keyDown(document.activeElement!, { key: name, shiftKey });

const app = (language: "en" | "fr" = "en"): MyApp => ({
  org: "acme",
  slug: "field-desk",
  name: "Field desk",
  customer: "North workshop",
  partner: "Partner Co",
  language,
  currency: "EUR",
  time_zone: "Europe/Paris",
  version: "1.0.0",
  digest: "d",
  role: "owner",
  screens: [{ id: "reminders", title: "Reminders", tab: true, page: false, waiting: 1 }],
  features: [],
});

const send: AppChoice = {
  id: "send",
  label: "Send",
  tone: "primary",
  done: "Sent",
  needs_reason: false,
  form: {
    type: "object",
    properties: { message: { type: "string", title: "Message", format: "multiline" } },
  },
  values: { message: "A kind reminder." },
};
const leave: AppChoice = { id: "leave", label: "Leave it", tone: "quiet", needs_reason: false };
const yes: AppChoice = { id: "ok", label: "Approve", tone: "primary", done: "Approved", needs_reason: false };

const card = (item: string, over: Partial<AppCard> = {}): AppCard => ({
  item,
  title: `Card ${item}`,
  status: "waiting",
  seen: `seen-${item}`,
  request_id: `request-${item}`,
  choices: [send, leave],
  ...over,
});

const decisions = (cards: AppCard[], over: Partial<AppBlock> = {}): AppBlock => ({
  id: "to-send",
  type: "decisions",
  title: "To send",
  cards,
  ...over,
});

const view = (block: AppBlock, language: "en" | "fr" = "en") =>
  render(
    <AppMessagesProvider language={language}>
      <main>
        <h1>Screen</h1>
        <BlockView org="acme" app={app(language)} screen="reminders" block={block} />
      </main>
    </AppMessagesProvider>,
  );

const done = (sent: AppCard): Awaited<ReturnType<typeof appApi.decide>> => ({
  card: { ...sent, status: "done", choices: [], request_id: null },
});
const problem = (status: number, code?: string, extra: object = {}) =>
  new ApiError(status, { title: "x", ...(code ? { code } : {}), ...extra });
/** Longer than the double tap the drawing ignores. */
const read = () => act(() => new Promise((resolve) => setTimeout(resolve, 450)));
const button = (name: string | RegExp) => screen.getByRole("button", { name });

let decide: MockInstance<typeof appApi.decide>;
beforeEach(() => {
  decide = vi.spyOn(appApi, "decide").mockImplementation(async (_o, _a, item) => done(card(item)));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const keys = () => decide.mock.calls.map((call) => call[4]);
const bodies = () => decide.mock.calls.map((call) => call[3]);

const WORDS = {
  en: { atLeast: /^at least €1,250\.50$/, today: "Today", tomorrow: "Tomorrow", more: "Show more", gone: "This is not ready yet." },
  fr: { atLeast: /^au moins 1\s250,50\s€$/, today: "Aujourd'hui", tomorrow: "Demain", more: "Voir plus", gone: "Ceci n'est pas encore prêt." }, // lang: fr-ok
} as const;

const day = (offset: number) => {
  const paris = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Paris" }).format(new Date());
  return new Date(Date.parse(`${paris}T12:00:00Z`) + offset * 86_400_000).toISOString().slice(0, 10);
};

describe.each(["en", "fr"] as const)("one block per type, in %s", (language) => {
  const words = WORDS[language];

  it("text: the Markdown of the DTO, without HTML, image or script address", () => {
    const { container } = view(
      {
        id: "a",
        type: "text",
        title: "About",
        text: "Some **bold** words.\n\n<img src=x onerror=alert(1)>\n\n![a picture](https://example.org/p.png) [call](tel:+33600000000) [bad](javascript:alert(1)) [here](/settings)",
      },
      language,
    );
    expect(screen.getByRole("heading", { name: "About" })).toBeInTheDocument();
    expect(container.querySelector("strong")).toHaveTextContent("bold");
    expect(container.querySelector("img, script, iframe")).toBeNull();
    expect(container).toHaveTextContent("<img src=x onerror=alert(1)>");
    const links = [...container.querySelectorAll("a")];
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["https://example.org/p.png", "tel:+33600000000"]);
    for (const a of links) expect(a).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("total: a large number, said as a minimum when partial", () => {
    view({ id: "t", type: "total", title: "Open", opens: "reminders", partial: true, value: { value: 1250.5, format: "money" } }, language);
    expect(screen.getByText(words.atLeast)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Reminders/ })).toHaveAttribute("href", "/a/acme/field-desk/s/reminders");
  });

  it("decisions: cards with the DTO's texts, and more by cursor", async () => {
    const more = vi.spyOn(appApi, "block").mockResolvedValue(decisions([card("2")], { next_cursor: null }));
    view(decisions([card("1", { subtitle: "Lyon" })], { next_cursor: "c1" }), language);
    expect(screen.getByRole("article", { name: "Card 1" })).toHaveTextContent("Lyon");
    await userEvent.click(button(words.more));
    expect(more).toHaveBeenCalledWith("acme", "field-desk", "reminders", "to-send", "c1");
    expect(await screen.findByRole("article", { name: "Card 2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: words.more })).toBeNull();
  });

  it("list: the block's own words when there is nothing", () => {
    view({ id: "l", type: "list", empty: "Nothing waits for you.", cards: [] }, language);
    expect(screen.getByText("Nothing waits for you.")).toBeInTheDocument();
  });

  it("agenda: by the day written, with today and tomorrow, never a UTC conversion", () => {
    view(
      {
        id: "g",
        type: "agenda",
        cards: [
          card("later", { date: "2031-03-04", choices: [] }),
          card("late", { date: `${day(1)}T23:30:00`, choices: [] }),
          card("now", { date: day(0), choices: [] }),
        ],
      },
      language,
    );
    const headings = screen.getAllByRole("heading").map((h) => h.textContent);
    expect(headings.filter((h) => h === words.today || h === words.tomorrow)).toEqual([words.today, words.tomorrow]);
    expect(headings.indexOf(words.tomorrow)).toBeLessThan(headings.indexOf("Card late"));
    expect(screen.getByRole("article", { name: "Card late" })).toHaveTextContent("23:30");
    expect(screen.getByRole("heading", { name: /2031/ })).toBeInTheDocument();
  });

  it("skips no heading level, with a block title or without", () => {
    const levels = () => [...document.querySelectorAll("h1,h2,h3")].map((h) => h.tagName);
    view(decisions([card("a")]), language);
    expect(levels()).toEqual(["H1", "H2", "H3"]);
    cleanup();
    view(decisions([card("a")], { title: undefined }), language);
    expect(levels()).toEqual(["H1", "H2"]);
    cleanup();
    view({ id: "g", type: "agenda", cards: [card("a", { date: day(0), choices: [] })] }, language);
    expect(levels()).toEqual(["H1", "H2", "H3"]);
  });

  it("says why a block is unavailable, and draws nothing of a type it does not know", () => {
    view({ id: "u", type: "list", unavailable: "workflow_missing" }, language);
    expect(screen.getByText(words.gone)).toBeInTheDocument();
    cleanup();
    view({ id: "z", type: "chart" as never, title: "Later" }, language);
    expect(screen.queryByText("Later")).toBeNull();
  });
});

describe("a card", () => {
  it("has real links, and says who has it when nobody may decide", () => {
    view(
      decisions([
        card("1", { phone: "+33 6 00 00 00 00", email: "a.person@example.org", status: "working" }),
        card("2", { status: "working", held: true }),
      ]),
    );
    const first = within(screen.getByRole("article", { name: "Card 1" }));
    expect(first.getByRole("link", { name: "+33 6 00 00 00 00" })).toHaveAttribute("href", "tel:+33600000000");
    expect(first.getByRole("link", { name: "a.person@example.org" })).toHaveAttribute("href", "mailto:a.person@example.org");
    expect(first.getByText("Being handled")).toBeInTheDocument();
    expect(first.queryByRole("button", { name: /Send/ })).toBeNull();
    expect(screen.getByRole("article", { name: "Card 2" })).toHaveTextContent("Waiting for Partner Co to check");
  });

  it("shows a long text in three lines until asked", async () => {
    view(decisions([card("1", { text: "word ".repeat(80) })]));
    const all = button("Read all");
    expect(all).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText(/word word/)).toHaveClass("line-clamp-3");
    await userEvent.click(all);
    expect(screen.getByText(/word word/)).not.toHaveClass("line-clamp-3");
  });

  it("shows hostile text as text, isolated and broken anywhere", () => {
    const hostile = `<img src=x onerror=alert(1)>‮evil${"a".repeat(4000)}`;
    const { container } = view(
      decisions([
        card("1", {
          title: hostile,
          subtitle: hostile,
          text: hostile,
          badge: { label: hostile, tone: "warn" },
          lines: [{ label: hostile, value: { value: hostile, format: "text" } }],
          phone: hostile,
          email: "a@example.org?bcc=b@example.org",
        }),
      ]),
    );
    expect(container.querySelector("img, script")).toBeNull();
    expect(container.querySelector('a[href^="mailto:"]')).toBeNull();
    const holders = [...container.querySelectorAll("article *")].filter((element) =>
      [...element.childNodes].some((n) => n.nodeType === 3 && n.textContent?.includes("aaaa")),
    );
    expect(holders.length).toBeGreaterThanOrEqual(6);
    for (const element of holders) {
      // Its own direction: a `bdi`, or `dir="auto"`. And a place to break, here or above.
      expect(element.closest("bdi, [dir=auto]"), element.outerHTML.slice(0, 80)).not.toBeNull();
      expect(element.closest('[class*="overflow-wrap:anywhere"]'), element.outerHTML.slice(0, 80)).not.toBeNull();
    }
  });

  it("does not loop on a line separator after a Markdown mark", () => {
    view({ id: "a", type: "text", text: "# a\u2028b\n\n- c\u2028d" });
    expect(screen.getByText(/b$/)).toBeInTheDocument();
  });

  it("opens a document and a photo through readAppItemFile, never as a page", async () => {
    const file = vi.spyOn(appApi, "itemFile").mockResolvedValue(new Blob(["<script>"], { type: "text/html" }));
    const made: Blob[] = [];
    URL.createObjectURL = vi.fn((blob: Blob) => (made.push(blob), `blob:${made.length}`));
    URL.revokeObjectURL = vi.fn();
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      expect(this.download).toBe("a_b_gpj.html");
    });
    view(
      decisions([
        card("1", {
          documents: [{ id: "f1", name: "a/b‮gpj.html", media_type: "text/html", bytes: 4 }],
          photos: [{ id: "f2", name: "wall.jpg", media_type: "image/jpeg", bytes: 4 }],
        }),
      ]),
    );
    await waitFor(() => expect(button("wall.jpg")).toBeEnabled());
    expect(file).toHaveBeenCalledWith("acme", "field-desk", "1", "f2", { screen: "reminders", block: "to-send" });
    await userEvent.click(button(/html$/));
    await waitFor(() => expect(clicked).toHaveBeenCalled());
    expect(made.at(-1)!.type).toBe("application/octet-stream");
    await userEvent.click(button("wall.jpg"));
    expect(screen.getByRole("dialog", { name: "wall.jpg" })).toBeInTheDocument();
    key("Escape");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button("wall.jpg")).toHaveFocus();
  });
});

describe("a decision", () => {
  it("opens the text in place, says what it does with it, and sends what is on screen", async () => {
    view(decisions([card("1")]));
    await userEvent.click(button("Send"));
    const field = screen.getByRole("textbox", { name: "Message" });
    expect(field).toHaveValue("A kind reminder.");
    expect(button("Send as written")).toBeInTheDocument();
    await userEvent.type(field, " Thank you.");
    await read();
    await userEvent.click(button("Send with your changes"));
    expect(bodies()[0]).toEqual({
      screen: "reminders",
      block: "to-send",
      choice: "send",
      request_id: "request-1",
      seen: "seen-1",
      values: { message: "A kind reminder. Thank you." },
      attested: false,
      drawn_by: "blocks",
    });
    expect(await screen.findByText("Sent")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("article")).toBeNull(), { timeout: 4000 });
  });

  it("test: a double tap on a choice with a text does not send it unread", async () => {
    view(decisions([card("1")]));
    await userEvent.dblClick(button("Send"));
    expect(decide).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "Message" })).toBeInTheDocument();
  });

  it("test: two quick presses make one request", async () => {
    let answer!: () => void;
    decide.mockImplementation(
      (_o, _a, item) => new Promise((resolve) => (answer = () => resolve(done(card(item, { choices: [yes] }))))),
    );
    view(decisions([card("1", { choices: [yes] })]));
    await userEvent.dblClick(button("Approve"));
    expect(button("Approve")).toBeDisabled();
    // "Sent" is said when the API answered, never before.
    expect(screen.queryByText("Approved")).toBeNull();
    await act(async () => answer());
    expect(decide).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("Approved")).toBeInTheDocument();
  });

  it("test: a lost answer is retried with the same key", async () => {
    decide
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(problem(503))
      .mockRejectedValueOnce(problem(502));
    view(decisions([card("1", { choices: [yes] })]));
    await userEvent.click(button("Approve"));
    expect(await screen.findByText("No answer came back. Press again: it goes once only", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(decide).toHaveBeenCalledTimes(3);
    expect(new Set(keys()).size).toBe(1);
    expect(keys()[0]).toMatch(/^[0-9a-f-]{36}$/);
    // The person presses again: the same decision keeps its key.
    await userEvent.click(button("Approve"));
    expect(await screen.findByText("Approved")).toBeInTheDocument();
    expect(new Set(keys()).size).toBe(1);
  });

  it("test: a changed card is shown again and not decided", async () => {
    const now = card("1", { title: "Card 1, now", seen: "seen-new", choices: [yes] });
    decide.mockRejectedValue(problem(409, "changed_since", { card: now }));
    view(decisions([card("1", { choices: [yes] })]));
    await userEvent.click(button("Approve"));
    expect(await screen.findByRole("article", { name: "Card 1, now" })).toHaveTextContent("This changed. Look again");
    await read();
    expect(decide).toHaveBeenCalledTimes(1);
    expect(button("Approve")).toBeEnabled();
  });

  it("lets a card go that was already decided", async () => {
    decide.mockRejectedValue(problem(409, "already_decided"));
    view(decisions([card("1", { choices: [yes] })]));
    await userEvent.click(button("Approve"));
    expect(await screen.findByText("Already done")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("article")).toBeNull(), { timeout: 4000 });
  });

  it("never says Sent of a decision that is held", async () => {
    decide.mockResolvedValue({ card: card("1", { status: "working", held: true, choices: [] }) });
    view(decisions([card("1", { choices: [yes] })]));
    await userEvent.click(button("Approve"));
    expect(await screen.findByText("Waiting for Partner Co to check")).toBeInTheDocument();
    expect(screen.queryByText("Approved")).toBeNull();
  });

  it("asks for the reason and the box in a sheet", async () => {
    const stop: AppChoice = {
      id: "stop",
      label: "Stop it",
      tone: "danger",
      needs_reason: true,
      confirm: "Nothing will leave.",
      attest: "I have called them.",
    };
    view(decisions([card("1", { choices: [stop] })]));
    await userEvent.click(button("Stop it"));
    const sheet = within(screen.getByRole("dialog", { name: "Card 1" }));
    expect(sheet.getByText("Nothing will leave.")).toBeInTheDocument();
    await read();
    await userEvent.click(sheet.getByRole("button", { name: "Stop it" }));
    expect(sheet.getByRole("alert")).toHaveTextContent("Say why first");
    await userEvent.type(sheet.getByRole("textbox", { name: "Why?" }), "They paid.");
    await userEvent.click(sheet.getByRole("button", { name: "Stop it" }));
    expect(sheet.getByRole("alert")).toHaveTextContent("Tick the box first");
    expect(decide).not.toHaveBeenCalled();
    await userEvent.click(sheet.getByRole("checkbox", { name: "I have called them." }));
    await userEvent.click(sheet.getByRole("button", { name: "Stop it" }));
    expect(bodies()[0]).toMatchObject({ choice: "stop", reason: "They paid.", attested: true });
    expect(bodies()[0]).not.toHaveProperty("values");
  });
});

describe("send all", () => {
  const six = ["1", "2", "3", "4", "5", "6"].map((n) =>
    card(n, { amount: { value: 90, format: "money" }, text: `Text ${n}`, choices: [{ ...send, values: { message: `Message ${n}\nsecond line` } }, leave] }),
  );

  it("lists each card, sends what was seen one by one, and keeps what failed", async () => {
    decide.mockImplementation(async (_o, _a, item) => {
      if (item === "3") throw problem(409, "changed_since", { card: card("3", { seen: "seen-new", title: "Card 3, now" }) });
      if (item === "4") throw problem(422);
      if (item === "5") return { card: card("5", { status: "working", held: true, choices: [] }) };
      return done(card(item));
    });
    view(decisions(six, { all_at_once: true }));
    // One is edited first: what leaves is what the person saw.
    const second = within(screen.getByRole("article", { name: "Card 2" }));
    await userEvent.click(second.getByRole("button", { name: "Send" }));
    await userEvent.clear(second.getByRole("textbox", { name: "Message" }));
    await userEvent.type(second.getByRole("textbox", { name: "Message" }), "Rewritten.");

    await userEvent.click(button("Send all (6)"));
    const sheet = within(screen.getByRole("dialog"));
    expect(sheet.getAllByRole("listitem")).toHaveLength(6);
    expect(sheet.getByText("Rewritten.")).toBeInTheDocument();
    expect(sheet.getByText(/^Message 1\s+second line$/)).toBeInTheDocument();
    // Only the rewritten one says so.
    expect(sheet.getAllByText("Edited")).toHaveLength(1);
    expect(within(sheet.getAllByRole("listitem")[1]!).getByText("Edited")).toBeInTheDocument();
    await userEvent.click(sheet.getByRole("button", { name: "Remove Card 6" }));
    expect(sheet.getAllByRole("listitem")).toHaveLength(5);
    await read();
    await userEvent.click(sheet.getByRole("button", { name: "Send (5)" }));
    expect(await sheet.findByText("5 of 5")).toBeInTheDocument();
    expect(bodies().map((b) => (b.values as { message: string }).message.split("\n")[0])).toEqual([
      "Message 1", "Rewritten.", "Message 3", "Message 4", "Message 5",
    ]);
    expect(new Set(keys()).size).toBe(5);
    expect(sheet.getAllByText("Sent")).toHaveLength(2);
    expect(sheet.getByText("Waiting for Partner Co to check")).toBeInTheDocument();
    expect(sheet.getByText("This changed. Look again")).toBeInTheDocument();
    expect(sheet.getByText("This was refused. Check what you wrote")).toBeInTheDocument();
    await userEvent.click(sheet.getByRole("button", { name: "Close" }));
    expect(screen.getByRole("article", { name: "Card 3, now" })).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "Card 4" })).toHaveTextContent("This was refused");
    expect(screen.getByRole("article", { name: "Card 6" })).toBeInTheDocument();
    expect(decide).toHaveBeenCalledTimes(5);
  });
});

describe("what \"Send all\" shows before it sends", () => {
  const long = `Hello,\n\n${"Your payment is late. ".repeat(20)}\nThe last line that matters.`;
  const written: AppChoice = {
    ...send,
    form: {
      type: "object",
      "x-order": ["subject", "message"],
      properties: {
        message: { type: "string", title: "Message", format: "multiline" },
        subject: { type: "string", title: "Subject" },
      },
    },
    values: { message: long, subject: "About March" },
  };

  it("the whole text of a long message is reachable and is what leaves", async () => {
    view(decisions([card("1", { text: "Not this", choices: [written] }), card("2", { text: "The card's own words.", choices: [yes] })], { all_at_once: true }));
    await userEvent.click(button("Send all (2)"));
    const [first, second] = within(screen.getByRole("dialog")).getAllByRole("listitem");
    const whole = within(first!).getByText(/The last line that matters/);
    expect(whole).toHaveClass("line-clamp-3");
    await userEvent.click(within(first!).getAllByRole("button", { name: "Read all" })[0]!);
    expect(whole).not.toHaveClass("line-clamp-3");
    // Both written fields, under their names, and nothing of the card in their place.
    expect(within(first!).getByText("Subject")).toBeInTheDocument();
    expect(within(first!).getByText("About March")).toBeInTheDocument();
    expect(within(first!).getByText("Message")).toBeInTheDocument();
    expect(first).not.toHaveTextContent("Not this");
    expect(second).toHaveTextContent("The card's own words.");
    expect(screen.queryByText("Edited")).toBeNull();
    await read();
    await userEvent.click(button("Send (2)"));
    await screen.findByText("2 of 2");
    const sent = bodies()[0]!.values as { message: string; subject: string };
    expect(sent.message).toBe(whole.textContent);
    expect(sent.subject).toBe("About March");
  });
});

describe("a telephone number from anybody", () => {
  it.each([
    ["+33 (6) 00-00.00 00", "tel:+33600000000"],
    ["06 00,00;00+00", "tel:0600000000"],
    ["*21*0600000000#", null],
    ["#31#0600000000", null],
    ["0600000000*", null],
  ])("%s", (phone, href) => {
    const { container } = view(
      decisions([card("1", { choices: [], phone, lines: [{ label: "Call", value: { value: phone, format: "phone" } }] })]),
    );
    expect([...container.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(href ? [href, href] : []);
    expect(screen.getAllByText(phone, { normalizer: (text) => text })).toHaveLength(2);
  });
});

describe("accessibility", () => {
  const blocks: AppBlock[] = [
    { id: "a", type: "text", title: "About", text: "Some **words**." },
    { id: "t", type: "total", title: "Open", value: { value: 3, format: "number" } },
    decisions([card("1", { amount: { value: 3, format: "money" }, date: "2026-01-02", text: "Text", phone: "+33600000000", lines: [{ label: "Town", value: { value: "Lyon", format: "text" } }] }), card("2")], { all_at_once: true }),
    { id: "l", type: "list", title: "List", cards: [card("1", { choices: [] })] },
    { id: "g", type: "agenda", title: "Agenda", cards: [card("1", { date: "2031-01-02", choices: [] })] },
    { id: "u", type: "list", title: "Off", unavailable: "feature_off" },
  ];
  const clean = async (container: Element) => {
    // jsdom has no layout: contrast is measured in a browser.
    const result = await axe.run(container, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
    expect(result.violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
  };

  it.each(blocks.map((b) => [b.type, b] as const))("axe: a %s block alone", async (_, block) => {
    const { container } = view(block);
    expect(container.querySelector("section")).not.toBeNull();
    await clean(container);
  });

  it("axe: the sheet, and focus stays in it", async () => {
    view(blocks[2]!);
    const all = button("Send all (2)");
    await userEvent.click(all);
    const dialog = screen.getByRole("dialog");
    await clean(dialog);
    const inside = within(dialog).getAllByRole("button");
    inside.at(-1)!.focus();
    key("Tab");
    expect(inside[0]).toHaveFocus();
    key("Tab", true);
    expect(inside.at(-1)).toHaveFocus();
    key("Escape");
    expect(all).toHaveFocus();
  });
});

describe("a card with messages received since it began (S112-64)", () => {
  const messages: AppCard["messages"] = [
    { at: "2026-12-28T09:00:00Z", via: "message", sender: "+33600000000", text: "It is the <b>kitchen</b> tap" },
    { at: "2026-12-28T10:00:00Z", via: "call", sender: "+33600000000", text: "" },
    { at: "2026-12-28T11:00:00Z", via: "event", sender: "helpdesk", text: "Updated" },
  ];

  it("draws each one as written, with who sent it, and says a missed call", () => {
    view(decisions([card("a", { messages })]));

    const list = screen.getByRole("list", { name: "Received since" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(3);
    expect(rows[0]!.textContent).toContain("It is the <b>kitchen</b> tap");
    expect(rows[0]!.textContent).toContain("+33600000000");
    expect(rows[0]!.querySelector("b")).toBeNull();
    expect(rows[1]!.textContent).toContain("Missed call");
    // A trigger's name says nothing to a customer.
    expect(rows[2]!.textContent).not.toContain("helpdesk");
  });

  it("draws nothing for a card without any", () => {
    view(decisions([card("a")]));
    expect(screen.queryByRole("list", { name: "Received since" })).toBeNull();
  });
});

describe("a message that leaves by the person's phone (S112-52)", () => {
  it.each([
    ["queued", "Waiting for your phone to send it"],
    ["sending", "Your phone is sending it"],
    ["sent", "Sent from your phone"],
    ["failed", "It did not leave"],
    ["expired", "It did not leave: your phone did not take it in time"],
    ["in_doubt", "We do not know if it left. Look at your messages"],
  ] as const)("says what became of it: %s", (state, words) => {
    view(decisions([card("1", { choices: [], delivery: { state } })]));
    expect(screen.getByText(words)).toBeInTheDocument();
  });

  it("says to turn on sending when the choice needs a phone that sends", async () => {
    decide.mockRejectedValue(problem(409, "phone_needed"));
    view(decisions([card("1", { choices: [yes] })]));
    await userEvent.click(button("Approve"));
    expect(await screen.findByText("Turn on sending on your phone. Nothing was sent")).toBeInTheDocument();
  });
});
