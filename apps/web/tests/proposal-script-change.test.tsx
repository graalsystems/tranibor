// SPDX-License-Identifier: Apache-2.0
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProposalCard } from "@/components/ask/proposal-card";
import type { ConversationAction } from "@/lib/assistants-api";
import { setLocale } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ usePathname: () => "/ask" }));

afterEach(() => cleanup());

const DIFF = "--- week.html (version 1)\n+++ week.html (proposed)\n@@ -1,2 +1,2 @@\n-total = sum(rows)\n+total = sum(r for r in rows if not r.refunded)\n";

function proposal(change: Record<string, unknown> | null): ConversationAction {
  return {
    id: "a1",
    conversation_id: "c1",
    need: "make",
    operation: "start",
    arguments: { inputs: { question: "Fix the total" } },
    summary: "Make files: Fix the total",
    status: "proposed",
    kind: "launch",
    preview: {
      title: "Make files",
      lines: [{ label: "Question", value: "Fix the total" }],
      warnings: [],
      script_change: change,
    },
  } as unknown as ConversationAction;
}

const card = (change: Record<string, unknown> | null) =>
  render(<ProposalCard action={proposal(change)} onConfirm={async () => undefined} onCancel={async () => undefined} />);

describe("a recipe revised by edits shows what changes (S102-17, ADR 0341 §2)", () => {
  it("shows the assistant's sentence and the server's diff, collapsed until opened", () => {
    card({ summary: "Leaves out the refunded lines before totalling.", diff: DIFF, truncated: false, artifact: "week.html", version: 1 });
    expect(screen.getByTestId("script-change")).toHaveTextContent("What changes Leaves out the refunded lines before totalling.");
    const details = screen.getByTestId("script-diff") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(screen.getByText("Show the change to the script")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Show the change to the script"));
    expect(details.open).toBe(true);
    expect(details.querySelector("pre")?.textContent).toBe(DIFF);
    expect(details).toHaveTextContent("Changes to the script of week.html, version 1");
    expect(screen.queryByText("The change is longer: only its beginning is shown.")).toBeNull();
  });

  it("says when the diff was cut, and in French", () => {
    setLocale("fr");
    try {
      card({ summary: "Retire les remboursements.", diff: DIFF, truncated: true, artifact: "week.html", version: 3 }); // lang: fr-ok
      expect(screen.getByText("Voir la modification du script")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByTestId("script-change")).toHaveTextContent("Ce qui change Retire les remboursements."); // lang: fr-ok
      expect(screen.getByText("La modification est plus longue : seul son début est affiché.")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByTestId("script-diff")).toHaveTextContent("Modifications du script de week.html, version 3"); // lang: fr-ok
    } finally {
      act(() => setLocale("en"));
    }
  });

  it("shows a whole script's sentence without a diff, and nothing for any other proposal", () => {
    card({ summary: "Groups by month instead of by week.", diff: null, truncated: false });
    expect(screen.getByTestId("script-change")).toHaveTextContent("Groups by month instead of by week.");
    expect(screen.queryByTestId("script-diff")).toBeNull();
    cleanup();
    card(null);
    expect(screen.queryByTestId("script-change")).toBeNull();
  });
});
