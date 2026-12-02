import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DecisionBar } from "@/components/decision-bar";
import { api } from "@/lib/api";

/**
 * An approval whose Approve abandons the work item (#2401): a work item stopped at "Needs a human" asked
 * "Approve the move to Abandoned?" with Approve as its first, primary button, and one click abandoned the
 * consultation. The request says so (`gives_up`): sending back comes first, abandoning last, confirmed.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, decide: vi.fn() } };
});

const GIVES_UP = { payload: { summary: "Approve the move to Abandoned?", gives_up: true } };

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.decide).mockResolvedValue(undefined as never);
});

describe("an approval that gives the work item up (#2401)", () => {
  it("offers sending back first, and no one-click Approve", () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={GIVES_UP} />);
    const buttons = screen.getAllByRole("button").map((button) => button.textContent);
    expect(buttons[0]).toBe("Send back");
    expect(buttons.at(-1)).toBe("Approve, and give up the work item");
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("abandons only once confirmed", async () => {
    const onDone = vi.fn();
    render(<DecisionBar itemId="wi-1" kind="approval" request={GIVES_UP} onDone={onDone} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve, and give up the work item" }));
    expect(api.decide).not.toHaveBeenCalled();
    expect(screen.getByText(/It ends without its result/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Approve, and give up the work item" }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("wi-1", { kind: "approve" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });

  it("sending back keeps the work item, in one click", async () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={GIVES_UP} />);
    fireEvent.click(screen.getByRole("button", { name: "Send back" }));
    await waitFor(() => expect(api.decide).toHaveBeenCalledWith("wi-1", { kind: "reject", reason: "sent back" }));
  });

  it("any other approval keeps Approve first", () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={{ payload: { summary: "Approve the move to Done?" } }} />);
    expect(screen.getAllByRole("button")[0]).toHaveTextContent("Approve");
  });
});
