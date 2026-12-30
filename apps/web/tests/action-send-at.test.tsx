import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DecisionDAction } from "@/components/actions/decision";
import { WaitsForItsDate } from "@/components/actions/send-at";
import { api } from "@/lib/api";
import { dayAndTime } from "@/lib/format";
import type { Action } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, decideAction: vi.fn() } };
});
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));

const post = { id: "act-1", origin: "transition", kind: "k", title: "A post", status: "pending_approval" } as Action;

const mount = (node: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);

beforeEach(() => vi.mocked(api.decideAction).mockReset().mockResolvedValue(post));

describe("an action approved now and sent at a date (ADR 0398)", () => {
  it("sends the instant of the date typed in the approver's own time", async () => {
    mount(<DecisionDAction projet="rh" action={post} />);
    fireEvent.change(screen.getByLabelText(/Send on/), { target: { value: "2027-01-05T08:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Approve, send on that date" }));
    await waitFor(() =>
      expect(api.decideAction).toHaveBeenCalledWith("rh", "act-1", {
        decision: "approve",
        send_at: new Date(2027, 0, 5, 8, 30).toISOString(),
      }),
    );
  });

  it("without a date the approval says nothing of one, and a rejection never does", async () => {
    mount(<DecisionDAction projet="rh" action={post} />);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.decideAction).toHaveBeenLastCalledWith("rh", "act-1", { decision: "approve" }));
    fireEvent.change(screen.getByLabelText(/Send on/), { target: { value: "2027-01-05T08:30" } });
    fireEvent.change(screen.getByLabelText("Reason to reject"), { target: { value: "no" } });
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() =>
      expect(api.decideAction).toHaveBeenLastCalledWith("rh", "act-1", { decision: "reject", reason: "no" }),
    );
  });

  it("offers no date on a call an agent's run waits for", () => {
    mount(<DecisionDAction projet="rh" action={{ ...post, origin: "tool", run_id: "run-1" } as Action} />);
    expect(screen.queryByLabelText(/Send on/)).toBeNull();
  });

  it("once approved for later, says when it leaves and lets an approver stop it, with a reason", async () => {
    const later = new Date(Date.now() + 3 * 24 * 3600 * 1000).toISOString();
    mount(<WaitsForItsDate projet="rh" action={{ ...post, status: "approved", send_at: later } as Action} />);
    expect(screen.getByText(`Approved. It goes out on ${dayAndTime(later)}.`)).toBeInTheDocument();
    const stop = screen.getByRole("button", { name: "Do not send it" });
    expect(stop).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason not to send it"), { target: { value: "wrong figure" } });
    fireEvent.click(stop);
    await waitFor(() =>
      expect(api.decideAction).toHaveBeenCalledWith("rh", "act-1", { decision: "reject", reason: "wrong figure" }),
    );
  });

  it("says nothing of a date once it has left, or when there was none", () => {
    const sent = { ...post, status: "succeeded", send_at: "2027-01-05T07:30:00Z" } as Action;
    const { container } = mount(
      <>
        <WaitsForItsDate projet="rh" action={sent} />
        <WaitsForItsDate projet="rh" action={{ ...post, status: "approved" } as Action} />
      </>,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
