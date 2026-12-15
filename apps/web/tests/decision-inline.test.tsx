import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DecisionInline } from "@/components/ask/decision-inline";
import { draftedVia } from "@/components/ticket/decision-draft";
import { api } from "@/lib/api";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, workItem: vi.fn(), decide: vi.fn(), discardDraft: vi.fn() } };
});

const draft = {
  kind: "approve" as const,
  summary: "Approve: the checks are green",
  note: "The checks are green [1].",
  by: "lea@acme.dev",
  via: { door: "ask" as const, client: "c1" },
  at: "2026-12-02T10:00:00Z",
};

function waiting(withDraft: boolean, extra: Record<string, unknown> = {}) {
  return {
    id: "w1",
    tracker_key: "REC-12",
    pending_request: { id: "r1", kind: "approval", payload: { question: "Ship?" }, requested_at: "2026-12-02T09:00:00Z", draft: withDraft ? draft : null, ...extra },
  };
}

function show(props: Partial<Parameters<typeof DecisionInline>[0]> = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DecisionInline itemId="w1" requestId="r1" {...props} />
    </QueryClientProvider>,
  );
}

describe("the decision bar inside a discussion (S63-64)", () => {
  beforeEach(() => {
    vi.mocked(api.workItem).mockReset();
    vi.mocked(api.decide).mockReset().mockResolvedValue(undefined as never);
    vi.mocked(api.discardDraft).mockReset().mockResolvedValue(undefined as never);
  });

  it("shows the draft labelled to review, with its note, and decides nothing", async () => {
    vi.mocked(api.workItem).mockResolvedValue(waiting(true) as never);
    show();
    expect((await screen.findByTestId("decision-inline-label")).textContent).toBe(en["ask.decision.toReview"]);
    expect(screen.getByTestId("decision-inline-note").textContent).toBe("The checks are green [1].");
    expect(screen.getByRole("button", { name: "Approve" })).toBeTruthy();
    expect(api.decide).not.toHaveBeenCalled();
  });

  it("decides only on the person's click, through the same route as the ticket page", async () => {
    vi.mocked(api.workItem).mockResolvedValue(waiting(true) as never);
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledTimes(1));
    expect(api.decide).toHaveBeenCalledWith("w1", { request_id: "r1", kind: "approve" });
  });

  it("takes the draft into the form and discards it, neither deciding", async () => {
    vi.mocked(api.workItem).mockResolvedValue(waiting(true, { kind: "question", draft: { ...draft, kind: "answer", answer: "Yes", summary: "Answer: Yes" } }) as never);
    show();
    fireEvent.click(await screen.findByRole("button", { name: en["ask.decision.take"] }));
    expect((screen.getByPlaceholderText("Your answer…") as HTMLInputElement).value).toBe("Yes");
    fireEvent.click(screen.getByRole("button", { name: en["ask.decision.discard"] }));
    await waitFor(() => expect(api.discardDraft).toHaveBeenCalledWith("w1", "r1"));
    expect(api.decide).not.toHaveBeenCalled();
  });

  it("offers Prepare my answer on a waiting request without a draft", async () => {
    vi.mocked(api.workItem).mockResolvedValue(waiting(false) as never);
    const prepare = vi.fn();
    show({ onPrepare: prepare });
    fireEvent.click(await screen.findByRole("button", { name: "Prepare my answer" }));
    expect(prepare).toHaveBeenCalledWith("REC-12");
    expect(screen.queryByTestId("decision-inline-draft")).toBeNull();
  });

  it("says so, and offers no bar, when the request no longer waits", async () => {
    vi.mocked(api.workItem).mockResolvedValue({ id: "w1", tracker_key: "REC-12", pending_request: null } as never);
    show();
    expect((await screen.findByTestId("decision-inline-settled")).textContent).toBe("REC-12 no longer waits for you.");
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("names a discussion's draft in words and has a French string for each of its own", () => {
    expect(draftedVia(draft.via)).toBe("the assistant of a discussion");
    for (const key of Object.keys(en).filter((k) => k.startsWith("ask.decision."))) {
      expect(fr[key as keyof typeof fr], key).toBeTruthy();
    }
  });
});
