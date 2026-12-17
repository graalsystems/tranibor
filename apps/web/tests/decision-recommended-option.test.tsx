import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DecisionBar } from "@/components/decision-bar";
import { api } from "@/lib/api";

vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return { ...reel, api: { ...reel.api, decide: vi.fn() } };
});

// LEARNING-49 (2026-12-17): three options laid out as buttons in one row, the second ran out of the card,
// and the agent's pick hid as "(default)" inside a label, with no reason given.
describe("the options of a question", () => {
  const long =
    "B: specify the fix now in scripts/scorm_package.py (percent-decode the manifest href before the namelist check)";
  const payload = {
    question: "Which should I specify?",
    options: ["A: wait for LEARNING-19", long, "C: specify both"],
    recommended: long,
    reason: "the module A names does not exist on main; B fixes the only check that does",
  };

  it("are listed one per line, and a long one may wrap", () => {
    render(<DecisionBar itemId="w1" kind="question" request={{ id: "hr-q", payload }} />);
    const list = screen.getByTestId("answer-options");
    const buttons = within(list).getAllByRole("button");
    expect(buttons).toHaveLength(3);
    for (const button of buttons) {
      expect(button.className).toContain("whitespace-normal");
      expect(button.className).toContain("w-full");
      expect(button.className).not.toContain("whitespace-nowrap");
    }
  });

  it("mark the recommended one and say why, tied to it for a screen reader", () => {
    render(<DecisionBar itemId="w1" kind="question" request={{ id: "hr-q", payload }} />);
    const marked = screen.getByRole("button", { name: /percent-decode/ });
    expect(marked).toHaveAttribute("data-recommended", "true");
    expect(within(marked).getByText("Recommended")).toBeInTheDocument();
    const why = screen.getByTestId("recommendation-reason");
    expect(why).toHaveTextContent("Why: the module A names does not exist on main");
    expect(marked).toHaveAttribute("aria-describedby", why.id);
    expect(screen.getAllByText("Recommended")).toHaveLength(1);
  });

  it("a recommendation does not answer: the person picks and sends", async () => {
    vi.mocked(api.decide).mockClear().mockResolvedValue({});
    render(<DecisionBar itemId="w1" kind="question" request={{ id: "hr-q", payload }} />);
    expect(screen.getByRole("button", { name: "Answer" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "C: specify both" }));
    expect(screen.getByRole("button", { name: "C: specify both" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Answer" }));
    await waitFor(() =>
      expect(api.decide).toHaveBeenLastCalledWith("w1", { request_id: "hr-q", kind: "answer", answer: "C: specify both" }),
    );
  });

  it("a recommendation without its reason marks nothing", () => {
    render(
      <DecisionBar itemId="w1" kind="question" request={{ id: "hr-q", payload: { ...payload, reason: " " } }} />,
    );
    expect(screen.queryByText("Recommended")).not.toBeInTheDocument();
    expect(screen.queryByTestId("recommendation-reason")).not.toBeInTheDocument();
  });

  it("a recommendation that is not one of the options marks nothing", () => {
    render(
      <DecisionBar
        itemId="w1"
        kind="question"
        request={{ id: "hr-q", payload: { ...payload, recommended: "D: elsewhere" } }}
      />,
    );
    expect(screen.queryByText("Recommended")).not.toBeInTheDocument();
    expect(screen.queryByTestId("recommendation-reason")).not.toBeInTheDocument();
  });
});
