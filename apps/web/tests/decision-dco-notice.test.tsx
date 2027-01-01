import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DecisionBar } from "@/components/decision-bar";
import { api } from "@/lib/api";

/**
 * Approving a merge certifies it under the DCO (ADR TRANIBOR-3): the screen says so before the click and names the
 * declared Git identity, never the account's e-mail address. Without one it says so and approving stays closed.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, decide: vi.fn(), me: vi.fn() } };
});

const ME = { id: "u1", email: "ana@corp.example", memberships: [] };
const GUARDS = { id: "r1", payload: { summary: "Approve the merge?" }, certifies_merge: { workspaces: ["acme/app"] } };
const TASK = { id: "r2", payload: { instructions: "Merge it.", form: { type: "object", properties: {} } }, certifies_merge: { workspaces: ["acme/app"] } };

function wrap(node: ReactNode) {
  return <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.decide).mockResolvedValue(undefined as never);
});

describe("the DCO sentence on a merge approval (ADR TRANIBOR-3)", () => {
  it("names the declared identity and not the account e-mail", async () => {
    vi.mocked(api.me).mockResolvedValue({ ...ME, git_name: "Ana B", git_email: "ana@git.example" } as never);
    render(wrap(<DecisionBar itemId="wi-1" kind="approval" request={GUARDS as never} />));
    const note = await screen.findByTestId("dco-notice");
    expect(note.textContent).toContain("Ana B <ana@git.example>");
    expect(note.textContent).not.toContain("ana@corp.example");
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("without a declared identity: says so, links to the profile, disables approving", async () => {
    vi.mocked(api.me).mockResolvedValue(ME as never);
    render(wrap(<DecisionBar itemId="wi-1" kind="approval" request={GUARDS as never} />));
    expect(await screen.findByTestId("dco-missing")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Declare my Git identity" })).toHaveAttribute("href", "/me/git-identity");
    await waitFor(() => expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled());
  });

  it("a task that guards the merge says it too, and stays closed without an identity", async () => {
    vi.mocked(api.me).mockResolvedValue(ME as never);
    render(wrap(<DecisionBar itemId="wi-1" kind="task" request={TASK as never} />));
    expect(await screen.findByTestId("dco-missing")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Done" })).toBeDisabled();
  });

  it("a request that does not guard the merge shows no such text and reads nothing", () => {
    render(<DecisionBar itemId="wi-1" kind="approval" request={{ payload: { summary: "Approve the plan?" } }} />);
    expect(screen.queryByTestId("dco-notice")).toBeNull();
    expect(screen.queryByTestId("dco-missing")).toBeNull();
    expect(api.me).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(api.decide).toHaveBeenCalled();
  });
});
