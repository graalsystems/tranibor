// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AskPage from "@/app/ask/page";
import { AskThread } from "@/components/ask/ask-thread";
import { ApiError } from "@/lib/api";
import { dispatchEvent, type TurnHandlers } from "@/lib/assistants-api";
import { EVERYTHING } from "@/lib/ask-focus";
import { takeHandOver } from "@/lib/ask-handoff";
import { LOCALE_KEY } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";

// The model of a discussion (S63-92, ADR 0327): a chip in both composers, the start screen's and the thread's.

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

describe("the model chip in the thread's composer (S63-92)", () => {
  it("reads the discussion's models, says the one in force, and lists the default first with one line each", async () => {
    wrap(<AskThread id="c1" conversation={thread as never} />);
    const chip = await screen.findByTestId("model-chip");
    expect(mocks.conversationModels).toHaveBeenCalledWith({ conversation: "c1", org: null });
    expect(chip).toHaveAccessibleName("Model: Claude Sonnet");
    // In the box's own row of controls (S63-91's composer), right after the effort chip.
    const effortChip = screen.getByTestId("effort-chip");
    expect(effortChip.compareDocumentPosition(chip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(chip.closest("form")).not.toBeNull();
    expect(chip.closest("form")).toBe(effortChip.closest("form"));
    fireEvent.click(chip);
    const menu = within(screen.getByRole("menu"));
    const items = menu.getAllByRole("menuitemradio");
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
    fireEvent.click(await screen.findByTestId("model-chip"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Claude Haiku" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: "platform/claude-haiku" }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    const chosen = { ...thread, model: "platform/claude-haiku", resolved_model: "platform/claude-haiku" };
    rerender(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AskThread id="c1" conversation={chosen as never} />
      </QueryClientProvider>,
    );
    const chip = await screen.findByTestId("model-chip");
    expect(chip).toHaveAccessibleName("Model: Claude Haiku");
    fireEvent.click(chip);
    expect(screen.getByRole("menuitemradio", { name: "Claude Haiku" })).toHaveAttribute("aria-checked", "true");
    mocks.updateConversation.mockClear();
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Default (Claude Sonnet)" }));
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: null }));
  });

  it("says what a change costs once the discussion has messages, and not before (S63-138)", async () => {
    const note = en["ask.modelChangeCost"];
    const { unmount } = wrap(<AskThread id="c1" conversation={{ ...thread, messages: [] } as never} />);
    fireEvent.click(await screen.findByTestId("model-chip"));
    expect(screen.getByRole("menu")).toBeInTheDocument();
    expect(screen.queryByText(note)).not.toBeInTheDocument();
    unmount();

    const messages = [
      { role: "user", content: "What waits for me?", at: "2026-12-13T10:00:00Z" },
      { role: "assistant", content: "Nothing.", at: "2026-12-13T10:00:05Z" },
    ];
    wrap(<AskThread id="c1" conversation={{ ...thread, messages } as never} />);
    fireEvent.click(await screen.findByTestId("model-chip"));
    expect(screen.getByRole("menu")).toHaveAccessibleDescription(note);
  });

  it("chooses with Enter and never sends the message being written", async () => {
    mocks.updateConversation.mockResolvedValue(thread);
    wrap(<AskThread id="c1" conversation={thread as never} />);
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "not yet" } });
    fireEvent.click(await screen.findByTestId("model-chip"));
    fireEvent.keyDown(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }), { key: "Enter" });
    await waitFor(() => expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("c1", { model: "local/mistral" }));
    expect(mocks.streamTurn).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Message")).toHaveValue("not yet");
  });

  it("says in plain words when the model may not be given to the discussion", async () => {
    mocks.updateConversation.mockRejectedValue(refusal());
    wrap(<AskThread id="c1" conversation={thread as never} />);
    fireEvent.click(await screen.findByTestId("model-chip"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }));
    expect(await screen.findByText("This one cannot be used in this discussion: choose another, or the default.")).toBeInTheDocument();
  });

  it("says to choose another model when a turn is refused because the chosen one was withdrawn since", async () => {
    // The stream's own `error` event, as the API sends it when the model is no longer allowed (still_choosable).
    mocks.streamTurn.mockImplementation(async (_id: string, _text: string, handlers: TurnHandlers) => {
      dispatchEvent("error", { status: 422, code: "model_not_choosable", detail: "the model `local/mistral` cannot be chosen" }, handlers);
    });
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "local/mistral" } as never} />);
    await screen.findByTestId("model-chip");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "hi" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(en["ask.error.model_not_choosable"])).toBeInTheDocument();
    expect(en["ask.error.model_not_choosable"]).toMatch(/choose another one, or the default/i);
    expect(screen.queryByText(en["ask.error.unknown"])).not.toBeInTheDocument();
    expect(screen.queryByText(/cannot be chosen/)).not.toBeInTheDocument();
  });

  it("is hidden when only one model may be chosen, or when the list cannot be read", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [sonnet], default: sonnet.name });
    const { unmount } = wrap(<AskThread id="c1" conversation={thread as never} />);
    await waitFor(() => expect(mocks.conversationModels).toHaveBeenCalled());
    await screen.findByLabelText("Message");
    expect(screen.queryByTestId("model-chip")).not.toBeInTheDocument();
    unmount();

    mocks.conversationModels.mockRejectedValue(new Error("503"));
    wrap(<AskThread id="c1" conversation={thread as never} />);
    await waitFor(() => expect(mocks.conversationModels).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId("model-chip")).not.toBeInTheDocument();
  });

  it("stays when the chosen model left the list, so the person can go back to the default", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [sonnet], default: sonnet.name });
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "local/mistral" } as never} />);
    expect(await screen.findByTestId("model-chip")).toHaveAccessibleName("Model: local/mistral");
  });

  it("lets the keyboard reach the default when the chosen model left the list", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [haiku, sonnet], default: sonnet.name });
    mocks.updateConversation.mockResolvedValue(thread);
    wrap(<AskThread id="c1" conversation={{ ...thread, model: "platform/strong" } as never} />);
    fireEvent.click(await screen.findByTestId("model-chip"));
    const items = within(screen.getByRole("menu")).getAllByRole("menuitemradio");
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
    fireEvent.click(await screen.findByTestId("model-chip"));
    await waitFor(() => expect(screen.getByRole("menuitemradio", { name: "Claude Haiku" })).toHaveFocus());
  });

  it("reads the default and the profiles in French", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(<AskThread id="c1" conversation={thread as never} />);
    const chip = await screen.findByTestId("model-chip");
    expect(chip).toHaveAccessibleName("Modèle : Claude Sonnet"); // lang: fr-ok
    fireEvent.click(chip);
    expect(screen.getByRole("menuitemradio", { name: "Par défaut (Claude Sonnet)" })).toHaveAttribute("aria-checked", "true"); // lang: fr-ok
    expect(screen.getByRole("menuitemradio", { name: "Claude Haiku" })).toHaveAccessibleDescription(
      "Rapide et léger : des réponses vives, le coût le plus bas.", // lang: fr-ok
    );
    // An administrator's note is not translated: it is shown as written.
    expect(screen.getByRole("menuitemradio", { name: "Mistral (on site)" })).toHaveAccessibleDescription("Runs in our own data centre.");
  });
});

describe("the model chip on the Ask home (S63-92)", () => {
  it("lists what the organisation allows and opens the new discussion with the chosen model", async () => {
    mocks.conversationModels.mockResolvedValue({ ...listed, default: null, items: listed.items.map((m) => ({ ...m, default: false })) });
    opening.openDiscussion.mockResolvedValue({ ...fresh, model: "platform/claude-haiku" });
    wrap(<AskPage />);
    const chip = await screen.findByTestId("model-chip");
    expect(mocks.conversationModels).toHaveBeenCalledWith({ conversation: null, org: "northwind" });
    // No discussion yet: the default is named without a model.
    expect(chip).toHaveAccessibleName("Model: Default");
    fireEvent.click(chip);
    expect(screen.getAllByRole("menuitemradio")[0]).toHaveAccessibleName("Default");
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Claude Haiku" }));
    expect(screen.getByTestId("model-chip")).toHaveAccessibleName("Model: Claude Haiku");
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
    fireEvent.change(screen.getByRole("combobox", { name: "Reasoning effort" }), { target: { value: "high" } });
    fireEvent.click(await screen.findByTestId("model-chip"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Think" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind", model: "local/mistral" });
    expect(mocks.updateConversation).toHaveBeenCalledExactlyOnceWith("new1", { effort: "high" });
  });

  it("sends no model when the default is kept", async () => {
    wrap(<AskPage />);
    await screen.findByTestId("model-chip");
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenCalledExactlyOnceWith(EVERYTHING, { org: "northwind" });
    expect(mocks.updateConversation).not.toHaveBeenCalled();
  });

  it("keeps the person on the home with a plain sentence when the model is refused, with no discussion opened", async () => {
    opening.openDiscussion.mockRejectedValueOnce(refusal());
    wrap(<AskPage />);
    fireEvent.click(await screen.findByTestId("model-chip"));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Mistral (on site)" }));
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This one cannot be used in this discussion: choose another, or the default.");
    expect(nav.push).not.toHaveBeenCalled();
    expect(takeHandOver("new1")).toBeNull();
    expect(mocks.updateConversation).not.toHaveBeenCalled();
    // Nothing was created: back on the default, the next attempt opens the discussion afresh, with no model.
    fireEvent.click(screen.getByTestId("model-chip"));
    fireEvent.click(screen.getAllByRole("menuitemradio")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/ask/new1"));
    expect(opening.openDiscussion).toHaveBeenLastCalledWith(EVERYTHING, { org: "northwind" });
    expect(mocks.updateConversation).not.toHaveBeenCalled();
  });

  it("is hidden on the home when the organisation allows one model", async () => {
    mocks.conversationModels.mockResolvedValue({ items: [sonnet], default: null });
    wrap(<AskPage />);
    await waitFor(() => expect(mocks.conversationModels).toHaveBeenCalled());
    expect(screen.queryByTestId("model-chip")).not.toBeInTheDocument();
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
