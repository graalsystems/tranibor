// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConnectedAccounts } from "@/components/assistants/connected-accounts";
import type { ConnectedAccount } from "@/lib/assistants-api";
import { dayAndTime } from "@/lib/format";

const { connectedAccounts } = vi.hoisted(() => ({ connectedAccounts: vi.fn() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, connectedAccounts } };
});

const END = "2027-02-26T09:00:00Z";
const account = (over: Partial<ConnectedAccount>): ConnectedAccount => ({
  org: "acme",
  connector: "social-linkedin",
  mode: "user_consent",
  scopes: ["w_member_social"],
  status: "connected",
  created_at: "2026-12-28T09:00:00Z",
  ...over,
});

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ConnectedAccounts />
    </QueryClientProvider>,
  );

describe("My connected accounts (S100-19)", () => {
  beforeEach(() => connectedAccounts.mockReset());

  it("says until when a source that does not renew its access stays connected", async () => {
    connectedAccounts.mockResolvedValue({ items: [account({ expires_at: END, ends_at: END })] });
    show();
    expect(await screen.findByText(new RegExp(`Connect again before ${dayAndTime(END)}`))).toBeInTheDocument();
  });

  it("gives no date for a source that renews, nor for a connection already ended", async () => {
    connectedAccounts.mockResolvedValue({
      items: [
        account({ expires_at: END, ends_at: null }),
        account({ connector: "ended", status: "reconnect", expires_at: END, ends_at: END }),
      ],
    });
    show();
    expect(await screen.findByText("Reconnect needed")).toBeInTheDocument();
    expect(screen.queryByText(/Connect again before/)).toBeNull();
  });
});
