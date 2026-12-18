import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { amountOf, ReplayStage } from "@/components/replay-stage";

/** What the API answers to a replay on a spent budget (`grant_top_up`). */
const refusal = "the work item's budget is spent (-0.06 $ left): replaying the stage needs a top-up — send `top_up_usd`";
const spent = (status = 409, code = "budget_spent") =>
  new Response(JSON.stringify({ title: "State conflict", status, detail: refusal, errors: [{ code, msg: refusal }] }), {
    status,
    headers: { "content-type": "application/problem+json" },
  });
const accepted = () => new Response(JSON.stringify({ status: "accepted" }), { status: 202 });

const sent: unknown[] = [];
function answers(...responses: Response[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init?: RequestInit) => {
      sent.push(JSON.parse(String(init?.body)));
      return Promise.resolve(responses.shift());
    }),
  );
}

describe("replaying a stage (S27-17)", () => {
  beforeEach(() => {
    sent.length = 0;
  });

  it("asks for the amount when the budget is spent, and sends it", async () => {
    answers(spent(), accepted());
    const done = vi.fn();
    render(<ReplayStage workItemId="w1" question="Replay?" onDone={done} />);
    fireEvent.click(screen.getByRole("button", { name: "Replay the stage" }));
    expect(screen.queryByLabelText(/Amount to add/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Replay the stage" }));

    const amount = await screen.findByLabelText(/Amount to add/);
    expect(screen.getByText(/This ticket has spent its budget/)).toBeInTheDocument();
    expect(screen.queryByText(/top_up_usd/)).toBeNull();
    const add = screen.getByRole("button", { name: "Add and replay" });
    expect(add).toBeDisabled();
    for (const wrong of ["0", "-3", "five"]) {
      fireEvent.change(amount, { target: { value: wrong } });
      expect(add).toBeDisabled();
    }
    fireEvent.change(amount, { target: { value: "2,5" } });
    fireEvent.click(add);
    await waitFor(() => expect(done).toHaveBeenCalledTimes(1));
    expect(sent).toEqual([{ action: "rerun_stage" }, { action: "rerun_stage", top_up_usd: 2.5 }]);
  });

  it("asks for no money on another refusal", async () => {
    answers(spent(409, "interpreter_not_running"));
    render(<ReplayStage workItemId="w1" question="Replay?" />);
    fireEvent.click(screen.getByRole("button", { name: "Replay the stage" }));
    fireEvent.click(screen.getByRole("button", { name: "Replay the stage" }));
    expect(await screen.findByText(/needs a top-up/)).toBeInTheDocument();
    expect(screen.queryByLabelText(/Amount to add/)).toBeNull();
  });

  it("reads an amount with a point or a comma", () => {
    expect(["5", "2.5", "2,50", " 3 "].map(amountOf)).toEqual([5, 2.5, 2.5, 3]);
    expect(["", "0", "1e3", "1.234", "-1"].map(amountOf)).toEqual([null, null, null, null, null]);
  });
});
