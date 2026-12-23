// SPDX-License-Identifier: Apache-2.0
/**
 * As whom an automation's scheduled run reads, and its owner's agreement to those reads (S102-12, ADR 0338 §2, §4):
 * each connector's reads said in the person's name or as the connector's own account, the state of the agreement
 * (none, active until a date, not holding and why), the agreement sent with the exact list the server showed, the
 * identity provider's consent followed when the server asks for it, and the revocation.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ReadsInYourName } from "@/components/person-artifacts/automation-delegation";

const mocks = vi.hoisted(() => ({
  artifactDelegation: vi.fn(),
  agreeArtifactDelegation: vi.fn(),
  revokeArtifactDelegation: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const NONE = {
  artifact_id: "a9",
  version: 2,
  script_digest: "sha256:2",
  state: "none" as const,
  agree_to: ["ledger__list_expenses"],
  reads: [
    { connector: "ledger", operations: ["list_expenses"], identity: "person" as const, mode: "user_exchange" },
    { connector: "rates", operations: ["daily_rate"], identity: "connector" as const, mode: null },
  ],
  delegation: null,
};
const ACTIVE = {
  ...NONE,
  state: "active" as const,
  expires_at: "2027-03-20T08:00:00Z",
  delegation: { id: "d1", org: "northwind", assistant: "ask", task: "make", needs: [], granted_at: "2026-12-20T08:00:00Z", expires_at: "2027-03-20T08:00:00Z", status: "active", manifest_digest: "x", artifact: "a9" },
};

function draw() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ReadsInYourName artifact="a9" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.artifactDelegation.mockResolvedValue(NONE);
  mocks.agreeArtifactDelegation.mockResolvedValue(ACTIVE);
  mocks.revokeArtifactDelegation.mockResolvedValue(undefined);
});

describe("ReadsInYourName", () => {
  it("says as whom each connector is read and that nothing scheduled starts without the agreement", async () => {
    draw();
    expect(await screen.findByTestId("reads-ledger-person")).toHaveTextContent("list_expenses: in your name");
    expect(screen.getByTestId("reads-rates-connector")).toHaveTextContent("as the connector's own account");
    expect(screen.getByTestId("automation-delegation-state")).toHaveTextContent("Not agreed");
    expect(screen.getByTestId("automation-delegation-state")).toHaveTextContent("is not started until you agree");
  });

  it("agrees with the exact list the server showed, for the revision it showed, then says until when", async () => {
    mocks.artifactDelegation.mockResolvedValueOnce(NONE).mockResolvedValue(ACTIVE);
    draw();
    fireEvent.click(await screen.findByRole("button", { name: /Agree to the reads in my name/ }));
    await waitFor(() => expect(mocks.agreeArtifactDelegation).toHaveBeenCalledWith("a9", { version: 2, agree_to: ["ledger__list_expenses"] }));
    await waitFor(() => expect(screen.getByTestId("automation-delegation")).toHaveAttribute("data-state", "active"));
    expect(screen.getByTestId("automation-delegation-state")).toHaveTextContent("Until");
    expect(screen.queryByRole("button", { name: /Agree to the reads/ })).toBeNull();
  });

  it("goes to the identity provider when the server asks for its consent", async () => {
    const { ApiError } = await import("@/lib/api");
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign, search: "" });
    mocks.agreeArtifactDelegation.mockRejectedValue(
      new ApiError(409, { title: "Conflict", code: "offline_consent_required", consent_url: "/api/v1/auth/login?consent=t" } as never),
    );
    draw();
    fireEvent.click(await screen.findByRole("button", { name: /Agree to the reads in my name/ }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/api/v1/auth/login?consent=t"));
    vi.unstubAllGlobals();
  });

  it("says why an agreement does not hold, and revokes one", async () => {
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, state: "suspended", reason: "the reads it makes in your name changed since you agreed" });
    draw();
    expect(await screen.findByTestId("automation-delegation-state")).toHaveTextContent("changed since you agreed");
    fireEvent.click(screen.getByRole("button", { name: "Revoke the agreement" }));
    await waitFor(() => expect(mocks.revokeArtifactDelegation).toHaveBeenCalledWith("a9"));
  });

  it("says which bound ends the agreement", async () => {
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, bounded_by: "identity_provider" });
    draw();
    expect(await screen.findByTestId("automation-delegation-state")).toHaveTextContent("your identity provider ends the session then");
  });

  it("does not put it on the provider when the days agreed end it", async () => {
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, bounded_by: "agreement" });
    draw();
    expect(await screen.findByTestId("automation-delegation-state")).toHaveTextContent("Until");
    expect(screen.getByTestId("automation-delegation-state")).not.toHaveTextContent("identity provider");
  });

  it("renews an agreement that still holds, with the reads shown, and says so", async () => {
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, expires_at: new Date(Date.now() + 40 * 86_400_000).toISOString() });
    draw();
    const renew = await screen.findByRole("button", { name: "Renew the agreement" });
    expect(screen.queryByText(/It ends soon/)).toBeNull();
    fireEvent.click(renew);
    await waitFor(() => expect(mocks.agreeArtifactDelegation).toHaveBeenCalledWith("a9", { version: 2, agree_to: ["ledger__list_expenses"] }));
    expect(await screen.findByText(/Agreement renewed/)).toBeInTheDocument();
  });

  it("keeps the renewal from being pressed while a read is refused to the schedule", async () => {
    const refused = [{ connector: "ledger", operation: "list_expenses", code: "connector_off_schedule" as const, sentence: "Off schedules." }];
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, refused_reads: refused });
    draw();
    expect(await screen.findByRole("button", { name: "Renew the agreement" })).toBeDisabled();
  });

  it.each([
    ["within the reminder's default delay", { expires_at: new Date(Date.now() + 3 * 86_400_000).toISOString() }],
    ["once its owner was reminded", { expires_at: new Date(Date.now() + 20 * 86_400_000).toISOString(), delegation: { ...ACTIVE.delegation, reminded_at: "2026-12-20T08:00:00Z" } }],
  ])("puts the renewal forward %s", async (_, over) => {
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, ...over });
    draw();
    expect(await screen.findByText(/It ends soon/)).toBeInTheDocument();
  });

  it("offers no renewal of an agreement that does not hold", async () => {
    mocks.artifactDelegation.mockResolvedValue({ ...ACTIVE, state: "expired", reason: "the delegation has expired" });
    draw();
    expect(await screen.findByRole("button", { name: /Agree to the reads/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Renew the agreement" })).toBeNull();
  });

  it("draws nothing for a recipe that reads nothing", async () => {
    mocks.artifactDelegation.mockResolvedValue({ ...NONE, state: "not_needed", agree_to: [], reads: [] });
    const { container } = draw();
    await waitFor(() => expect(mocks.artifactDelegation).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
