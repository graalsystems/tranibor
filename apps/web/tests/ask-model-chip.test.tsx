// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AskPage from "@/app/ask/page";
import { AskThread } from "@/components/ask/ask-thread";
import { api, ApiError } from "@/lib/api";
import { dispatchEvent, type TurnHandlers } from "@/lib/assistants-api";
import { EVERYTHING } from "@/lib/ask-focus";
import { takeHandOver } from "@/lib/ask-handoff";
import { LOCALE_KEY } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";

// The model of a discussion (S63-92, ADR 0327), chosen through the mode's chip in both composers (S63-172, ADR 0361).

const nav = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: nav.push }), usePathname: () => "/ask", useParams: () => ({}) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { display_name: "Ada", memberships: [] } }) }));

const opening = vi.hoisted(() => ({ openDiscussion: vi.fn() }));
vi.mock("@/lib/ask-api", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/ask-api")>()), openDiscussion: opening.openDiscussion }));

const mocks = vi.hoisted(() => ({
  conversationModels: vi.fn(),
  updateConversation: vi.fn(),
  conversationActions: vi.fn(),
  conversationFiles: vi.fn(),
  myAssistants: vi.fn(),
  myConversations: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const sonnet = {
  name: "platform/claude-sonnet",
  label: "Claude Sonnet",
  // The API's own sentence for the profile, in English: the console reads it in the reader's language.
  description: "Balanced: good answers at a fair cost.",
  profile: "balanced",
  provider: "anthropic",
  vision: true,
  reasoning: true,
  default: true,
};
const haiku = { ...sonnet, name: "platform/claude-haiku", label: "Claude Haiku", description: "Fast and light: quick answers, the lowest cost.", profile: "fast", default: false };
// An administrator's note is shown as written.
const local = { ...sonnet, name: "local/mistral", label: "Mistral (on site)", description: "Runs in our own data centre.", profile: null, default: false };

const listed = { items: [haiku, sonnet, local], default: "platform/claude-sonnet" };
const fresh = { id: "new1", title: null, agent: "ask", agent_version: 1, status: "open", turns: 0, cost_usd: 0, created_at: "2026-12-04T08:00:00Z", last_activity_at: "2026-12-04T08:00:00Z", messages: [] };
const thread = { ...fresh, id: "c1", model: null, resolved_model: "platform/claude-sonnet" };

function wrap(ui: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

/** The query client tells its watchers on a timer: the models read, then drawn. */
const settle = () => act(() => new Promise<void>((done) => setTimeout(done, 10)));

/** The list of exact models and efforts, one step from the modes (ADR 0361 §2). */
async function openPrecise() {
  // The models are read: the menu has its modes, and the entry under them.
  await waitFor(() => expect(mocks.conversationModels).toHaveBeenCalled());
  await settle();
  const chip = await screen.findByTestId("mode-chip");
  fireEvent.click(chip);
  const entry = screen.queryByRole("menuitem", { name: /^(Choose a precise model…|Choisir un modèle précis…)$/ }); // lang: fr-ok
  if (entry) fireEvent.click(entry);
  return chip;
}

/** The first of the two lists of the exact choice: the models. */
const modelMenu = () => screen.getAllByRole("menu")[0]!;
const effortMenu = () => screen.getAllByRole("menu")[1]!;

const refusal = () =>
  new ApiError(422, { title: "Model not choosable", detail: "the model `local/mistral` cannot be chosen for this discussion", code: "model_not_choosable" });

beforeEach(() => {
  vi.clearAllMocks();
  takeHandOver("new1");
  opening.openDiscussion.mockResolvedValue(fresh);
  mocks.conversationModels.mockResolvedValue(listed);
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.conversationFiles.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
  mocks.memory.mockResolvedValue({ space: "s", scope: "user", kind: "facts", writes: "agent_proposes", subjects: [] });
});

afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the model in the thread's composer (S63-92)", () => {
  it("reads the discussion's models and lists the default first with one line each", async () => {
    wrap(<AskThread id="c1" conversation={thread as never} />);
    const chip = await openPrecise();
    expect(mocks.conversationModels).toHaveBeenCalledWith({ conversation: "c1", org: null });
    expect(chip).toHaveAccessibleName("Mode: Balanced");
    expect(chip.closest("form")).not.toBeNull();
    const items = within(modelMenu()).getAllByRole("menuitemradio");
    expect(items.map((i) => i.getAttribute("aria-checked"))).toEqual(["true", "false", "false", "false"]);
    expect(items.map((i) => i.getAttribute("aria-labelledby") && document.getElementById(i.getAttribute("aria-labelledby")!)?.textContent)).toEqual([
      "Default (Claude Sonnet)",
      "Claude Haiku",
      "Claude Sonnet",
      "Mistral (on site)",
    ]);
    expect(items[1]).toHaveAccessibleDescription("Fast and light: quick answers, the lowest cost.");
    expect(items[3]).toHaveAccessibleDescription("Runs in our own data centre.");
  });

  it("chooses a model for the discussion, then goes back to the default", async () => {
    mocks.updateConversation.mockResolvedValue({ ...thread, model: "platform/claude-haiku", resolved_model: "platform/claude-haiku" });
    const { rerender } = wrap(<AskThread id="c1" conversation={thread as never} />);
    await openPrecise();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Claude Haiku" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: "platform/claude-haiku" }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    const chosen = { ...thread, model: "platform/claude-haiku", resolved_model: "platform/claude-haiku" };
    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AskThread id="c1" conversation={chosen as never} />
      </QueryClientProvider>,
    );
    const chip = await openPrecise();
    expect(chip).toHaveAccessibleName("Mode: Custom · Claude Haiku");
    expect(screen.getByRole("menuitemradio", { name: "Claude Haiku" })).toHaveAttribute("aria-checked", "true");
    mocks.updateConversation.mockClear();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Default (Claude Sonnet)" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: null }));
  });

  it("says what a change costs once the discussion has messages, and not before (S63-138)", async () => {
    const note = en["ask.modelChangeCost"];
    const { unmount } = wrap(<AskThread id="c1" conversation={{ ...thread, messages: [] } as never} />);
    await openPrecise();
    expect(screen.getAllByRole("menu")[0]).toBeInTheDocument();
    expect(screen.queryByText(note)).not.toBeInTheDocument();
    unmount();

    const messages = [
      { role: "user", content: "What waits for me?", at: "2026-12-13T10:00:00Z" },
      { role: "assistant", content: "Nothing.", at: "2026-12-13T10:00:05Z" },
    ];
    wrap(<AskThread id="c1" conversation={{ ...thread, messages } as never} />);
    await openPrecise();
    expect(modelMenu()).toHaveAccessibleDescription(note);
  });

  it("chooses with Enter and never sends the message being written", async () => {
    mocks.updateConversation.mockResolvedValue(thread);
    wrap(<AskThread id="c1" conversation={thread as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "not yet" } });
    await openPrecise();
    fireEvent.keyDown(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }), { key: "Enter" });
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: "local/mistral" }));
    expect(mocks.streamTurn).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Message")).toHaveValue("not yet");
  });

  it("says in plain words when the model may not be given to the discussion", async () => {
    mocks.updateConversation.mockRejectedValue(refusal());
    wrap(<AskThread id="c1" conversation={thread as never} />);
    await openPrecise();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }));
    expect(await screen.findByText("This one cannot be used in this discussion: choose another, or the default.")).toBeInTheDocument();
  });

  it("says to choose another model when a turn is refused because the chosen one was withdrawn since", async () => {
    // The stream's own `error` event, as the API sends it when the model is no longer allowed (still_choosable).
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, handlers: TurnHandlers) => {
      dispatchEvent("error", { status: 422, code: "model_not_choosable", detail: "the model `local/mistral` cannot be chosen" }, handlers);
    });
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "local/mistral" } as never} />);
    await screen.findByTestId("mode-chip");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(en["ask.error.model_not_choosable"])).toBeInTheDocument();
    expect(en["ask.error.model_not_choosable"]).toMatch(/choose another one, or the default/i);
    expect(screen.queryByText(en["ask.error.unknown"])).not.toBeInTheDocument();
    expect(screen.queryByText(/cannot be chosen/)).not.toBeInTheDocument();
  });

  it("shows no choice with one model that takes no effort, or when the list cannot be read only the effort", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [{ ...sonnet, reasoning: false }], default: sonnet.name });
    const { unmount } = wrap(<AskThread id="c1" conversation={thread as never} />);
    await waitFor(() => expect(screen.queryByTestId("mode-chip")).not.toBeInTheDocument());
    unmount();

    mocks.conversationModels.mockRejectedValue(new Error("503"));
    wrap(<AskThread id="c1" conversation={thread as never} />);
    await openPrecise();
    expect(screen.getAllByRole("menu")).toHaveLength(1);
    expect(screen.getAllByRole("menuitemradio")).toHaveLength(6);
  });

  it("stays when the chosen model left the list, so the person can go back to the default", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [sonnet], default: sonnet.name });
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "local/mistral" } as never} />);
    expect(await screen.findByTestId("mode-chip")).toHaveAccessibleName("Mode: Custom · local/mistral");
  });

  it("lets the keyboard reach the default when the chosen model left the list", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [haiku, sonnet], default: sonnet.name });
    mocks.updateConversation.mockResolvedValue(thread);
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "platform/strong" } as never} />);
    await openPrecise();
    const items = within(modelMenu()).getAllByRole("menuitemradio");
    // Nothing is checked, yet one item is the Tab stop: the default, first.
    expect(items.map((i) => i.getAttribute("aria-checked"))).toEqual(["false", "false", "false"]);
    expect(items.map((i) => i.tabIndex)).toEqual([0, -1, -1]);
    // And it takes the focus on open, so the arrows and Enter work at once.
    await waitFor(() => expect(items[0]).toHaveFocus());
    fireEvent.keyDown(items[0]!, { key: "Enter" });
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: null }));
  });

  it("puts the focus on the model in force when the menu opens", async () => {
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "platform/claude-haiku" } as never} />);
    await openPrecise();
    await waitFor(() => expect(screen.getByRole("menuitemradio", { name: "Claude Haiku" })).toHaveFocus());
  });

  it("reads the default and the profiles in French", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<AskThread id="c1" conversation={thread as never} />);
    const chip = await openPrecise();
    expect(chip).toHaveAccessibleName("Mode : Équilibré"); // lang: fr-ok
    expect(screen.getByRole("menuitemradio", { name: "Par défaut (Claude Sonnet)" })).toHaveAttribute("aria-checked", "true"); // lang: fr-ok
    expect(screen.getByRole("menuitemradio", { name: "Claude Haiku" })).toHaveAccessibleDescription(
      "Rapide et léger : des réponses vives, le coût le plus bas.", // lang: fr-ok
    );
    // An administrator's note is not translated: it is shown as written.
    expect(screen.getByRole("menuitemradio", { name: "Mistral (on site)" })).toHaveAccessibleDescription("Runs in our own data centre.");
  });
});

describe("the model on the Ask home (S63-92)", () => {
  it("lists what the organisation allows and opens the new discussion with the chosen model", async () => {
    mocks.conversationModels.mockResolvedValue({ ...listed, default: null, items: listed.items.map((m) => ({ ...m, default: false })) });
    opening.openDiscussion.mockResolvedValue({ ...fresh, model: "platform/claude-haiku" });
    wrap(<AskPage />);
    const chip = await openPrecise();
    expect(mocks.conversationModels).toHaveBeenCalledWith({ conversation: null, org: "northwind" });
    expect(chip).toHaveAccessibleName("Mode: Balanced");
    // No discussion yet: the default is named without a model.
    expect(screen.getAllByRole("menuitemradio")[0]).toHaveAccessibleName("Default");
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Claude Haiku" }));
    expect(screen.getByTestId("mode-chip")).toHaveAccessibleName("Mode: Custom · Claude Haiku");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Quick one" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    // The model goes with the opening: a refused one would leave no empty discussion behind.
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind", model: "platform/claude-haiku" });
    expect(mocks.updateConversation).not.toHaveBeenCalled();
    expect(takeHandOver("new1")).toEqual({ text: "Quick one", files: [] });
  });

  it("opens with the model and sets the effort on the opened discussion", async () => {
    opening.openDiscussion.mockResolvedValue({ ...fresh, model: "local/mistral" });
    mocks.updateConversation.mockResolvedValue({ ...fresh, effort: "high", model: "local/mistral" });
    wrap(<AskPage />);
    await openPrecise();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }));
    await openPrecise();
    fireEvent.click(within(effortMenu()).getByRole("menuitemradio", { name: "High" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Think" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind", model: "local/mistral" });
    expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("new1", { effort: "high" });
  });

  it("sends no model when the default is kept", async () => {
    wrap(<AskPage />);
    await screen.findByTestId("mode-chip");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind" });
    expect(mocks.updateConversation).not.toHaveBeenCalled();
  });

  it("keeps the person on the home with a plain sentence when the model is refused, with no discussion opened", async () => {
    opening.openDiscussion.mockRejectedValueOnce(refusal());
    wrap(<AskPage />);
    await openPrecise();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This one cannot be used in this discussion: choose another, or the default.");
    expect(nav.push).not.toHaveBeenCalled();
    expect(takeHandOver("new1")).toBeNull();
    expect(mocks.updateConversation).not.toHaveBeenCalled();
    // Nothing was created: back on the default, the next attempt opens the discussion afresh, with no model.
    await openPrecise();
    fireEvent.click(screen.getAllByRole("menuitemradio")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenLastCalledWith(EVERYTHING, { org: "northwind" });
    expect(mocks.updateConversation).not.toHaveBeenCalled();
  });

  it("is hidden on the home when the organisation allows one model that takes no effort", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [{ ...sonnet, reasoning: false }], default: sonnet.name });
    wrap(<AskPage />);
    await waitFor(() => expect(screen.queryByTestId("mode-chip")).not.toBeInTheDocument());
  });
});

describe("one mode in place of the effort and the model (S63-172, ADR 0361 §2)", () => {
  const opus = { ...sonnet, name: "platform/claude-opus", label: "Claude Opus", profile: "most_capable", default: false };
  const all = { items: [haiku, sonnet, opus], default: sonnet.name };
  const modes = () => within(screen.getByRole("menu")).getAllByRole("menuitemradio");
  const named = () => modes().map((m) => document.getElementById(m.getAttribute("aria-labelledby")!)!.textContent);

  async function openModes(conversation: object = thread) {
    wrap(<AskThread id="c1" conversation={conversation as never} />);
    await waitFor(() => expect(mocks.conversationModels).toHaveBeenCalled());
    await settle();
    fireEvent.click(screen.getByTestId("mode-chip"));
  }

  beforeEach(() => mocks.conversationModels.mockResolvedValue(all));

  it.each([
    ["Fast", { model: haiku.name, effort: "low" }],
    ["Thorough", { model: opus.name, effort: "high" }],
  ])("writes the model and the effort of %s in one PATCH", async (mode, written) => {
    mocks.updateConversation.mockResolvedValue({ ...thread, ...written });
    await openModes();
    expect(named()).toEqual(["Fast", "Balanced", "Thorough"]);
    fireEvent.click(screen.getByRole("menuitemradio", { name: mode }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", written));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("clears both for Balanced, and reads the pair in force", async () => {
    mocks.updateConversation.mockResolvedValue(thread);
    await openModes({ ...thread, model: opus.name, effort: "high" });
    expect(screen.getByTestId("mode-chip")).toHaveAccessibleName("Mode: Thorough");
    expect(screen.getByRole("menuitemradio", { name: "Thorough" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Balanced" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: null, effort: null }));
  });

  it("does not show a mode no allowed model answers, and sends no effort to a model that takes none", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [{ ...haiku, reasoning: false }, sonnet, { ...opus, allowed: false, refusal: "No." }], default: sonnet.name });
    mocks.updateConversation.mockResolvedValue(thread);
    vi.spyOn(api, "dataPolicy").mockResolvedValue({ mode: "enforce" } as never);
    await openModes();
    // The data policy refuses the most capable one: no Thorough.
    await waitFor(() => expect(named()).toEqual(["Fast", "Balanced"]));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Fast" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: haiku.name, effort: null }));
  });

  it("reads Custom with the model's name for any other pair, and says what a change costs once begun", async () => {
    await openModes({ ...thread, model: opus.name, effort: "low", messages: [{ role: "user", content: "q" }] });
    expect(screen.getByTestId("mode-chip")).toHaveAccessibleName("Mode: Custom · Claude Opus");
    expect(modes().every((m) => m.getAttribute("aria-checked") === "false")).toBe(true);
    expect(screen.getByRole("menu")).toHaveAccessibleDescription(en["ask.modelChangeCost"]);
  });

  it("holds the mode on the home: its model goes with the opening, its effort before the message", async () => {
    opening.openDiscussion.mockResolvedValue({ ...fresh, model: opus.name });
    mocks.updateConversation.mockResolvedValue({ ...fresh, model: opus.name, effort: "high" });
    wrap(<AskPage />);
    await waitFor(() => expect(mocks.conversationModels).toHaveBeenCalled());
    await settle();
    fireEvent.click(screen.getByTestId("mode-chip"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Thorough" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Weigh it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind", model: opus.name });
    expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("new1", { effort: "high" });
  });
});

describe("the profile's line (S63-92)", () => {
  it("is the API's own English sentence, so the console can read it in the reader's language", () => {
    // The API writes the profile's sentence when the catalogue has no note; the console recognises it by its words.
    const api = readFileSync(join(import.meta.dirname, "../../api/src/tranibor_api/services/conversation_models.py"), "utf8");
    for (const profile of ["fast", "balanced", "most_capable"] as const) {
      expect(api).toContain(`"${profile}": "${en[`ask.modelProfile.${profile}`]}"`);
    }
  });
});
