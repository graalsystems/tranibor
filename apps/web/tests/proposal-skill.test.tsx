// SPDX-License-Identifier: Apache-2.0
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProposalCard } from "@/components/ask/proposal-card";
import type { ConversationAction } from "@/lib/assistants-api";
import { setLocale } from "@/lib/i18n";

vi.mock("next/navigation", () => ({ usePathname: () => "/ask" }));

afterEach(() => cleanup());

const TEXT = "---\nname: weekly-note\ndescription: The weekly note.\n---\n\nWrite three lines.\nThen stop.\n";

function proposal(project: string | null, scope = "personal"): ConversationAction {
  return {
    id: "a1",
    conversation_id: "c1",
    need: "tranibor",
    operation: "create_skill",
    arguments: { name: "weekly-note", scope },
    target: { project },
    summary: "Keep the skill weekly-note",
    status: "proposed",
    kind: "write",
    preview: {
      title: "Keep the skill weekly-note",
      lines: [{ label: "Full text", label_key: "label.skill_text", value: TEXT }],
      warnings: [],
    },
  } as unknown as ConversationAction;
}

function card(action: ConversationAction, onConfirm = vi.fn(async () => undefined)) {
  render(<ProposalCard action={action} onConfirm={onConfirm} onCancel={async () => undefined} />);
  return onConfirm;
}

const confirm = () => act(async () => void fireEvent.click(screen.getByRole("button", { name: "Confirm" })));

describe("a proposed skill (S109-11)", () => {
  it("shows its whole text and sends the owner the person chose", async () => {
    const onConfirm = card(proposal("billing-api"));
    expect(screen.getByText("Full text").nextElementSibling?.textContent).toBe(TEXT);
    const owner = screen.getByRole("combobox", { name: "Keep it for" });
    expect(owner).toHaveValue("personal");
    fireEvent.change(owner, { target: { value: "project" } });
    expect(screen.getByRole("option", { name: "The project billing-api" })).toBeInTheDocument();
    await confirm();
    expect(onConfirm).toHaveBeenCalledWith({ fields: { scope: "project" } });
  });

  it("starts on the project when that was proposed, and says it in French", () => {
    setLocale("fr");
    try {
      card(proposal("billing-api", "project"));
      expect(screen.getByRole("combobox", { name: "La garder pour" })).toHaveValue("project"); // lang: fr-ok
    } finally {
      act(() => setLocale("en"));
    }
  });

  it("offers no choice where no project may take it, and sends nothing with the confirmation", async () => {
    const onConfirm = card(proposal(null));
    expect(screen.queryByRole("combobox")).toBeNull();
    await confirm();
    expect(onConfirm).toHaveBeenCalledWith(undefined);
  });
});
