// SPDX-License-Identifier: Apache-2.0
/** Administration › Apps › Updates (S112-44): what changes, who goes first, what happened, and the way back. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppInstallation, AppRollout, AppRolloutStep, InstallableApp } from "@tranibor/contracts/api";
import UpdatesPage from "@/app/admin/apps/updates/page";
import { adminGroups, adminTrail } from "@/components/shell/navigation";
import { api } from "@/lib/api";
import { orgAppApi } from "@/lib/apps/api";
import { appsRollouts as english } from "@/lib/i18n/messages/appsRollouts.en";

const live = vi.hoisted(() => ({ listen: vi.fn() }));
vi.mock("@/lib/live", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/live")>()),
  useLiveRefresh: live.listen,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/apps/updates",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams("app=field%2Fdesk"),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    me: { id: "u1", email: "me@acme.test", memberships: [{ org: "acme", role: "org_admin", project_slug: null }] },
  }),
}));
vi.mock("@/lib/apps/api", () => ({
  orgAppApi: Object.fromEntries(
    ["installable", "installations", "rollouts", "rollout", "startRollout", "controlRollout"].map((name) => [name, vi.fn()]),
  ),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, edition: vi.fn() } };
});

const customer = (slug: string, changes: Partial<AppInstallation> = {}): AppInstallation => ({
  slug,
  plugin: "field",
  app: "desk",
  version: "1.3.0",
  customer: `The ${slug}`,
  status: "ready",
  may_open: true,
  project: { id: `p-${slug}`, slug, name: slug },
  language: "en",
  time_zone: "Europe/Paris",
  currency: "EUR",
  settings: {},
  missing: [],
  people: 1,
  held: 0,
  created_at: "2026-12-01T00:00:00Z",
  ...changes,
});

const step = (slug: string, changes: Partial<AppRolloutStep> = {}): AppRolloutStep => ({
  installation: slug,
  project: slug,
  customer: `The ${slug}`,
  from_version: "1.3.0",
  status: "done",
  ...changes,
});

const run = (changes: Partial<AppRollout> = {}): AppRollout => {
  const steps = changes.steps ?? [step("north"), step("south", { status: "planned" })];
  const count = (status: string) => steps.filter((s) => s.status === status).length;
  return {
    id: "r1",
    app: "field/desk",
    to_version: "1.4.0",
    status: "waiting",
    started_by: "u1",
    started_at: "2026-12-28T08:00:00Z",
    counts: {
      planned: count("planned"),
      running: count("running"),
      done: count("done"),
      unchanged: count("unchanged"),
      failed: count("failed"),
      skipped: count("skipped"),
    },
    steps,
    ...changes,
  };
};

const installable: InstallableApp = {
  plugin: "field",
  app: "desk",
  display: "Field desk",
  version: "1.4.0",
  settings: {},
  roles: [],
  needs: {},
};

function customers(items: AppInstallation[], versions = [{ app: "field/desk", version: "1.3.0", installations: 12 }]) {
  vi.mocked(orgAppApi.installations).mockResolvedValue({ items, meta: { has_more: false, next_cursor: null }, versions });
}

function rollouts(...items: AppRollout[]) {
  vi.mocked(orgAppApi.rollouts).mockResolvedValue({ items, meta: { has_more: false, next_cursor: null } });
  vi.mocked(orgAppApi.rollout).mockImplementation(async (_org, id) => items.find((r) => r.id === id)!);
}

const edition = (features: string[]) => vi.mocked(api.edition).mockResolvedValue({ features } as never);

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <UpdatesPage />
    </QueryClientProvider>,
  );
}

/** A confirmed gesture: its button, then the confirmation's. */
async function confirm(within_: HTMLElement, name: string | RegExp) {
  fireEvent.click(within(within_).getByRole("button", { name }));
  return screen.findByTestId("confirmation");
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(orgAppApi.installable).mockResolvedValue({ items: [installable] });
  customers([customer("north"), customer("south")]);
  rollouts();
  edition(["app_fleet"]);
  vi.mocked(orgAppApi.startRollout).mockResolvedValue(run());
  vi.mocked(orgAppApi.controlRollout).mockResolvedValue(run({ status: "running" }));
});

describe("the top of the page", () => {
  it("says which version the customers are on, of all of them, and which one is installed", async () => {
    customers(
      [customer("north")],
      [
        { app: "field/desk", version: "1.3.0", installations: 12 },
        { app: "field/desk", version: "1.4.0", installations: 1 },
        { app: "other/app", version: "9.0.0", installations: 7 },
      ],
    );
    show();
    const top = await screen.findByTestId("rollout-versions");
    await waitFor(() => expect(top.textContent).toContain("Version 1.4.0 is installed."));
    expect(top.textContent).toContain("12 customers are on 1.3.0");
    expect(top.textContent).toContain("1 customer is on 1.4.0");
    expect(top.textContent).not.toContain("9.0.0");
    expect(orgAppApi.installations).toHaveBeenCalledWith("acme", expect.objectContaining({ app: "field/desk" }));
  });
});

describe("the community edition", () => {
  it("moves one customer from its row, and offers no pass", async () => {
    edition([]);
    show();
    const table = await screen.findByTestId("rollout-customers");
    const note = await screen.findByText(/Moving several customers at once is not in this edition/);
    expect(note.querySelector("a")).toBeNull();
    const [north] = within(table).getAllByTestId("rollout-customer");
    const asked = await confirm(north!, "Update");
    expect(asked.textContent).toContain("The north");
    expect(asked.textContent).toContain("1.4.0");
    expect(orgAppApi.startRollout).not.toHaveBeenCalled();
    fireEvent.click(within(asked).getByRole("button", { name: "Update" }));
    await waitFor(() =>
      expect(orgAppApi.startRollout).toHaveBeenCalledWith("acme", { app: "field/desk", version: "1.4.0", installations: ["north"] }),
    );
    // The check is for all, and still offers no pass.
    vi.mocked(orgAppApi.startRollout).mockResolvedValue(
      run({ id: null, dry_run: true, status: "planned", steps: [step("north", { status: "planned" }), step("south", { status: "planned" })] }),
    );
    fireEvent.click(screen.getByRole("button", { name: "See what would change" }));
    await screen.findByTestId("rollout-check");
    expect(screen.queryByRole("button", { name: /Update \d+ customers|Update all/ })).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("with the edition's pass", () => {
  it("checks first, says what is missing and who is blocked, then sends the chosen ones first", async () => {
    vi.mocked(orgAppApi.startRollout).mockResolvedValueOnce(
      run({
        id: null,
        dry_run: true,
        status: "planned",
        steps: [
          step("north", { status: "planned", changes: ["workflow reminder changes"], missing: [{ code: "setting", says: "", name: "signature" }] }),
          step("south", { status: "failed", code: "workflow_edited", blocked_by: ["reminder"] }),
          step("east", { status: "planned" }),
        ],
      }),
    );
    show();
    await screen.findByTestId("rollout-customers");
    expect(screen.queryByRole("button", { name: /Update \d+ customers/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "See what would change" }));
    const check = await screen.findByTestId("rollout-check");
    expect(orgAppApi.startRollout).toHaveBeenLastCalledWith("acme", { app: "field/desk", version: "1.4.0", dry_run: true });
    expect(check.textContent).toContain("2 can be updated, 1 cannot");
    const rows = screen.getAllByTestId("rollout-customer");
    // The blocked one comes first.
    expect(rows[0]!.textContent).toContain("The south");
    expect(rows[0]!.textContent).toContain("Cannot be updated");
    expect(rows[1]!.textContent).toContain("The setting “signature” is empty.");
    const box = within(rows[1]!).getByRole("checkbox", { name: "The north goes first" });
    // Not inside the row's link: ticking it opens nothing.
    expect(box.closest("a")).toBeNull();
    fireEvent.click(box);
    const asked = await confirm(document.body, "Update 2 customers");
    fireEvent.click(within(asked).getByRole("button", { name: "Update 2 customers" }));
    await waitFor(() =>
      expect(orgAppApi.startRollout).toHaveBeenLastCalledWith("acme", { app: "field/desk", version: "1.4.0", first: ["north"] }),
    );
    // The check is gone with the update: every customer is listed again.
    await waitFor(() => expect(screen.queryByTestId("rollout-check")).toBeNull());
  });
});

describe("the run", () => {
  it("has words for every state of the contract", () => {
    // The contract's enums, written as types: a state added there stops the build here.
    const states: Record<AppRollout["status"], true> = { planned: true, running: true, waiting: true, stopped: true, done: true };
    const steps: Record<AppRolloutStep["status"], true> = {
      planned: true, running: true, done: true, unchanged: true, failed: true, skipped: true,
    };
    const codes: Record<NonNullable<AppRolloutStep["code"]>, true> = {
      workflow_edited: true, setting_invalid: true, version_changed: true, error: true,
    };
    const words = english as Record<string, string>;
    for (const s of Object.keys(states)) expect(words[`appsRollouts.run.${s}`], s).toBeTruthy();
    for (const s of Object.keys(steps)) {
      expect(words[`appsRollouts.step.${s}`], s).toBeTruthy();
      expect(words[`appsRollouts.check.${s}`], s).toBeTruthy();
      expect(words[`appsRollouts.count.${s}`], s).toBeTruthy();
    }
    for (const c of Object.keys(codes)) expect(words[`appsRollouts.why.${c}`], c).toBeTruthy();
  });

  it("cannot be missed while it waits, and continues or stops after saying what follows", async () => {
    rollouts(run());
    show();
    const card = await screen.findByTestId("rollout-run");
    const waiting = within(card).getByRole("alert");
    expect(waiting.textContent).toContain("Waiting for you");
    expect(waiting.textContent).toContain("1 customer not started");
    // No second update while this one is open, and no way back before it is stopped.
    expect(within(await screen.findByTestId("rollout-customers")).queryByRole("button", { name: "Update" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Go back/ })).toBeNull();
    const asked = await confirm(card, "Continue");
    fireEvent.click(within(asked).getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(orgAppApi.controlRollout).toHaveBeenCalledWith("acme", "r1", { action: "continue" }));
  });

  it("stops after saying that what is done stays done", async () => {
    rollouts(run({ status: "running" }));
    show();
    const card = await screen.findByTestId("rollout-run");
    const asked = await confirm(card, "Stop");
    expect(asked.textContent).toContain("stays done");
    fireEvent.click(within(asked).getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(orgAppApi.controlRollout).toHaveBeenCalledWith("acme", "r1", { action: "stop" }));
    expect(live.listen).toHaveBeenCalledWith("/orgs/acme/activity/stream", expect.any(Function), ["tranibor.app.rollout_updated"]);
  });

  it("says why a customer failed, and links the edited workflow in its project", async () => {
    rollouts(
      run({
        status: "done",
        steps: [step("north"), step("south", { status: "failed", code: "workflow_edited", blocked_by: ["reminder"] })],
      }),
    );
    show();
    const card = await screen.findByTestId("rollout-run");
    const [first] = within(card).getAllByTestId("rollout-step");
    expect(first!.textContent).toContain("The south");
    expect(first!.textContent).toContain("Put the change in the plugin, or remove it");
    expect(within(first!).getByRole("link", { name: "Open the workflow “reminder”" })).toHaveAttribute(
      "href",
      "/p/south/workflows/reminder",
    );
  });

  it("links an edited trigger or schedule to the settings, not to a workflow", async () => {
    rollouts(
      run({
        status: "done",
        steps: [step("south", { status: "failed", code: "workflow_edited", blocked_by: ["trigger:mail", "schedule:invoices"] })],
      }),
    );
    show();
    const card = await screen.findByTestId("rollout-run");
    const linked = (name: string) => within(card).getByRole("link", { name }).getAttribute("href");
    expect(linked("Open the trigger “mail”")).toBe("/p/south/settings/connections");
    expect(linked("Open the settings of the schedule “invoices”")).toBe("/p/south/settings");
  });

  it("goes back only after a confirmation that names the number of customers", async () => {
    // 200 customers: the number is the run's count, not the rows shown.
    const steps = Array.from({ length: 200 }, (_, n) => step(`c${n}`));
    rollouts(run({ status: "done", steps }));
    show();
    const card = await screen.findByTestId("rollout-run");
    expect(within(card).getAllByTestId("rollout-step")).toHaveLength(25);
    expect(card.textContent).toContain("200 updated");
    const asked = await confirm(card, "Go back to 1.3.0");
    expect(asked.textContent).toContain("200 customers");
    expect(orgAppApi.startRollout).not.toHaveBeenCalled();
    fireEvent.click(within(asked).getByRole("button", { name: "Go back to 1.3.0" }));
    await waitFor(() =>
      expect(orgAppApi.startRollout).toHaveBeenCalledWith("acme", {
        app: "field/desk",
        version: "1.3.0",
        installations: steps.map((s) => s.installation),
      }),
    );
  });

  it("is read again every thirty seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      rollouts(run({ status: "running" }));
      show();
      await screen.findByTestId("rollout-run");
      const before = vi.mocked(orgAppApi.rollout).mock.calls.length;
      await vi.advanceTimersByTimeAsync(31_000);
      expect(vi.mocked(orgAppApi.rollout).mock.calls.length).toBeGreaterThan(before);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the way here", () => {
  it("is named in the trail, not taken for a customer", () => {
    const section = adminGroups([], { apps: true }).flatMap((g) => g.entries).find((e) => e.href === "/admin/apps")!;
    expect(adminTrail("/admin/apps/updates", section).map((s) => s.label)).toEqual(["Apps", "Updates"]);
  });
});
