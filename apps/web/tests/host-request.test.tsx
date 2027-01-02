import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HostRequest, hostRequestsOf } from "@/components/host-request";
import { api } from "@/lib/api";
import type { HumanRequest } from "@/lib/types";

/**
 * An agent's request for a host (TRANIBOR-48) is shown on the work item with what a person decides on: the host,
 * the agent's reason as plain text, the step that waits and the sentence the server wrote about what approving
 * opens. Approve and Refuse post the decision with the request's id; a refusal of the API is shown as it came.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, decide: vi.fn() } };
});

const REQUEST = {
  id: "req-host",
  kind: "capability",
  transition_id: "t-implement",
  requested_at: "2027-01-01T19:46:00Z",
  payload: {
    kind: "host",
    name: "temporal.download",
    reason: "<img src=x onerror=alert(1)> it downloads the history",
    step: "To do → Implemented",
    opens:
      "Adds `temporal.download` to the network allowlist of project billing-api: every run of the project, not only this step",
  },
} as unknown as HumanRequest;

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.decide).mockResolvedValue(undefined as never);
});

describe("an agent's request for a host", () => {
  it("shows the host, the reason as text, the waiting step and what approving opens", () => {
    const { container } = render(
      <HostRequest itemId="wi-1" request={REQUEST} />,
    );
    expect(screen.getByText(/temporal\.download\./)).toBeInTheDocument();
    expect(screen.getByTestId("host-request-reason")).toHaveTextContent(
      "<img src=x onerror=alert(1)>",
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByTestId("host-request-step")).toHaveTextContent(
      "To do → Implemented",
    );
    expect(screen.getByTestId("host-request-opens")).toHaveTextContent(
      "every run of the project, not only this step",
    );
  });

  it("approves with the request's id", async () => {
    const onDone = vi.fn();
    render(<HostRequest itemId="wi-1" request={REQUEST} onDone={onDone} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Approve and run the step again" }),
    );
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith("wi-1", {
        request_id: "req-host",
        kind: "approve",
      }),
    );
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });

  it("refuses with the request's id", async () => {
    render(<HostRequest itemId="wi-1" request={REQUEST} />);
    fireEvent.click(screen.getByRole("button", { name: "Refuse" }));
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith("wi-1", {
        request_id: "req-host",
        kind: "reject",
      }),
    );
  });

  it.each([
    [
      "403",
      "insufficient rights: `policy:write` needs a higher role (roles that hold it: org_admin)",
    ],
    [
      "422",
      "`temporal.download` would still not be reachable: the organisation denies it",
    ],
    [
      "409",
      "the interpreter is not running; the host is open: replay the stage when it runs",
    ],
  ])("shows a %s as the API worded it", async (_status, message) => {
    vi.mocked(api.decide).mockRejectedValue(new Error(message));
    const onDone = vi.fn();
    render(<HostRequest itemId="wi-1" request={REQUEST} onDone={onDone} />);
    fireEvent.click(
      screen.getByRole("button", { name: "Approve and run the step again" }),
    );
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(onDone).not.toHaveBeenCalled();
  });

  it("picks the host requests among the open ones", () => {
    const other = {
      ...REQUEST,
      id: "q",
      kind: "question",
    } as unknown as HumanRequest;
    expect(hostRequestsOf([other, REQUEST]).map((r) => r.id)).toEqual([
      "req-host",
    ]);
    expect(hostRequestsOf(undefined)).toEqual([]);
  });
});
