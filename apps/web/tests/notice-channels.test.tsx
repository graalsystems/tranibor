// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NoticeChannelsCard } from "@/components/account/notice-channels";
import { api } from "@/lib/api";
import type { NoticeChannels } from "@/lib/types";

/**
 * A person's order of notice channels (S89-71, ADR 0246 §4): read in the session's organisation, written whole on
 * each change, and read again from the API (what the API answers is what is shown, not what was sent).
 */
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, myNoticeChannels: vi.fn(), putMyNoticeChannels: vi.fn() } };
});

const order = (channels: NoticeChannels["channels"], is_default = false): NoticeChannels => ({
  org: "acme",
  channels,
  offered: [
    { channel: "web_push", label: null, reach: "ready" },
    { channel: "teams", label: "Microsoft Teams", reach: "link_account" },
    { channel: "email", label: "E-mail", reach: "ready" },
  ],
  is_default,
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NoticeChannelsCard />
    </QueryClientProvider>,
  );
}

const names = () => screen.getAllByTestId(/^notice-channel-/).map((row) => row.getAttribute("data-testid"));

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.myNoticeChannels).mockResolvedValue(order(["web_push", "teams", "email"], true));
  vi.mocked(api.putMyNoticeChannels).mockImplementation(async (body) => order(body.channels));
});

describe("my notice channels (S89-71)", () => {
  it("lists the order in the session's organisation, and says it is the default", async () => {
    show();
    await screen.findByTestId("notice-channel-web_push");
    expect(api.myNoticeChannels).toHaveBeenCalledWith("acme");
    expect(names()).toEqual(["notice-channel-web_push", "notice-channel-teams", "notice-channel-email"]);
    expect(screen.getByTestId("notice-channels-default")).toBeTruthy();
  });

  it("moves a channel up and writes the whole order", async () => {
    show();
    const email = await screen.findByTestId("notice-channel-email");
    fireEvent.click(within(email).getByRole("button", { name: "Move up" }));
    await waitFor(() =>
      expect(api.putMyNoticeChannels).toHaveBeenCalledWith({ org: "acme", channels: ["web_push", "email", "teams"] }),
    );
    await waitFor(() =>
      expect(names()).toEqual(["notice-channel-web_push", "notice-channel-email", "notice-channel-teams"]),
    );
    expect(screen.queryByTestId("notice-channels-default")).toBeNull();
  });

  it("the first channel cannot move up and the last cannot move down", async () => {
    show();
    const first = await screen.findByTestId("notice-channel-web_push");
    expect(within(first).getByRole("button", { name: "Move up" })).toHaveProperty("disabled", true);
    expect(within(screen.getByTestId("notice-channel-email")).getByRole("button", { name: "Move down" })).toHaveProperty(
      "disabled",
      true,
    );
  });

  it("removes a channel, then adds it back at the end; an empty order is written as it is", async () => {
    vi.mocked(api.myNoticeChannels).mockResolvedValue(order(["teams"]));
    show();
    fireEvent.click(within(await screen.findByTestId("notice-channel-teams")).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(api.putMyNoticeChannels).toHaveBeenLastCalledWith({ org: "acme", channels: [] }));
    expect(await screen.findByTestId("notice-channels-none")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Add E-mail" }));
    await waitFor(() => expect(api.putMyNoticeChannels).toHaveBeenLastCalledWith({ org: "acme", channels: ["email"] }));
  });

  it("offers only what the organisation offers, and says which channel still needs my account", async () => {
    vi.mocked(api.myNoticeChannels).mockResolvedValue(order(["teams"]));
    show();
    const teams = await screen.findByTestId("notice-channel-teams");
    expect(within(teams).getByRole("link", { name: "Link your account to be reached here" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add Web Push (your devices)" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Slack/ })).toBeNull();
  });

  it("names a provider by its own label, and two channels of one provider by their connector", async () => {
    vi.mocked(api.myNoticeChannels).mockResolvedValue({
      ...order(["pager"]),
      offered: [
        { channel: "pager", label: "Acme pager", reach: "ready" },
        { channel: "relay", label: "E-mail", reach: "ready" },
        { channel: "backup", label: "E-mail", reach: "ready" },
      ],
    });
    show();
    expect((await screen.findByTestId("notice-channel-pager")).textContent).toContain("1. Acme pager");
    expect(screen.getByRole("button", { name: "Add E-mail (relay)" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add E-mail (backup)" })).toBeTruthy();
  });

  it("says so when the organisation offers nothing, and calls no empty list a default order", async () => {
    vi.mocked(api.myNoticeChannels).mockResolvedValue({ org: "acme", channels: [], offered: [], is_default: true });
    show();
    expect(await screen.findByTestId("notice-channels-not-offered")).toBeTruthy();
    expect(screen.queryByTestId("notice-channels-default")).toBeNull();
    // Nothing to move, remove or add: only the (i) that says how the order works (S91-34).
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["About Where I am told"]);
  });

  it("shows the API's refusal and keeps the order it had", async () => {
    vi.mocked(api.putMyNoticeChannels).mockRejectedValue(new Error("a channel may be listed once"));
    show();
    fireEvent.click(
      within(await screen.findByTestId("notice-channel-teams")).getByRole("button", { name: "Move up" }),
    );
    expect(await screen.findByText("a channel may be listed once")).toBeTruthy();
    expect(names()).toEqual(["notice-channel-web_push", "notice-channel-teams", "notice-channel-email"]);
  });
});
