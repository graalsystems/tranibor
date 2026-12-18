import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DecisionBar, startingValues } from "@/components/decision-bar";
import { api } from "@/lib/api";

vi.mock("@/lib/api", async (importOriginal) => {
  const reel = await importOriginal<typeof import("@/lib/api")>();
  return { ...reel, api: { ...reel.api, decide: vi.fn() } };
});

/**
 * S96-07 (ADR 0308 §7), from a real project on 2026-12-17: the first four tasks were closed with the proofs "ok"
 * and "in git", because the form never read the proof the executor had already written on the work item. The API
 * serves those fields as the task's `defaults`, and the form starts from them.
 */
const proof = {
  payload: {
    summary: "Check the lesson",
    form: {
      type: "object",
      required: ["proof"],
      properties: { proof: { type: "string", title: "Proof" }, note: { type: "string", title: "Note" } },
    },
    defaults: { proof: "https://git.example/lessons/12" },
  },
};

describe("a task's form starts from the work item's fields of the same name", () => {
  it("shows the proof already written, and sends it when the person approves as is", async () => {
    vi.mocked(api.decide).mockResolvedValue({});
    render(<DecisionBar itemId="it-1" kind="task" request={proof} />);
    expect(screen.getByLabelText(/Proof/)).toHaveValue("https://git.example/lessons/12");
    const done = screen.getByRole("button", { name: "Done" });
    expect(done).toBeEnabled();
    fireEvent.click(done);
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith("it-1", {
        kind: "complete",
        values: { proof: "https://git.example/lessons/12" },
        attested: false,
      }),
    );
  });

  it("lets the person change it", async () => {
    vi.mocked(api.decide).mockResolvedValue({});
    render(<DecisionBar itemId="it-1" kind="task" request={proof} />);
    fireEvent.change(screen.getByLabelText(/Proof/), { target: { value: "https://git.example/lessons/13" } });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await waitFor(() =>
      expect(api.decide).toHaveBeenLastCalledWith("it-1", {
        kind: "complete",
        values: { proof: "https://git.example/lessons/13" },
        attested: false,
      }),
    );
  });

  it("reads nothing but an object", () => {
    expect(startingValues({ proof: "x" })).toEqual({ proof: "x" });
    expect(startingValues(undefined)).toEqual({});
    expect(startingValues(["x"])).toEqual({});
    expect(startingValues("x")).toEqual({});
  });
});
