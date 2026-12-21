// SPDX-License-Identifier: Apache-2.0
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProposalCard } from "@/components/ask/proposal-card";
import type { ConversationAction } from "@/lib/assistants-api";
import { setLocale } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ usePathname: () => "/ask" }));

afterEach(() => cleanup());

const SCRIPT = "rows = tools.call('pharos__get_engine_overview', {'engine': params['engine']})\nprint(rows)\n";
const PROPOSED_AT = new Date(new Date().setHours(10, 36, 0, 0)).toISOString();

function proposal(preview: Record<string, unknown>): ConversationAction {
  return {
    id: "a2",
    conversation_id: "c1",
    need: "make",
    operation: "start",
    arguments: { inputs: { question: "Weekly engine review" } },
    summary: "Make files: Weekly engine review",
    status: "proposed",
    kind: "launch",
    preview: { title: "Make files", lines: [{ label: "Question", value: "Weekly engine review" }], warnings: [], ...preview },
  } as unknown as ConversationAction;
}

const card = (preview: Record<string, unknown>) =>
  render(<ProposalCard action={proposal(preview)} onConfirm={async () => undefined} onCancel={async () => undefined} />);

const COMPLETE = {
  reads: [{ connector: "pharos", operations: ["get_engine_overview"] }],
  parameters: [
    { name: "engine", label: "Engine", value: "Lyon" },
    { name: "days", label: "Days", value: "" },
  ],
  script: SCRIPT,
  script_truncated: false,
};

describe("two proposals of one make differ on their cards (S63-153)", () => {
  it("shows the reads, the form with its values and the script, folded", () => {
    card({ recipe: COMPLETE });
    expect(screen.getByTestId("recipe-reads")).toHaveTextContent(/^Reads\s*Pharos \(get_engine_overview\)$/);
    expect(screen.getByTestId("recipe-form")).toHaveTextContent("Engine: Lyon");
    expect(screen.getByTestId("recipe-form")).toHaveTextContent("Days: (empty)");
    const details = screen.getByTestId("recipe-script") as HTMLDetailsElement;
    expect(details.open).toBe(false);
    fireEvent.click(screen.getByText("Show the script"));
    expect(details.open).toBe(true);
    expect(details.querySelector("pre")?.textContent).toBe(SCRIPT);
    expect(screen.queryByTestId("proposal-replaces")).toBeNull();
  });

  it("says a make reads no source and has no form, so the bare proposal reads differently", () => {
    card({ recipe: { reads: [], parameters: [], script: "print(1)\n", script_truncated: true } });
    expect(screen.getByTestId("recipe-reads")).toHaveTextContent("No source: only this discussion's files");
    expect(screen.queryByTestId("recipe-form")).toBeNull();
    expect(screen.getByText("The script is longer: only its beginning is shown.")).toBeInTheDocument();
  });

  it("names the proposal it replaced, in French too", () => {
    setLocale("fr");
    try {
      card({ recipe: COMPLETE, replaces: { action: "a1", proposed_at: PROPOSED_AT } });
      expect(screen.getByTestId("proposal-replaces")).toHaveTextContent(/^Remplace la proposition de 10:36$/); // lang: fr-ok
      expect(screen.getByTestId("recipe-reads")).toHaveTextContent(/^Sources lues\s*Pharos \(get_engine_overview\)$/); // lang: fr-ok
      expect(screen.getByText("Voir le script")).toBeInTheDocument(); // lang: fr-ok
    } finally {
      act(() => setLocale("en"));
    }
  });

  it("shows nothing of a recipe for any other proposal", () => {
    card({});
    expect(screen.queryByTestId("proposal-recipe")).toBeNull();
    expect(screen.queryByTestId("proposal-replaces")).toBeNull();
  });
});
