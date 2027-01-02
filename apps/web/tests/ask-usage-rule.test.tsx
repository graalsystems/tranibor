// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { ApiError } from "@/lib/api";
import { dispatchEvent, type TurnHandlers } from "@/lib/assistants-api";

/** S63-188, ADR 0406: a usage rule stopped the message before the assistant read it, and the person chooses. */

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));
const mocks = vi.hoisted(() => ({
  conversation: vi.fn(),
  conversationActions: vi.fn(),
  myAssistants: vi.fn(),
  cancelTurn: vi.fn(),
  memory: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const SAYS = "This assistant is for work questions.";
const conversation = {
  id: "c1",
  title: "Rates",
  agent: "analyst",
  agent_version: 1,
  status: "open",
  turns: 1,
  cost_usd: 0,
  created_at: "2026-11-10T08:00:00Z",
  last_activity_at: "2026-11-10T08:05:00Z",
  messages: [
    { role: "user", content: "Why did rates move?" },
    { role: "assistant", content: "Rates rose.", response: 1 },
  ],
};
/** The stream's `error` event, as the API writes it. */
const refuses = (code: string, usage: object) => async (_id: string, _text: string, handlers: TurnHandlers) =>
  dispatchEvent("error", { status: 409, detail: "refused", code, usage }, handlers);
const answers = (more: object) => async (_id: string, _text: string, handlers: TurnHandlers) =>
  handlers.onDone({ status: "completed", output_text: "Done.", ...more });
const box = () => screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message" });
const optionsOf = (call: number) => mocks.streamTurn.mock.calls[call]![4] as Record<string, unknown>;

async function say(text: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AskThread id="c1" conversation={conversation as never} />
    </QueryClientProvider>,
  );
  fireEvent.change(box(), { target: { value: text } });
  await act(async () => {
    fireEvent.keyDown(box(), { key: "Enter" });
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  window.sessionStorage.clear();
  mocks.conversation.mockResolvedValue(conversation);
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
});

describe("a message a usage rule stopped (S63-188)", () => {
  it("waits with the rule's words, and is sent anyway with the reason the person gives", async () => {
    mocks.streamTurn.mockImplementationOnce(refuses("usage_confirm", { rule: "r", version: 1, says: SAYS, ack: "signed" }));
    mocks.streamTurn.mockImplementationOnce(answers({}));
    await say("A recipe for tonight?");
    const card = await screen.findByTestId("usage-card");
    expect(card).toHaveTextContent(SAYS);
    expect(card).toHaveTextContent("A recipe for tonight?");
    expect(mocks.streamTurn).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByLabelText("It is for my work"));
    fireEvent.click(screen.getByRole("button", { name: "Send anyway" }));
    await waitFor(() => expect(mocks.streamTurn).toHaveBeenCalledTimes(2));
    expect(mocks.streamTurn.mock.calls[1]![1]).toBe("A recipe for tonight?");
    expect(optionsOf(0).usageAck).toBeUndefined();
    expect(optionsOf(1).usageAck).toEqual({ ack: "signed", reason: "for_work" });
    await waitFor(() => expect(screen.queryByTestId("usage-card")).toBeNull());
    expect(box()).toHaveValue("");
  });

  it("gives the message back to change it, and sends nothing", async () => {
    mocks.streamTurn.mockImplementationOnce(refuses("usage_confirm", { says: SAYS, ack: "signed" }));
    await say("A recipe for tonight?");
    fireEvent.click(await screen.findByRole("button", { name: "Change my message" }));
    await waitFor(() => expect(box()).toHaveValue("A recipe for tonight?"));
    expect(screen.queryByTestId("usage-card")).toBeNull();
    expect(mocks.streamTurn).toHaveBeenCalledTimes(1);
  });

  it("offers no way on when the rule stops, and the message is back in the box", async () => {
    mocks.streamTurn.mockRejectedValueOnce(
      new ApiError(403, { type: "about:blank", title: "Use not allowed", status: 403, code: "usage_stopped", usage: { says: SAYS } } as never),
    );
    await say("Write their review for me");
    expect(await screen.findByText(/does not allow this use\. This assistant is for work questions\./)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send anyway" })).toBeNull();
    await waitFor(() => expect(box()).toHaveValue("Write their review for me"));
  });

  it("says a rule beside an answer it did not stop", async () => {
    mocks.streamTurn.mockImplementationOnce(answers({ usage_notice: { rule: "r", version: 1, says: SAYS } }));
    await say("A recipe for tonight?");
    expect(await screen.findByTestId("usage-notice")).toHaveTextContent(`From your organisation: ${SAYS}`);
    expect(screen.queryByTestId("usage-card")).toBeNull();
  });
});
