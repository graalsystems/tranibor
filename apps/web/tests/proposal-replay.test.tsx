// SPDX-License-Identifier: Apache-2.0
/**
 * "Replay on the last run" on the card of a proposed revision (S102-18, ADR 0341 §3): shown only on a make
 * proposed in a discussion that made a tool (`target.revises`), it replays the proposed script on the tool's
 * last run before the person confirms anything, and says where the figures come back.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ProposalCard } from "@/components/ask/proposal-card";
import type { ConversationAction } from "@/lib/assistants-api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/assistants" }));

const mocks = vi.hoisted(() => ({ replayArtifact: vi.fn() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const PROPOSED = {
  id: "act-1",
  conversation_id: "c1",
  need: "make",
  operation: "start",
  arguments: { inputs: { question: "The totals", script: "print(1)" } },
  summary: "Make the totals",
  status: "proposed",
  kind: "launch",
  target: { task: "make", installation: "ask", back: "discussion", revises: { artifact: "a9", name: "totals.html" } },
  created_at: "2026-12-20T08:00:00Z",
} as unknown as ConversationAction;

function draw(action: ConversationAction) {
  return render(<ProposalCard action={action} onConfirm={vi.fn()} onCancel={vi.fn()} />);
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.replayArtifact.mockResolvedValue({ work_item_id: "w9", key: "TASK-make-9" });
});

describe("a proposed revision's card", () => {
  it("replays the proposed script on the tool's last run, before anything is confirmed", async () => {
    draw(PROPOSED);
    fireEvent.click(screen.getByRole("button", { name: "Replay on the last run" }));
    await waitFor(() => expect(mocks.replayArtifact).toHaveBeenCalledWith("a9", { action: "act-1" }));
    expect(await screen.findByText(/Replay started as TASK-make-9: it reads nothing from a source/)).toBeInTheDocument();
  });

  it("offers no replay for a proposal that revises no tool, or that was already decided", () => {
    const { unmount } = draw({ ...PROPOSED, target: { task: "make" } } as ConversationAction);
    expect(screen.queryByTestId("proposal-replay")).toBeNull();
    unmount();
    draw({ ...PROPOSED, status: "executed" } as ConversationAction);
    expect(screen.queryByTestId("proposal-replay")).toBeNull();
  });

  it("says why a replay was refused", async () => {
    mocks.replayArtifact.mockRejectedValue(new Error("this tool has not run yet"));
    draw(PROPOSED);
    fireEvent.click(screen.getByRole("button", { name: "Replay on the last run" }));
    expect(await screen.findByText("this tool has not run yet")).toBeInTheDocument();
  });
});
