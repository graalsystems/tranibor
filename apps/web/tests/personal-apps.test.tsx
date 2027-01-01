// SPDX-License-Identifier: Apache-2.0
/** My apps (S112-76, ADR 0401): what an app will read and do, installing it, and what the person does with it. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppPersonal, AppPersonalList, AppPersonalOffer } from "@tranibor/contracts/api";
import { PersonalApps } from "@/components/me/personal-apps";
import { orgAppApi } from "@/lib/apps/api";
import { myApps as english } from "@/lib/i18n/messages/myApps.en";

vi.mock("@/lib/apps/api", () => ({
  orgAppApi: Object.fromEntries(
    [
      "personalApps",
      "installPersonal",
      "updatePersonal",
      "removePersonal",
      "updatePersonalVersion",
      "linkPersonalPhone",
      "exportPersonal",
      "personalExport",
      "personalExportFile",
    ].map((name) => [name, vi.fn()]),
  ),
}));

const need = {
  connector: "mailbox",
  as: "person" as const,
  reads: ["list_messages"],
  operations: ["send_reply"],
  unshown: { send_reply: ["message_id"] },
};

const offer: AppPersonalOffer = {
  plugin: "my-day",
  app: "my-day",
  display: "My day",
  version: "1.0.0",
  settings: { type: "object", properties: {} },
  needs: [need],
};

const mine: AppPersonal = {
  slug: "my-day-1",
  plugin: "my-day",
  app: "my-day",
  display: "My day",
  version: "1.0.0",
  status: "ready",
  project: { id: "p1", slug: "my-day-1", name: "Me" },
  address: "https://console.test/a/acme/my-day-1",
  language: "en",
  time_zone: "Europe/Paris",
  settings: {},
  missing: [],
  settings_schema: { type: "object", properties: {} },
  agreed: [need],
  update: { version: "1.1.0", digest: "sha256:new", adds: ["`mailbox/search_messages`"], needs: [need] },
  latest_export: { id: "e1", status: "ready", asked_at: "2026-12-30T10:00:00Z" },
};

const show = (list: Partial<AppPersonalList>) => {
  vi.mocked(orgAppApi.personalApps).mockResolvedValue({ enabled: true, offers: [], items: [], ...list });
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PersonalApps org="acme" />
    </QueryClientProvider>,
  );
};

describe("my apps", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("says what an app will read and do, then installs it for the person alone", async () => {
    vi.mocked(orgAppApi.installPersonal).mockResolvedValue(mine);
    show({ offers: [offer] });

    const card = await screen.findByTestId("offer-my-day");
    expect(within(card).getByText("Read: list_messages")).toBeTruthy();
    expect(within(card).getByText("Do, each time after you press: send_reply")).toBeTruthy();
    expect(within(card).getByText(/message_id/)).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: english["myApps.install"] }));

    await waitFor(() => expect(orgAppApi.installPersonal).toHaveBeenCalledTimes(1));
    const [org, body, key] = vi.mocked(orgAppApi.installPersonal).mock.calls[0]!;
    expect([org, body.plugin, body.app]).toEqual(["acme", "my-day", "my-day"]);
    expect(body.slug).toMatch(/^my-day-[0-9a-f]{8}$/);
    expect(key.length).toBeGreaterThan(8);
  });

  it("moves to a newer version by the person's own press, naming the one shown", async () => {
    vi.mocked(orgAppApi.updatePersonalVersion).mockResolvedValue(mine);
    show({ items: [mine] });

    const card = await screen.findByTestId("mine-my-day-1");
    expect(within(card).getByRole("heading", { name: "My day" })).toBeTruthy();
    const update = await screen.findByTestId("update");
    expect(within(update).getByText("`mailbox/search_messages`")).toBeTruthy();
    fireEvent.click(within(update).getByRole("button", { name: english["myApps.update.accept"] }));

    await waitFor(() =>
      expect(orgAppApi.updatePersonalVersion).toHaveBeenCalledWith("acme", "my-day-1", { digest: "sha256:new" }),
    );
  });

  it("shows the phone link and its code to the person who asked", async () => {
    vi.mocked(orgAppApi.linkPersonalPhone).mockResolvedValue({
      link: "https://console.test/a/acme/my-day-1/join#token",
      expires_at: new Date(Date.now() + 15 * 60_000).toISOString(),
    });
    show({ items: [mine] });

    fireEvent.click(await screen.findByRole("button", { name: english["myApps.phone.ask"] }));

    const shown = await screen.findByTestId("phone-link");
    expect(within(shown).getByText(/join#token/)).toBeTruthy();
    expect(within(shown).getByRole("img", { name: english["myApps.phone.qr"] })).toBeTruthy();
  });

  it("saves settings, exports and removes", async () => {
    vi.mocked(orgAppApi.updatePersonal).mockResolvedValue(mine);
    vi.mocked(orgAppApi.exportPersonal).mockResolvedValue({ id: "e2", status: "preparing", asked_at: "2026-12-30T11:00:00Z" });
    vi.mocked(orgAppApi.removePersonal).mockResolvedValue(undefined);
    show({ items: [mine] });

    fireEvent.click(await screen.findByRole("button", { name: "Save" }));
    await waitFor(() => expect(orgAppApi.updatePersonal).toHaveBeenCalled());
    fireEvent.click(screen.getByRole("button", { name: english["myApps.export.ask"] }));
    await waitFor(() => expect(orgAppApi.exportPersonal).toHaveBeenCalledWith("acme", "my-day-1"));
    fireEvent.click(screen.getByRole("button", { name: english["myApps.remove"] }));
    expect(orgAppApi.removePersonal).not.toHaveBeenCalled();
    const confirmation = screen.getByTestId("confirmation");
    fireEvent.click(within(confirmation).getByRole("button", { name: english["myApps.remove"] }));
    await waitFor(() => expect(orgAppApi.removePersonal).toHaveBeenCalledWith("acme", "my-day-1"));
  });

  it("says personal apps are off, and offers neither a phone link nor an update", async () => {
    show({ enabled: false, items: [mine] });

    expect(await screen.findByText(english["myApps.off"])).toBeTruthy();
    expect(screen.queryByRole("button", { name: english["myApps.phone.ask"] })).toBeNull();
    expect(screen.queryByRole("button", { name: english["myApps.update.accept"] })).toBeNull();
    expect(screen.getByRole("button", { name: english["myApps.export.ask"] })).toBeTruthy();
  });
});
