// SPDX-License-Identifier: Apache-2.0
/** `@` names any object and `/` lists gestures and skills (S63-175, S109-08 and S109-09; ADR 0361, ADR 0362). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { ComposerAssist } from "@/components/ask/assist/composer-assist";
import { AskThread } from "@/components/ask/ask-thread";
import { AskStart } from "@/components/ask/ask-start";
import { Composer } from "@/components/ask/composer";
import { handOver, takeHandOver } from "@/lib/ask-handoff";
import { LOCALE_KEY } from "@/lib/i18n";
import { mentionsIn, tokenOf, type Mention } from "@/lib/mentions";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { id: "u1", memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  mentionables: vi.fn(),
  skills: vi.fn(),
  push: vi.fn(),
  run: vi.fn(),
  workItem: vi.fn(),
  openDiscussion: vi.fn(),
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  streamTurn: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mocks.push }), usePathname: () => "/ask" }));
vi.mock("@/lib/mentionables-api", () => ({ listMentionables: mocks.mentionables }));
vi.mock("@/lib/usable-skills-api", () => ({ listUsableSkills: mocks.skills }));
vi.mock("@/lib/ask-api", async (original) => ({ ...(await original<typeof import("@/lib/ask-api")>()), openDiscussion: mocks.openDiscussion }));
vi.mock("@/lib/api", async (original) => {
  const real = await original<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, workItem: mocks.workItem, run: mocks.run } };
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
type Choice = { kind: string; ref: string; title: string; detail?: string; codes?: string[]; opens?: boolean; project?: string };
const billing: Choice = { kind: "project", ref: "billing", title: "Billing API", detail: "billing", opens: true };
const ledger: Choice = { kind: "work_item", ref: "w1", title: "ACME-12 Export the ledger", detail: "Open", project: "billing" };
const bot: Choice = { kind: "agent", ref: "acme-bot", title: "Acme bot" };
const file: Choice = { kind: "file", ref: "billing:src/export.py", title: "src/export.py", project: "billing" };
const CHOICES = [billing, ledger];

/** The route, as far as these scenes need it: names holding the words, one group a kind, files inside a project. */
function answer(choices: Choice[] = CHOICES) {
  return async (_org: string, { q, kind, within }: { q: string; kind?: string | null; within?: string | null }) => {
    const here = within ? [ledger, file] : choices;
    const held = here.filter((c) => c.title.toLowerCase().includes(q.toLowerCase()) && (!kind || c.kind === kind));
    const kinds = [...new Set(here.map((c) => c.kind))];
    return { q, kinds, groups: [...new Set(held.map((c) => c.kind))].map((k) => ({ kind: k, items: held.filter((c) => c.kind === k), more: false })) };
  };
}

const skill = (id: string, name: string, scope: "personal" | "project" | "org", description = "") => ({ id, name, scope, description, version: 1, ...(scope === "project" ? { project: "billing" } : {}) });
const groups = (...skills: ReturnType<typeof skill>[]) => ({ groups: (["personal", "project", "org"] as const).filter((s) => skills.some((k) => k.scope === s)).map((s) => ({ scope: s, items: skills.filter((k) => k.scope === s) })) });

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
/** The results of the list, the row of kinds left out. */
const results = () => within(screen.queryByTestId("composer-assist") ?? document.createElement("div")).queryAllByRole("option").filter((o) => !o.hasAttribute("aria-checked"));
const options = () => results().map((o) => o.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  localStorage.clear();
  mocks.mentionables.mockImplementation(answer());
  mocks.skills.mockResolvedValue(groups(skill("s1", "bug-triage", "org", "Sorts the incoming reports")));
  mocks.run.mockResolvedValue({ id: "r1", project_slug: "billing" });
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

  it("opens for an `@` typed in the server's box before the console ran (S63-181)", async () => {
    const place = document.body.appendChild(document.createElement("div"));
    const ui = <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Composer onSend={vi.fn()} assist={ComposerAssist} focusOnMount /></QueryClientProvider>;
    place.innerHTML = renderToString(ui);
    const early = place.querySelector("textarea")!;
    early.focus();
    early.value = "@bill";
    const root = await act(async () => hydrateRoot(place, ui));
    onTestFinished(() => {
      act(() => root.unmount());
      place.remove();
    });
    expect(field()).toBe(early);
    await waitFor(() => expect(options()).toHaveLength(1));
  });

  it("lists what was used last, shows the server's order, and sends the reference with a readable token", async () => {
    const onSend = vi.fn();
    mocks.mentionables.mockImplementation(answer([bot, ledger, billing]));
    box(onSend);
    type("status of @");
    await waitFor(() => expect(results()).toHaveLength(3));
    expect(mocks.mentionables).toHaveBeenCalledWith("acme", expect.objectContaining({ q: "", limit: 5 }), expect.any(AbortSignal));
    type("status of @ac");
    await waitFor(() => expect(results()).toHaveLength(2));
    expect(options()[0]).toContain("Acme bot");
    expect(screen.getByText("Results: 2")).toHaveAttribute("aria-live", "polite");
    // The text field announces the list, and the arrows move in it.
    expect(field()).not.toHaveAttribute("role");
    expect(field()).toHaveAttribute("aria-haspopup", "listbox");
    expect(field()).toHaveAttribute("aria-autocomplete", "list");
    expect(field()).toHaveAttribute("aria-controls", screen.getByRole("listbox").id);
    press("ArrowDown");
    const chosen = results()[1]!;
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

  it("says a state and a kind in the reader's language, never the platform's code (S109-14)", async () => {
    const some = (kind: string, codes: string[], detail?: string): Choice => ({ kind, ref: codes[0]!, title: `Acme ${codes[0]}`, codes, detail });
    const all = [some("project", ["archived"], "old"), some("run", ["timed_out"], "Export"), some("finding", ["high", "pending"]), some("decision", ["scope_change"]), some("run", ["not_known_yet"])];
    mocks.mentionables.mockImplementation(answer(all));
    localStorage.setItem(LOCALE_KEY, "fr");
    box();
    type("@acme");
    await waitFor(() => expect(results()).toHaveLength(5));
    const said = options();
    for (const words of ["Archivé · old", "Expirée · Export", "Élevée · À trier", "Changement de périmètre", "Not known yet"]) // lang: fr-ok
      expect(said.some((one) => one!.includes(words)), words).toBe(true);
  });

  it("keeps one kind from the row, by the keys or a press, and from the entry for more", async () => {
    mocks.mentionables.mockImplementation(async (org: string, query: { q: string; kind?: string }) => {
      const found = await answer([billing, ledger, bot])(org, query);
      return { ...found, groups: found.groups.map((g) => ({ ...g, more: g.kind === "agent" && !query.kind })) };
    });
    box();
    type("@");
    await waitFor(() => expect(results()).toHaveLength(4));
    // Up from the first result enters the row, left and right move along it, Enter keeps the kind.
    press("ArrowUp");
    press("ArrowRight");
    press("ArrowRight");
    expect(screen.getByRole("option", { name: "Work items" })).toHaveAttribute("aria-selected", "true");
    press("Enter");
    await waitFor(() => expect(results()).toHaveLength(1));
    expect(mocks.mentionables).toHaveBeenLastCalledWith("acme", expect.objectContaining({ kind: "work_item", limit: 20 }), expect.any(AbortSignal));
    fireEvent.click(screen.getByRole("option", { name: "All" }));
    await waitFor(() => expect(results()).toHaveLength(4));
    fireEvent.click(screen.getByRole("option", { name: "More: Agents" }));
    await waitFor(() => expect(screen.getByRole("option", { name: "Agents" })).toHaveAttribute("aria-checked", "true"));
    expect(field()).toHaveValue("@");
  });

  it("looks inside an object by Tab, the right arrow or its button, and comes back", async () => {
    box();
    for (const way of [() => press("Tab"), () => press("ArrowRight"), () => fireEvent.click(screen.getByTestId("look-inside"))]) {
      type("@bil");
      await waitFor(() => expect(options()[0]).toContain("Billing API"));
      way();
      expect(field()).toHaveValue("@");
      await waitFor(() => expect(results()).toHaveLength(2));
      expect(mocks.mentionables).toHaveBeenLastCalledWith("acme", expect.objectContaining({ within: "project:billing", q: "" }), expect.any(AbortSignal));
      expect(screen.getByRole("option", { name: "Files" })).toBeInTheDocument();
      expect(screen.getByText(/^Inside Billing API/, { selector: "[aria-live]" })).toBeInTheDocument();
      press(way.toString().includes("Tab") ? "Backspace" : "ArrowLeft");
      await waitFor(() => expect(screen.queryByText("Inside Billing API")).toBeNull());
      type("");
    }
    type("@bil");
    await waitFor(() => expect(options()[0]).toContain("Billing API"));
    press("Tab");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(screen.queryByText("Inside Billing API")).toBeNull());
    press("Escape");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
  });

  it("follows a name over its spaces while something holds the words", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("@Billing A");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Enter");
    expect(field()).toHaveValue('@"Billing API" ');
    expect(onSend).not.toHaveBeenCalled();
  });

  it("never takes a sentence written after @: Enter sends it, at once and once the answer is there", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("@bil");
    await waitFor(() => expect(options()).toHaveLength(1));
    // Before the answer to these words, with the former results still held.
    type("@bil is this the right one");
    expect(screen.queryByRole("listbox")).toBeNull();
    press("Enter");
    expect(onSend).toHaveBeenLastCalledWith("@bil is this the right one");
    type("@ledger please");
    await waitFor(() => expect(mocks.mentionables).toHaveBeenLastCalledWith("acme", expect.objectContaining({ q: "ledger please" }), expect.any(AbortSignal)));
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
    // Nothing longer is asked for.
    const calls = mocks.mentionables.mock.calls.length;
    type("@ledger please check it");
    await new Promise((done) => setTimeout(done, 400));
    expect(mocks.mentionables).toHaveBeenCalledTimes(calls);
    press("Enter");
    expect(onSend).toHaveBeenLastCalledWith("@ledger please check it");
  });

  it("leaves Enter to the box after a space, unless the arrows chose", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("@Billing ");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Enter");
    expect(onSend).toHaveBeenLastCalledWith("@Billing");
    type("@Billing ");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("ArrowDown");
    press("Enter");
    expect(field()).toHaveValue('@"Billing API" ');
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("writes a second object of one name with its kind, so the two never mix", async () => {
    const onSend = vi.fn();
    mocks.mentionables.mockImplementation(answer([{ kind: "run", ref: "r1", title: "ACME-12 second attempt" }]));
    wrap(<Composer onSend={onSend} assist={ComposerAssist} initialMentions={[item]} initial="see @ACME-12 " focusOnMount />);
    type("see @ACME-12 and @second");
    // Enter waits for the answer to these words, then picks.
    await waitFor(() => {
      press("Enter");
      expect(field()).toHaveValue("see @ACME-12 and @run:ACME-12 ");
    });
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("see @ACME-12 and @run:ACME-12", { files: [], images: [], mentions: [item, { kind: "run", ref: "r1", title: "ACME-12 second attempt" }] });
  });

  it("does not send a mention whose token was removed", async () => {
    const onSend = vi.fn();
    box(onSend);
    type("@ac");
    await waitFor(() => expect(results()).toHaveLength(1));
    press("Tab");
    expect(field()).toHaveValue("@ACME-12 ");
    type("never mind");
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("never mind");
  });

  it("does not open inside an address, closes on Escape alone, and takes a tap", async () => {
    box();
    type("write to jo@ac");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Escape");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    expect(field()).toHaveValue("@ac");
    type("@acm");
    expect(screen.queryByTestId("composer-assist")).toBeNull();
    type("@ac and @ac");
    await waitFor(() => expect(results()).toHaveLength(1));
    fireEvent.click(results()[0]!);
    expect(field()).toHaveValue("@ac and @ACME-12 ");
  });

  it("never sends on Enter while the list is being filled", () => {
    const onSend = vi.fn();
    mocks.mentionables.mockReturnValue(new Promise(() => undefined));
    box(onSend);
    type("@ac");
    press("Enter");
    expect(onSend).not.toHaveBeenCalled();
  });

  it("never sends on Enter while it waits for a name, and never picks a result of the former words", async () => {
    const onSend = vi.fn();
    box(onSend);
    mocks.mentionables.mockImplementation(answer([]));
    type("ping @");
    press("Enter");
    expect(onSend).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByTestId("assist-status")).toHaveTextContent("Type a name"));
    mocks.mentionables.mockImplementation(answer());
    type("ping @ac");
    await waitFor(() => expect(options()).toHaveLength(1));
    type("ping @acz");
    press("Enter");
    expect(field()).toHaveValue("ping @acz");
    press("Tab");
    expect(field()).toHaveValue("ping @acz");
    expect(onSend).not.toHaveBeenCalled();
  });

  it.each([
    ["nothing to list", answer([]), "Type a name"],
    ["a failed search", async () => Promise.reject(new Error("down")), "The search failed. Keep typing"],
  ])("gives Enter back to the box on %s", async (_what, served, said) => {
    const onSend = vi.fn();
    box(onSend);
    mocks.mentionables.mockImplementation(served);
    type("mail me @");
    await waitFor(() => expect(screen.getByTestId("assist-status")).toHaveTextContent(said));
    press("Enter");
    expect(onSend).toHaveBeenCalledTimes(1);
  });

  it("sends one object of a name when another of the same name left the text", async () => {
    const onSend = vi.fn();
    const base: Mention = { kind: "knowledge_base", ref: "kb", title: "Billing API" };
    wrap(<Composer onSend={onSend} assist={ComposerAssist} initialMentions={[base]} initial="" />);
    type("@bil");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Enter");
    press("Enter");
    expect(onSend).toHaveBeenCalledWith('@"Billing API"', { files: [], images: [], mentions: [project] });
  });

  it("leaves the keys to an input method while it composes", async () => {
    box();
    type("@ac");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Enter", { isComposing: true });
    expect(field()).toHaveValue("@ac");
  });

  it("says the eleventh object rather than dropping it", async () => {
    const many = Array.from({ length: 10 }, (_, i) => ({ kind: "project" as const, ref: `p${i}`, title: `p${i}` }));
    wrap(<Composer onSend={vi.fn()} assist={ComposerAssist} initialMentions={many} initial={many.map(tokenOf).join(" ")} />);
    const text = `${field().value} @ac`;
    type(text);
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Enter");
    expect(screen.getByTestId("assist-status")).toHaveTextContent("ten objects at most");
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
      expect(results()).toHaveLength(2);
    });
  });

  it("keeps its mentions with the unsent text, and takes them back with a refused message", async () => {
    const onSend = vi.fn();
    const first = wrap(<Composer onSend={onSend} assist={ComposerAssist} kept="c9" />);
    type("@bil");
    await waitFor(() => expect(options()).toHaveLength(1));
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

  it("lists the skills by owner, then the gestures, a few of each, filtered as one types", async () => {
    mocks.skills.mockResolvedValue(groups(skill("s0", "mine-one", "personal"), skill("s2", "release-notes", "project"), skill("s1", "bug-triage", "org", "Sorts the incoming reports")));
    wrap(<Box />);
    type("/");
    await waitFor(() => expect(results()).toHaveLength(9));
    const named = within(screen.getByRole("listbox")).getAllByRole("group").map((g) => g.getAttribute("aria-label"));
    expect(named).toEqual(["Filter", "My skills", "Project skills", "Organisation skills", "Gestures", "More"]);
    // The beginning of a name first, then a word of a description; accents apart.
    type("/r");
    expect(options().filter((o) => !o!.startsWith("/research")).map((o) => o!.split(/(?=[A-Z])/)[0])).toEqual(["/release-notes", "/bug-triage", "Manage my skills"]);
    type("/s");
    await waitFor(() => expect(options()).toEqual(["/summarySummarise ", "/skillCreate a skill that ", "/bug-triageSorts the incoming reports", "Manage my skills"]));
    expect(mocks.skills).toHaveBeenCalledTimes(1);
  });

  it("opens in no path, address, date or fraction, and lists skills only after a space", async () => {
    wrap(<Box />);
    for (const text of ["/home/x", "see http://acme.test/", "on 12/", "1 / ", "see a/b"]) {
      type(text);
      expect(screen.queryByRole("listbox")).toBeNull();
    }
    type("please /");
    await waitFor(() => expect(options()).toHaveLength(2));
    expect(screen.queryByRole("group", { name: "Gestures" })).toBeNull();
  });

  it("takes a skill within a sentence by its name alone, so that Enter sends a sentence ending in a path", async () => {
    const onSend = vi.fn();
    wrap(<Box onSend={onSend} />);
    type("/reports");
    await waitFor(() => expect(options()[0]).toContain("/bug-triage"));
    type("why is /reports");
    expect(screen.queryByRole("listbox")).toBeNull();
    press("Enter");
    expect(onSend).toHaveBeenCalledTimes(1);
    type("sort it with /triage");
    expect(options()[0]).toContain("/bug-triage");
  });

  it("says that the skills could not be read, the gestures still there", async () => {
    mocks.skills.mockRejectedValue(new Error("down"));
    wrap(<Box />);
    type("/");
    await waitFor(() => expect(screen.getByTestId("assist-status")).toHaveTextContent("The skills could not be read."));
    expect(options()).toHaveLength(11);
  });

  it("writes a skill in the text, sends it by its id, and forgets it once removed", async () => {
    const onSend = vi.fn();
    wrap(<Box onSend={onSend} />);
    type("/bug");
    await waitFor(() => expect(results()).toHaveLength(2));
    press("Enter");
    expect(field()).toHaveValue("/bug-triage ");
    expect(screen.queryByRole("listbox")).toBeNull();
    type("/bug-triage the new ones");
    press("Enter");
    expect(onSend).toHaveBeenLastCalledWith("/bug-triage the new ones", { files: [], images: [], mentions: [{ kind: "skill", ref: "s1", title: "bug-triage" }] });
    type("the new ones");
    press("Enter");
    expect(onSend).toHaveBeenLastCalledWith("the new ones");
  });

  it("shows a few of each group and keeps one whole, by keys or by a press", async () => {
    mocks.skills.mockResolvedValue(groups(...Array.from({ length: 6 }, (_, i) => skill(`o${i}`, `org-${i}`, "org")), skill("s0", "mine-one", "personal")));
    wrap(<Box />);
    type("/");
    await waitFor(() => expect(options()[0]).toBe("/mine-one"));
    expect(options().filter((o) => o!.startsWith("/org-"))).toHaveLength(4);
    fireEvent.click(screen.getByRole("option", { name: "More: Organisation skills" }));
    expect(options()).toEqual([...Array.from({ length: 6 }, (_, i) => `/org-${i}`), "Manage my skills"]);
    // Up from the first line, the row of filters; the kept one, chosen again, lets go.
    press("ArrowUp");
    press("Enter");
    expect(options()[0]).toBe("/mine-one");
    fireEvent.click(screen.getByRole("option", { name: "Gestures" }));
    expect(options()).toHaveLength(11);
    expect(field()).toHaveValue("/");
  });

  it("holds Enter until the skills are there, for the first line would change under it", async () => {
    let come!: (value: unknown) => void;
    mocks.skills.mockReturnValue(new Promise((resolve) => (come = resolve)));
    const onSend = vi.fn();
    wrap(<Box onSend={onSend} />);
    type("/");
    press("Enter");
    expect(field()).toHaveValue("/");
    expect(onSend).not.toHaveBeenCalled();
    come(groups(skill("s0", "mine-one", "personal")));
    await waitFor(() => expect(options()[0]).toBe("/mine-one"));
    press("Enter");
    expect(field()).toHaveValue("/mine-one ");
  });

  it("says the owner of a name two owners have, and sends the one chosen", async () => {
    const onSend = vi.fn();
    mocks.skills.mockResolvedValue(groups(skill("mine", "tone", "personal"), skill("theirs", "tone", "org")));
    wrap(<Box onSend={onSend} />);
    type("say it /ton");
    await waitFor(() => expect(results()).toHaveLength(3));
    expect(options().slice(0, 2)).toEqual(["/toneMine", "/toneOrganisation"]);
    fireEvent.click(results()[1]!);
    press("Enter");
    expect(onSend).toHaveBeenCalledWith("say it /tone", { files: [], images: [], mentions: [{ kind: "skill", ref: "theirs", title: "tone" }] });
  });

  it("says what a skill is when there is none, and leads to the person's skills", async () => {
    mocks.skills.mockResolvedValue({ groups: [] });
    wrap(<Box />);
    type("/");
    fireEvent.click(await screen.findByRole("button", { name: "Create one with Ask" }));
    expect(field()).toHaveValue("Create a skill that ");
    type("/");
    fireEvent.click(screen.getByRole("option", { name: "Manage my skills" }));
    expect(mocks.push).toHaveBeenCalledWith("/skills?scope=mine");
    expect(field()).toHaveValue("");
  });

  it("writes a gesture about an object up to the @, where the list opens", async () => {
    wrap(<Box />);
    type("/expl");
    press("Enter");
    expect(field()).toHaveValue("Explain @");
    await waitFor(() => expect(results()).toHaveLength(2));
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

  it("links a kind with a page, draws a skill with its version, and leaves the others plain", async () => {
    const mentions = [
      { kind: "run", ref: "r1", title: "ACME-12 again" },
      { kind: "skill", ref: "s1", title: "bug-triage", version: 3 },
      { kind: "workflow", ref: "billing/delivery", title: "delivery" },
      { kind: "discussion", ref: "c7", title: "Plan" },
      { kind: "plugin", ref: "coaching", title: "coaching" },
      { kind: "finding", ref: "f1", title: "Gap" },
      { kind: "not_yet_known", ref: "z", title: "Later" },
    ];
    const content = "/bug-triage on @ACME-12 @delivery @Plan @coaching @Gap @Later";
    wrap(<AskThread id="c1" conversation={{ ...(said as object), messages: [{ role: "user", content, mentions }] } as never} />);
    await waitFor(() => expect(screen.getByRole("link", { name: "@ACME-12" })).toHaveAttribute("href", "/p/billing/runs/r1"));
    expect(screen.getByRole("link", { name: "@delivery" })).toHaveAttribute("href", "/p/billing/workflows/delivery");
    expect(screen.getByRole("link", { name: "@Plan" })).toHaveAttribute("href", "/ask/c7");
    expect(screen.getByRole("link", { name: "@coaching" })).toHaveAttribute("href", "/library/plugins/coaching");
    expect(screen.queryByRole("link", { name: "@Gap" })).toBeNull();
    expect(screen.queryByRole("link", { name: "@Later" })).toBeNull();
    expect(screen.getByTestId("skill-chip")).toHaveTextContent("/bug-triagev3");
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

describe("the addresses asked for", () => {
  // The real clients, not the doubles above: an ingress logs every address, so what is typed goes in the body.
  it("never hold a word the person typed", async () => {
    const real = {
      mentionables: (await vi.importActual<typeof import("@/lib/mentionables-api")>("@/lib/mentionables-api")).listMentionables,
      skills: (await vi.importActual<typeof import("@/lib/usable-skills-api")>("@/lib/usable-skills-api")).listUsableSkills,
    };
    const sent = vi.fn(async (url: string, init?: RequestInit) => {
      void url;
      void init;
      return new Response(JSON.stringify({ groups: [], kinds: [] }), { headers: { "content-type": "application/json" } });
    });
    vi.stubGlobal("fetch", sent);
    try {
      await real.mentionables("acme", { q: "salary review", project: "billing", within: "project:billing" });
      await real.skills("acme", { q: "salary", project: "billing" });
    } finally {
      vi.unstubAllGlobals();
    }
    expect(sent).toHaveBeenCalledTimes(2);
    for (const [url, init] of sent.mock.calls) {
      expect(url).not.toMatch(/salary|billing|\?/);
      expect(init).toMatchObject({ method: "POST" });
      expect(init?.body).toContain("salary");
    }
  });
});

describe("on the home", () => {
  it("hands the mentions over to the discussion's first message", async () => {
    mocks.openDiscussion.mockResolvedValue({ id: "c3", messages: [] });
    wrap(<AskStart />);
    type("@bil");
    await waitFor(() => expect(options()).toHaveLength(1));
    press("Enter");
    press("Enter");
    await waitFor(() => expect(mocks.openDiscussion).toHaveBeenCalled());
    await waitFor(() => expect(takeHandOver("c3")).toMatchObject({ text: '@"Billing API"', mentions: [project] }));
  });
});
