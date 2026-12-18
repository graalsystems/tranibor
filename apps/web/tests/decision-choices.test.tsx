import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DecisionBar } from "@/components/decision-bar";
import { api } from "@/lib/api";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, decide: vi.fn() } };
});

// #2110 (ADR 0320): a waiting state with two human transitions offered only the first, and the second's
// form was refused. The request now carries every choice, each with its own form; the person picks one.
const AWARD = {
  transition_id: "t-award-buyer",
  to: "awarded",
  kind: "task",
  title: "Award the consultation",
  form: {
    type: "object",
    required: ["awarded_supplier"],
    properties: {
      awarded_supplier: { type: "string", title: "Awarded supplier" },
    },
  },
  attest:
    "I award this consultation on the basis of the files and the memo I read.",
};
const NO_AWARD = {
  transition_id: "t-no-award-buyer",
  to: "not_awarded",
  kind: "task",
  title: "Close without an award",
  instructions: "Say why no supplier is awarded this consultation.",
  form: {
    type: "object",
    required: ["no_award_reason"],
    properties: {
      no_award_reason: { type: "string", title: "Why nobody is awarded" },
    },
  },
  attest: null,
};
const REQUEST = {
  id: "hr-award",
  payload: {
    summary: AWARD.title,
    form: AWARD.form,
    attest: AWARD.attest,
    choices: [AWARD, NO_AWARD],
  },
};

describe("a request that offers several transitions", () => {
  it("lets the person pick one, shows its own form, and names it in the decision", async () => {
    vi.mocked(api.decide).mockClear().mockResolvedValue({});
    render(<DecisionBar itemId="w1" kind="task" request={REQUEST} />);

    expect(screen.getByLabelText("Award the consultation")).toBeChecked();
    expect(screen.getByText(/I attest/)).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText("Close without an award"));
    expect(screen.queryByText(/I attest/)).not.toBeInTheDocument();
    expect(
      screen.getByText("Say why no supplier is awarded this consultation."),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Why nobody is awarded/), {
      target: { value: "Nobody fits." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));

    await waitFor(() =>
      expect(api.decide).toHaveBeenLastCalledWith("w1", {
        request_id: "hr-award",
        kind: "complete",
        transition_id: "t-no-award-buyer",
        values: { no_award_reason: "Nobody fits." },
        attested: false,
      }),
    );
  });

  it("an approval among the choices names its transition when approved", async () => {
    vi.mocked(api.decide).mockClear().mockResolvedValue({});
    const request = {
      id: "hr-2",
      payload: {
        summary: "Ship it",
        choices: [
          {
            transition_id: "t-ship",
            to: "shipped",
            kind: "approval",
            summary: "Ship it",
          },
          {
            transition_id: "t-hold",
            to: "held",
            kind: "approval",
            summary: "Hold it",
          },
        ],
      },
    };
    render(<DecisionBar itemId="w1" kind="approval" request={request} />);
    fireEvent.click(screen.getByLabelText("Hold it"));
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(api.decide).toHaveBeenLastCalledWith("w1", {
        request_id: "hr-2",
        kind: "approve",
        transition_id: "t-hold",
      }),
    );
  });

  it("a request with one transition shows no choice", () => {
    render(
      <DecisionBar
        itemId="w1"
        kind="approval"
        request={{ id: "hr-3", payload: { summary: "One" } }}
      />,
    );
    expect(screen.queryByTestId("decision-choices")).not.toBeInTheDocument();
  });
});
