// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConnectorProfiles } from "@/components/connectors/connector-profiles";
import { api, ApiError } from "@/lib/api";
import type { OrgConnector } from "@/lib/types";

/** What a remote MCP server implements (ADR 0387): declared by the administrator, refused with its reasons. */
const who = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { memberships: [{ org: "acme", project_slug: null, role: who.role }] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, pluginProfiles: vi.fn(), updateOrgConnector: vi.fn() } };
});

function show(profiles: OrgConnector["profiles"]) {
  const instance = { name: "shelf", kind: "mcp", type: "mcp", profiles } as unknown as OrgConnector;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ConnectorProfiles org="acme" instance={instance} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  who.role = "org_admin";
  vi.mocked(api.pluginProfiles).mockReset().mockResolvedValue({ items: [{ profile: "notes/notes@1" }] } as never);
  vi.mocked(api.updateOrgConnector).mockReset().mockResolvedValue({} as never);
});
afterEach(cleanup);

describe("the profiles of a remote MCP server", () => {
  it("declares one, and says why it was refused", async () => {
    vi.mocked(api.updateOrgConnector).mockRejectedValue(
      new ApiError(422, { title: "Unprocessable", errors: [{ msg: "`add_note` is not listed" }] } as never),
    );
    show([]);
    fireEvent.click(await screen.findByRole("button", { name: /implements notes\/notes@1/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("`add_note` is not listed");
    expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "shelf", { implements: ["notes/notes@1"] });
  });

  it("does not show an offered profile as one the server implements", async () => {
    show([]);
    expect(await screen.findByText("No profile declared")).toBeTruthy();
    const offered = screen.getByTestId("connector-profiles-offered-shelf");
    expect(offered).not.toHaveAttribute("open");
    expect(offered).toHaveTextContent("Declare a profile (1 available)");
    expect(screen.queryByText("Implemented")).toBeNull();
  });

  it("shows a claim that stopped holding, and withdraws it", async () => {
    show([{ profile: "notes/notes@1", problems: ["`list_notes` changed"] }]);
    expect(await screen.findByText("No longer implemented")).toBeTruthy();
    expect(screen.getByText("`list_notes` changed")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Withdraw notes/notes@1" }));
    await waitFor(() =>
      expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "shelf", { implements: [] }),
    );
  });

  it("is read-only for who is not an administrator", async () => {
    who.role = "viewer";
    show([{ profile: "notes/notes@1", problems: [] }]);
    expect(await screen.findByText("Implemented")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByTestId("connector-profiles-offered-shelf")).toBeNull();
  });
});
