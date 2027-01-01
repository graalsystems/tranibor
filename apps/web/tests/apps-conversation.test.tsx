// SPDX-License-Identifier: Apache-2.0
/** The block `conversation` of an app (S112-46), from the DTO alone, in the app's language. */
import type { AppBlock, AppCard, AppConversation, MyApp } from "@tranibor/contracts/api";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConversationBlock } from "@/components/apps/conversation/conversation-block";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { AppMessagesProvider, loadAppMessages } from "@/lib/apps/i18n";
import { appStoredName } from "@/lib/stored-names";

await loadAppMessages("en");
await loadAppMessages("fr");

const STORED = appStoredName("acme", "field-desk", "conversation.today.ask");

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

const block: AppBlock = {
  id: "ask",
  type: "conversation",
  assistant: { name: "Your secretary", welcome: "Ask me about your reminders." },
};

const card: AppCard = {
  item: "i1",
  title: "Camille",
  status: "waiting",
  seen: "seen-1",
  request_id: "r1",
  choices: [{ id: "leave", label: "Leave it", tone: "quiet", needs_reason: false }],
};

const talk = (over: Partial<AppConversation> = {}): AppConversation => ({
  id: "c1",
  answering: false,
  messages: [],
  ...over,
});

const answered = (text: string, cards?: boolean) =>
  talk({
    messages: [
      { role: "person", text: "Who has not paid me?", at: "2027-01-05T10:00:00Z" },
      {
        role: "assistant",
        text,
        at: "2027-01-05T10:00:05Z",
        ...(cards ? { cards: [{ screen: "reminders", block: "to-send", card }] } : {}),
      },
    ],
  });

const draw = (language: "en" | "fr" = "en") =>
  render(
    <AppMessagesProvider language={language}>
      <main>
        <ConversationBlock org="acme" app={app(language)} screen="today" block={block} />
      </main>
    </AppMessagesProvider>,
  );

const write = (text: string) =>
  fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
const press = (name: string) =>
  act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
  });
const problem = (status: number, code: string) => new ApiError(status, { title: "x", code });

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("the assistant in an app", () => {
  it("opens a discussion with the first message only, and shows the answer with its card", async () => {
    const start = vi.spyOn(appApi, "startConversation").mockResolvedValue(talk());
    const send = vi.spyOn(appApi, "sendMessage").mockResolvedValue(answered("Camille owes you.", true));
    const { container } = draw();
    expect(screen.getByText("Ask me about your reminders.")).toBeTruthy();
    expect(start).not.toHaveBeenCalled();

    write("Who has not paid me?");
    await press("Send");

    expect(start).toHaveBeenCalledWith("acme", "field-desk", { screen: "today", block: "ask" });
    expect(send).toHaveBeenCalledWith("acme", "field-desk", "c1", { text: "Who has not paid me?" });
    expect(await screen.findByText("Camille owes you.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Leave it" })).toBeTruthy();
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("");
    expect((await axe.run(container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
  });

  it("takes a card's choice by the route a screen takes", async () => {
    window.localStorage.setItem(STORED, "c1");
    vi.spyOn(appApi, "conversation").mockResolvedValue(answered("Here.", true));
    const decide = vi
      .spyOn(appApi, "decide")
      .mockResolvedValue({ card: { ...card, status: "stopped", choices: [], request_id: null } });
    draw();
    await screen.findByText("Here.");
    await press("Leave it");
    await waitFor(() => expect(decide).toHaveBeenCalled());
    expect(decide.mock.calls[0]?.slice(0, 3)).toEqual(["acme", "field-desk", "i1"]);
    expect(decide.mock.calls[0]?.[3]).toMatchObject({ screen: "reminders", block: "to-send", choice: "leave" });
  });

  it("draws no HTML, and no link but to a screen of the app", async () => {
    window.localStorage.setItem(STORED, "c1");
    vi.spyOn(appApi, "conversation").mockResolvedValue(
      answered(
        "<img src=x onerror=alert(1)> [reminders](/a/acme/field-desk/s/reminders) " +
          "[away](https://evil.test/) [other](/a/other/app/s/reminders) [bad](javascript:alert(1)) ![p](https://evil.test/p.png)",
      ),
    );
    const { container } = draw();
    await screen.findByRole("link", { name: "reminders" });
    expect([...container.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual([
      "/a/acme/field-desk/s/reminders",
    ]);
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
  });

  it("reads the answer again while it is being written", async () => {
    vi.useFakeTimers();
    window.localStorage.setItem(STORED, "c1");
    const waiting = talk({
      answering: true,
      messages: [{ role: "person", text: "Hello?", at: "2027-01-05T10:00:00Z" }],
    });
    vi.spyOn(appApi, "conversation").mockResolvedValueOnce(waiting).mockResolvedValue(answered("There."));
    draw();
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(screen.getByRole("status").textContent).toBe("Writing the answer…");
    await act(() => vi.advanceTimersByTimeAsync(4000));
    expect(screen.getByText("There.")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("");
  });

  it.each([
    ["budget_exhausted", "The budget of this conversation is used up."],
    ["turn_limit_reached", "This discussion is full. Start a new one."],
    ["assistant_unavailable", "The assistant is not available right now."],
  ])("says what refused a message (%s), and keeps what was written", async (code, words) => {
    vi.spyOn(appApi, "startConversation").mockResolvedValue(talk());
    vi.spyOn(appApi, "sendMessage").mockRejectedValue(problem(409, code));
    draw();
    write("Hello");
    await press("Send");
    expect(screen.getByRole("alert").textContent).toContain(words);
    expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("Hello");
  });

  it("does not say a message was not sent when nothing came back, and says when no answer came", async () => {
    vi.spyOn(appApi, "startConversation").mockResolvedValue(talk());
    vi.spyOn(appApi, "sendMessage").mockRejectedValue(new TypeError("offline"));
    const read = vi.spyOn(appApi, "conversation").mockResolvedValue(
      talk({ messages: [{ role: "person", text: "Hello", at: "2027-01-05T10:00:00Z" }] }),
    );
    draw("fr");
    write("Hello");
    await press("Envoyer");
    await waitFor(() => expect(read).toHaveBeenCalled());
    expect(screen.getByRole("alert").textContent).toContain("Le serveur n’a pas répondu."); // lang: fr-ok
    expect(screen.queryByText("Votre message n’a pas été envoyé.")).toBeNull(); // lang: fr-ok
  });

  it("forgets a discussion that is gone, and starts a new one on request", async () => {
    window.localStorage.setItem(STORED, "c0");
    vi.spyOn(appApi, "conversation").mockRejectedValue(problem(404, "not_found"));
    draw();
    await waitFor(() => expect(window.localStorage.getItem(STORED)).toBeNull());
    vi.spyOn(appApi, "startConversation").mockResolvedValue(talk());
    vi.spyOn(appApi, "sendMessage").mockResolvedValue(answered("Fine."));
    write("Hello");
    await press("Send");
    await screen.findByText("Fine.");
    expect(window.localStorage.getItem(STORED)).toBe("c1");
    await press("New discussion");
    expect(screen.queryByText("Fine.")).toBeNull();
    expect(window.localStorage.getItem(STORED)).toBeNull();
  });
});
