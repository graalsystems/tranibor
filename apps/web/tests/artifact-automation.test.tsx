// SPDX-License-Identifier: Apache-2.0
/**
 * The console's page of an automation (S102-06, ADR 0334 §1, §3, §4, §6): under the artifact a recipe makes, its owner
 * runs it now, runs an earlier revision (made current again), sets its schedule on a revision and moves it to
 * another, reads what a scheduled run reaches in the server's sentences, and confirms or refuses its last batch line
 * by line; a confirmation refused for an old sign-in says it goes through the sign-in again. Sentences, never raw
 * JSON. An artifact without a recipe draws nothing. Beside a schedule, its owner tests the scheduled run now
 * (S102-27): pending, then the run it started, or the refusal in their language, the schedule left as it was.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Automation, DEFAULT_CRON } from "@/components/person-artifacts/automation";
import { browserTimezone } from "@/lib/schedule";

const mocks = vi.hoisted(() => ({
  artifactRecipe: vi.fn(),
  artifactSchedule: vi.fn(),
  setArtifactSchedule: vi.fn(),
  deleteArtifactSchedule: vi.fn(),
  makeArtifactAgain: vi.fn(),
  writeBatch: vi.fn(),
  confirmWriteBatch: vi.fn(),
  refuseWriteBatch: vi.fn(),
  artifactRuns: vi.fn(),
  artifactDelegation: vi.fn(),
  agreeArtifactDelegation: vi.fn(),
  rehearseArtifactSchedule: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const NEEDS_YOU = "A scheduled run cannot read it: it reads as you (`user_exchange`) and you gave no delegation that covers it.";
const PROPOSES = "It writes: a scheduled run proposes it in its batch, and nothing is written until you confirm the batch, as you.";
const RECIPE = {
  artifact_id: "a9",
  automations: "on" as "on" | "off" | undefined,
  current_version: 3,
  scheduled_version: null as number | null,
  last_batch_id: "b1" as string | null,
  revisions: [
    {
      version: 2,
      last_version: 3,
      versions: 2,
      script_digest: "sha256:2",
      question: "The card expenses of the week, as expense lines",
      made_at: "2026-12-10T08:00:00Z",
      parameters: true,
      tools: [
        { connector: "ledger", operation: "list_expenses", access: "read", on_schedule: "needs_you", sentence: NEEDS_YOU },
        { connector: "target", operation: "record_lines", access: "write", on_schedule: "proposes", sentence: PROPOSES },
      ],
    },
    { version: 1, last_version: 1, versions: 1, script_digest: "sha256:1", question: "The expenses of the week", made_at: "2026-12-01T08:00:00Z", parameters: false, tools: [] },
  ],
};
const SCHEDULE = {
  artifact_id: "a9",
  cron: "0 7 * * 1",
  timezone: "Europe/Paris",
  enabled: true,
  next_run_at: "2026-12-21T06:00:00Z",
  version: 1,
  created_at: "2026-12-01T08:00:00Z",
  updated_at: "2026-12-01T08:00:00Z",
};
const BATCH = {
  id: "b1",
  state: "waiting",
  work_item_id: "w1",
  run_id: "r1",
  recipe_digest: "sha256:2",
  proposed_at: "2026-12-18T08:00:00Z",
  expires_at: "2026-12-25T08:00:00Z",
  created_at: "2026-12-18T08:00:00Z",
  lines: [
    {
      position: 0,
      connector: "target",
      operation: "record_lines",
      key: "E1",
      action_key: "k1",
      summary: "target · record_lines · E1",
      arguments: { amount: 12.5, secret_note: "never shown" },
      state: "proposed",
      outcome: "waiting",
    },
    { position: 1, connector: "target", operation: "record_lines", key: "E2", action_key: "k2", summary: "target · record_lines · E2", arguments: {}, state: "already_done", outcome: "already_done" },
  ],
};

function draw() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Automation artifact="a9" />
    </QueryClientProvider>,
  );
}

beforeEach(async () => {
  vi.clearAllMocks();
  const { ApiError } = await import("@/lib/api");
  mocks.artifactRecipe.mockResolvedValue(RECIPE);
  mocks.artifactSchedule.mockRejectedValue(new ApiError(404, { title: "Not found" } as never));
  mocks.setArtifactSchedule.mockImplementation(async (_id: string, body: Record<string, unknown>) => ({ ...SCHEDULE, ...body, updated_at: "2026-12-18T09:00:00Z" }));
  mocks.makeArtifactAgain.mockResolvedValue({ work_item_id: "w2", key: "TASK-make-7" });
  mocks.writeBatch.mockResolvedValue(BATCH);
  mocks.confirmWriteBatch.mockResolvedValue({ ...BATCH, state: "confirmed", lines: BATCH.lines.map((l) => ({ ...l, outcome: l.outcome === "waiting" ? "written" : l.outcome })) });
  mocks.refuseWriteBatch.mockResolvedValue({ ...BATCH, state: "refused" });
  mocks.artifactRuns.mockResolvedValue({ items: [] });
  mocks.deleteArtifactSchedule.mockResolvedValue(undefined);
  mocks.artifactDelegation.mockResolvedValue({ artifact_id: "a9", version: 1, script_digest: "sha256:1", state: "not_needed", agree_to: [], reads: [] });
  mocks.agreeArtifactDelegation.mockResolvedValue({ artifact_id: "a9", version: 3, script_digest: "sha256:2", state: "active", agree_to: ["ledger__list_expenses"], reads: [] });
  window.sessionStorage.clear();
});

/** The refusal of moving the schedule to a revision whose reads in the owner's name their agreement does not cover. */
async function agreementRequired() {
  const { ApiError } = await import("@/lib/api");
  return new ApiError(409, {
    title: "Conflict",
    detail: "version 3 reads ledger__list_expenses in your name, which your agreement does not cover",
    code: "agreement_required",
    version: 3,
    agree_to: ["ledger__list_expenses"],
  } as never);
}

describe("the page of an automation", () => {
  it("runs it now, and runs an earlier revision, which makes it current again", async () => {
    draw();
    const page = await screen.findByRole("region", { name: "Automation" });
    fireEvent.click(within(page).getByRole("button", { name: "Run it now" }));
    await waitFor(() => expect(mocks.makeArtifactAgain).toHaveBeenCalledWith("a9"));
    expect(await within(page).findByText(/Started \(TASK-make-7\)/)).toBeInTheDocument();

    const revisions = within(page).getByTestId("automation-revisions");
    const newest = within(revisions).getByTestId("revision-2");
    expect(within(newest).getByText("Runs by hand")).toBeInTheDocument();
    expect(within(newest).queryByRole("button", { name: "Run this revision" })).toBeNull();
    fireEvent.click(within(within(revisions).getByTestId("revision-1")).getByRole("button", { name: "Run this revision" }));
    await waitFor(() => expect(mocks.makeArtifactAgain).toHaveBeenCalledWith("a9", { version: 1 }));
  });

  it("sets the schedule on the revision chosen", async () => {
    draw();
    const schedule = await screen.findByTestId("automation-schedule");
    expect(within(schedule).getByText("It runs only when you run it.")).toBeInTheDocument();
    fireEvent.change(within(schedule).getByLabelText("Revision it runs"), { target: { value: "1" } });
    fireEvent.click(within(schedule).getByRole("button", { name: "Set the schedule" }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenCalledWith("a9", { cron: DEFAULT_CRON, timezone: browserTimezone(), enabled: true, version: 1, follow_latest: false }));
  });

  it("sets a schedule that follows the newest revision, and says so (S102-26)", async () => {
    draw();
    let schedule = await screen.findByTestId("automation-schedule");
    fireEvent.change(within(schedule).getByLabelText("Revision it runs"), { target: { value: "latest" } });
    expect(within(schedule).getByText(/Each run takes the newest revision/)).toBeInTheDocument();
    mocks.setArtifactSchedule.mockResolvedValue({ ...SCHEDULE, version: null, follows_latest: true });
    fireEvent.click(within(schedule).getByRole("button", { name: "Set the schedule" }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenCalledWith("a9", { cron: DEFAULT_CRON, timezone: browserTimezone(), enabled: true, follow_latest: true }));
    schedule = await screen.findByTestId("automation-schedule");
    expect(await within(schedule).findByText(/It runs the newest revision, each time/)).toBeInTheDocument();
    expect((within(schedule).getByLabelText("Revision it runs") as HTMLSelectElement).value).toBe("latest");
  });

  it("sets the schedule as a sentence: days of the week or a day of the month, a time, a time zone (S102-13)", async () => {
    draw();
    let schedule = await screen.findByTestId("automation-schedule");
    expect(within(schedule).getByTestId("schedule-picker-sentence")).toHaveTextContent(/^Every Monday at 7:00/);
    fireEvent.click(within(schedule).getByRole("checkbox", { name: "Thursday" }));
    fireEvent.change(within(schedule).getByLabelText("At"), { target: { value: "13:00" } });
    fireEvent.change(within(schedule).getByLabelText("Time zone"), { target: { value: "Europe/Paris" } });
    expect(within(schedule).getByTestId("schedule-picker-sentence")).toHaveTextContent("Every Monday and Thursday at 13:00 (Europe/Paris)");
    fireEvent.click(within(schedule).getByRole("button", { name: "Set the schedule" }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenLastCalledWith("a9", { cron: "0 13 * * 1,4", timezone: "Europe/Paris", enabled: true, version: 3, follow_latest: false }));

    // Saved, the form is drawn again from the schedule the API gave back: it opens on the same choice.
    const again = await screen.findByTestId("automation-schedule-state");
    expect(again).toHaveTextContent(/^Every Monday and Thursday at 13:00 \(Europe\/Paris\); next run/);
    schedule = screen.getByTestId("automation-schedule");
    expect(within(schedule).getByRole("checkbox", { name: "Thursday" })).toBeChecked();
    fireEvent.change(within(schedule).getByLabelText("Repeats"), { target: { value: "monthly" } });
    fireEvent.change(within(schedule).getByLabelText("Day of the month"), { target: { value: "1" } });
    fireEvent.change(within(schedule).getByLabelText("At"), { target: { value: "09:00" } });
    expect(within(schedule).getByTestId("schedule-picker-sentence")).toHaveTextContent("On the 1st of every month at 9:00 (Europe/Paris)");
    fireEvent.click(within(schedule).getByRole("button", { name: "Save the schedule" }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenLastCalledWith("a9", { cron: "0 9 1 * *", timezone: "Europe/Paris", enabled: true, version: 3, follow_latest: false }));
  });

  it("shows the schedule as a sentence with its next run in its zone, and a cron set through the API as is (S102-13)", async () => {
    mocks.artifactSchedule.mockResolvedValue({ ...SCHEDULE, cron: "0 13 * * 4", next_run_at: "2026-12-24T12:00:00Z" });
    const first = draw();
    const state = await screen.findByTestId("automation-schedule-state");
    expect(state).toHaveTextContent("Every Thursday at 13:00 (Europe/Paris); next run Thursday 24 December at 13:00.");
    expect(state).not.toHaveTextContent("0 13 * * 4");
    first.unmount();

    mocks.artifactSchedule.mockResolvedValue({ ...SCHEDULE, cron: "*/90 * * * *", enabled: false, next_run_at: null });
    draw();
    expect(await screen.findByTestId("automation-schedule-state")).toHaveTextContent(
      "The schedule is off: */90 * * * * (Europe/Paris): a cron the console cannot say in words, it runs as written.",
    );
    // The form opens on the cron as is, behind the advanced control, and says the days and time would replace it.
    expect(screen.getByLabelText("Cron (minute hour day month weekday)")).toHaveValue("*/90 * * * *");
    expect(screen.getByText(/This cron is not one the days and time above make/)).toBeInTheDocument();
  });

  it("moves the schedule to another revision, keeping when it runs", async () => {
    mocks.artifactSchedule.mockResolvedValue(SCHEDULE);
    mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, scheduled_version: 1 });
    draw();
    const state = await screen.findByTestId("automation-schedule-state");
    expect(state).toHaveTextContent("It runs the revision of Version 1");
    const revisions = screen.getByTestId("automation-revisions");
    expect(within(within(revisions).getByTestId("revision-1")).getByText("On the schedule")).toBeInTheDocument();
    fireEvent.click(within(within(revisions).getByTestId("revision-2")).getByRole("button", { name: "Move the schedule here" }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenCalledWith("a9", { cron: "0 7 * * 1", timezone: "Europe/Paris", enabled: true, version: 3, follow_latest: false }));
  });

  it("moved to a revision its agreement does not cover, agrees to that revision's reads, then moves there", async () => {
    mocks.artifactSchedule.mockResolvedValue(SCHEDULE);
    mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, scheduled_version: 1 });
    mocks.setArtifactSchedule.mockRejectedValueOnce(await agreementRequired());
    draw();
    await screen.findByTestId("automation-schedule-state");
    const revisions = screen.getByTestId("automation-revisions");
    const newest = within(revisions).getByTestId("revision-2");
    fireEvent.click(within(newest).getByRole("button", { name: "Move the schedule here" }));
    const asked = await within(newest).findByTestId("move-needs-agreement");
    expect(asked).toHaveTextContent("Version 3 reads ledger__list_expenses in your name, which your agreement does not cover");
    // The server's own sentence is not repeated under it: the page says it in the person's language.
    expect(within(revisions).queryByRole("alert")).toBeNull();
    fireEvent.click(within(asked).getByRole("button", { name: "Agree to the reads of version 3 and move the schedule there" }));
    await waitFor(() => expect(mocks.agreeArtifactDelegation).toHaveBeenCalledWith("a9", { version: 3, agree_to: ["ledger__list_expenses"] }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenCalledTimes(2));
    expect(mocks.setArtifactSchedule).toHaveBeenLastCalledWith("a9", { cron: "0 7 * * 1", timezone: "Europe/Paris", enabled: true, version: 3, follow_latest: false });
    await waitFor(() => expect(within(revisions).queryByTestId("move-needs-agreement")).toBeNull());
  });

  it("agreeing goes through the identity provider, and the schedule moves on the way back only when they agreed", async () => {
    const { ApiError } = await import("@/lib/api");
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign, search: "" });
    mocks.artifactSchedule.mockResolvedValue(SCHEDULE);
    mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, scheduled_version: 1 });
    mocks.setArtifactSchedule.mockRejectedValueOnce(await agreementRequired());
    mocks.agreeArtifactDelegation.mockRejectedValue(
      new ApiError(409, { title: "Conflict", code: "offline_consent_required", consent_url: "/api/v1/auth/login?consent=t" } as never),
    );
    const first = draw();
    await screen.findByTestId("automation-schedule-state");
    const newest = within(screen.getByTestId("automation-revisions")).getByTestId("revision-2");
    fireEvent.click(within(newest).getByRole("button", { name: "Move the schedule here" }));
    fireEvent.click(await within(newest).findByRole("button", { name: /Agree to the reads of version 3/ }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/api/v1/auth/login?consent=t"));
    expect(mocks.setArtifactSchedule).toHaveBeenCalledTimes(1);
    first.unmount();

    // Refused at the provider: nothing moves, and nothing is kept for later.
    vi.stubGlobal("location", { ...window.location, assign, search: "?delegation=refused&artifact=a9&reason=no" });
    const refused = draw();
    await screen.findByTestId("automation-revisions");
    await waitFor(() => expect(window.sessionStorage.length).toBe(0));
    expect(mocks.setArtifactSchedule).toHaveBeenCalledTimes(1);
    refused.unmount();

    // Agreed at the provider: the schedule moves to the revision it was for, once.
    window.sessionStorage.setItem("tranibor.move-after-agreement.a9", "3");
    vi.stubGlobal("location", { ...window.location, assign, search: "?delegation=agreed&artifact=a9" });
    draw();
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenCalledTimes(2));
    expect(mocks.setArtifactSchedule).toHaveBeenLastCalledWith("a9", { cron: "0 7 * * 1", timezone: "Europe/Paris", enabled: true, version: 3, follow_latest: false });
    expect(window.sessionStorage.getItem("tranibor.move-after-agreement.a9")).toBeNull();
    vi.unstubAllGlobals();
  });

  it("the schedule's form set on a revision its agreement does not cover offers the same agreement, then saves what the form chose", async () => {
    mocks.artifactSchedule.mockResolvedValue({ ...SCHEDULE, cron: "0 13 * * 4" });
    mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, scheduled_version: 1 });
    mocks.setArtifactSchedule.mockRejectedValueOnce(await agreementRequired());
    draw();
    const schedule = await screen.findByTestId("automation-schedule");
    fireEvent.change(within(schedule).getByLabelText("Revision it runs"), { target: { value: "3" } });
    fireEvent.click(within(schedule).getByRole("button", { name: "Save the schedule" }));
    const asked = await within(schedule).findByTestId("move-needs-agreement");
    expect(within(schedule).queryByRole("alert")).toBeNull();
    fireEvent.click(within(asked).getByRole("button", { name: "Agree to the reads of version 3 and move the schedule there" }));
    await waitFor(() => expect(mocks.agreeArtifactDelegation).toHaveBeenCalledWith("a9", { version: 3, agree_to: ["ledger__list_expenses"] }));
    await waitFor(() => expect(mocks.setArtifactSchedule).toHaveBeenCalledTimes(2));
    expect(mocks.setArtifactSchedule).toHaveBeenLastCalledWith("a9", { cron: "0 13 * * 4", timezone: "Europe/Paris", enabled: true, version: 3, follow_latest: false });
  });

  it("refreshes as whom a scheduled run reads once the schedule is set or removed", async () => {
    mocks.artifactSchedule.mockResolvedValue(SCHEDULE);
    mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, scheduled_version: 1 });
    draw();
    const schedule = await screen.findByTestId("automation-schedule");
    await waitFor(() => expect(mocks.artifactDelegation).toHaveBeenCalled());
    const before = mocks.artifactDelegation.mock.calls.length;
    fireEvent.click(within(schedule).getByRole("button", { name: "Remove the schedule" }));
    await waitFor(() => expect(mocks.deleteArtifactSchedule).toHaveBeenCalledWith("a9"));
    await waitFor(() => expect(mocks.artifactDelegation.mock.calls.length).toBeGreaterThan(before));
  });

  it("says a refusal it knows in the person's language, with the page it sends them to, and any other in the server's words (S102-24)", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.makeArtifactAgain.mockRejectedValueOnce(
      new ApiError(409, { title: "Conflict", detail: "connect your `ledger` account first: open /connectors/ledger", code: "account_not_connected", connect_url: "/connectors/ledger" } as never),
    );
    draw();
    const page = await screen.findByRole("region", { name: "Automation" });
    fireEvent.click(within(page).getByRole("button", { name: "Run it now" }));
    const said = await within(page).findByRole("alert");
    expect(said).toHaveTextContent("Connect your account of the connector this revision reads in your name first.");
    expect(said).not.toHaveTextContent("open /connectors/ledger");
    expect(within(said).getByRole("link", { name: "Connect the account" })).toHaveAttribute("href", "/connectors/ledger");

    mocks.makeArtifactAgain.mockRejectedValueOnce(new ApiError(409, { title: "Conflict", detail: "something only the server can say", code: "a_new_refusal" } as never));
    fireEvent.click(within(page).getByRole("button", { name: "Run it now" }));
    await waitFor(() => expect(within(page).getByRole("alert")).toHaveTextContent("something only the server can say"));
  });

  it("says a schedule that stopped by itself, in the server's sentence", async () => {
    mocks.artifactSchedule.mockResolvedValue({ ...SCHEDULE, enabled: false, next_run_at: null, stopped: "a scheduled run cannot call `ledger__list_expenses`" });
    draw();
    expect(await screen.findByText("It stopped by itself: a scheduled run cannot call `ledger__list_expenses`")).toBeInTheDocument();
  });

  it("says what a scheduled run reaches, operation by operation, in the server's sentences", async () => {
    draw();
    const reach = await screen.findByTestId("automation-reach");
    const read = within(reach).getByTestId("reach-ledger-list_expenses");
    expect(within(read).getByText("Needs you")).toBeInTheDocument();
    expect(within(read).getByText(NEEDS_YOU)).toBeInTheDocument();
    const write = within(reach).getByTestId("reach-target-record_lines");
    expect(within(write).getByText("Proposed")).toBeInTheDocument();
    expect(within(write).getByText(PROPOSES)).toBeInTheDocument();
  });

  it("shows the last batch line by line, never its arguments as JSON, and confirms it", async () => {
    draw();
    const batch = await screen.findByTestId("automation-batch");
    expect(within(batch).getByText("Waiting for you")).toBeInTheDocument();
    expect(within(batch).getByTestId("batch-line-0")).toHaveTextContent("target · record_lines · E1 Waits for your confirmation.");
    expect(within(batch).getByTestId("batch-line-1")).toHaveTextContent("Already there: an earlier run wrote it.");
    expect(batch.textContent).not.toContain("never shown");
    expect(batch.textContent).not.toContain("{");
    fireEvent.click(within(batch).getByRole("button", { name: "Confirm the batch" }));
    await waitFor(() => expect(mocks.confirmWriteBatch).toHaveBeenCalledWith("b1"));
    expect(await within(batch).findByText("Confirmed")).toBeInTheDocument();
    expect(within(batch).getByTestId("batch-line-0")).toHaveTextContent("Written.");
    expect(within(batch).queryByRole("button", { name: "Confirm the batch" })).toBeNull();
  });

  it("says a confirmation that needs a recent sign-in goes through it, and refuses a batch", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.confirmWriteBatch.mockRejectedValue(new ApiError(401, { title: "Authentication too old", errors: [{ error: "step_up_required" }] } as never));
    draw();
    const batch = await screen.findByTestId("automation-batch");
    fireEvent.click(within(batch).getByRole("button", { name: "Confirm the batch" }));
    expect(await within(batch).findByText(/you are sent to sign in again, then back here to confirm/)).toBeInTheDocument();
    fireEvent.click(within(batch).getByRole("button", { name: "Refuse the batch" }));
    await waitFor(() => expect(mocks.refuseWriteBatch).toHaveBeenCalledWith("b1"));
    expect(await within(batch).findByText("Refused")).toBeInTheDocument();
  });

  it("says automations are off instead of offering to run or schedule a recipe that calls connectors (S102-10)", async () => {
    for (const automations of ["off", undefined] as const) {
      mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, automations });
      const { unmount } = draw();
      const page = await screen.findByRole("region", { name: "Automation" });
      expect(within(page).getByTestId("automation-off")).toHaveTextContent("Automations are off in this organisation");
      expect(within(page).queryByRole("button", { name: "Run it now" })).toBeNull();
      expect(within(page).queryByTestId("automation-schedule")).toBeNull();
      const revisions = within(page).getByTestId("automation-revisions");
      expect(within(revisions).getByTestId("revision-1")).toBeInTheDocument();
      expect(within(revisions).queryAllByRole("button")).toEqual([]);
      expect(await within(page).findByTestId("automation-batch")).toBeInTheDocument();
      unmount();
    }
    expect(mocks.makeArtifactAgain).not.toHaveBeenCalled();
  });

  it("keeps the controls of a recipe that calls no connector when automations are off", async () => {
    mocks.artifactRecipe.mockResolvedValue({ ...RECIPE, automations: "off", last_batch_id: null, revisions: RECIPE.revisions.map((r) => ({ ...r, tools: [] })) });
    draw();
    const page = await screen.findByRole("region", { name: "Recipe" });
    expect(within(page).queryByTestId("automation-off")).toBeNull();
    fireEvent.click(within(page).getByRole("button", { name: "Run it now" }));
    await waitFor(() => expect(mocks.makeArtifactAgain).toHaveBeenCalledWith("a9"));
  });

  it("draws nothing for an answer that is not a recipe, as the demo's catch-all `{}`", async () => {
    mocks.artifactRecipe.mockResolvedValue({});
    const logged = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const { container } = draw();
    await waitFor(() => expect(mocks.artifactRecipe).toHaveBeenCalled());
    await act(() => new Promise((settle) => setTimeout(settle, 50)));
    expect(container).toBeEmptyDOMElement();
    expect(logged).not.toHaveBeenCalled(); // the page did not break: a render error empties it too
    logged.mockRestore();
  });

  it("the demo answers a recipe's reads as the API does for an artifact no script made: 409 `no_recipe`", async () => {
    const { mockApi } = await import("@/mocks/data");
    const { ApiError } = await import("@/lib/api");
    for (const path of ["/artifacts/a-release-notes/recipe", "/artifacts/a-release-notes/recipe/params"]) {
      const refused = await mockApi(path).catch((cause: unknown) => cause);
      expect(refused).toBeInstanceOf(ApiError);
      expect((refused as InstanceType<typeof ApiError>).status).toBe(409);
      expect((refused as InstanceType<typeof ApiError>).problem).toMatchObject({ code: "no_recipe" });
    }
  });

  it("tests the scheduled run now beside a schedule, and says the run it started or why it was refused", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.artifactSchedule.mockResolvedValue(SCHEDULE);
    let started: (value: unknown) => void = () => undefined;
    mocks.rehearseArtifactSchedule.mockImplementationOnce(() => new Promise((settle) => (started = settle)));
    mocks.rehearseArtifactSchedule.mockRejectedValueOnce(
      new ApiError(409, { title: "Conflict", detail: "it reads ledger__list_expenses in your name", code: "delegation_required" } as never),
    );
    mocks.artifactRuns.mockResolvedValue({
      items: [
        { work_item_id: "w8", key: "TASK-make-8", started: "rehearsal", started_at: "2026-12-18T08:00:00Z", state: "running", script_digest: "sha256:1", reads: 0, proposed: 0, left_out: 0 },
      ],
    });
    draw();
    const block = await screen.findByTestId("automation-rehearse");
    fireEvent.click(within(block).getByRole("button", { name: "Test the scheduled run now" }));
    expect(await within(block).findByRole("button", { name: "Starting the test…" })).toBeDisabled();
    await waitFor(() => expect(mocks.rehearseArtifactSchedule).toHaveBeenCalledWith("a9"));
    await act(async () => started({ work_item_id: "w8", key: "TASK-make-8" }));
    const said = await within(block).findByTestId("automation-rehearsed");
    expect(said).toHaveTextContent("Test started (TASK-make-8)");
    expect(within(said).getByRole("link", { name: "Open its run" })).toHaveAttribute("href", "/artifacts/a9/runs/w8");
    expect(await screen.findByText(/Test of the scheduled run on/)).toBeInTheDocument();

    fireEvent.click(within(block).getByRole("button", { name: "Test the scheduled run now" }));
    const refused = await within(block).findByTestId("automation-rehearse-refused");
    expect(refused).toHaveAttribute("data-code", "delegation_required");
    expect(refused).toHaveTextContent("you have not agreed to its reads");
    expect(within(block).getByText("The schedule was left as it was.")).toBeInTheDocument();
    expect(mocks.setArtifactSchedule).not.toHaveBeenCalled();
  });

  it("offers no test of the schedule while there is none", async () => {
    draw();
    expect(await screen.findByTestId("automation-schedule")).toBeInTheDocument();
    expect(screen.queryByTestId("automation-rehearse")).toBeNull();
  });

  it("draws nothing for an artifact no make wrote", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.artifactRecipe.mockRejectedValue(new ApiError(409, { title: "Conflict", code: "no_recipe" } as never));
    const { container } = draw();
    await waitFor(() => expect(mocks.artifactRecipe).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("says who can lift a suspended schedule, since when and why, and disables setting and removing it (S108-03)", async () => {
    const suspended = { at: "2026-12-20T09:00:00Z", reason: "It reads more than the report needs." };
    mocks.artifactSchedule.mockResolvedValue({ ...SCHEDULE, next_run_at: null, suspended });
    draw();
    const notice = await screen.findByTestId("automation-schedule-suspended");
    expect(notice).toHaveAttribute("role", "status");
    expect(notice).toHaveTextContent("An administrator suspended this automation on");
    expect(notice).toHaveTextContent("It reads more than the report needs.");
    expect(notice).toHaveTextContent("only an administrator can resume it. You can still run it by hand.");
    const schedule = screen.getByTestId("automation-schedule");
    expect(within(schedule).queryByText(/The schedule is off/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("automation-rehearse"), "a test would run as the schedule the administrator holds").toBeNull();
    expect(within(schedule).getByRole("button", { name: "Save the schedule" })).toBeDisabled();
    expect(within(schedule).getByRole("button", { name: "Remove the schedule" })).toBeDisabled();
    for (const move of screen.getAllByRole("button", { name: "Move the schedule here" })) expect(move).toBeDisabled();
  });

  it("says a refusal for a suspension in its own words (S108-03)", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.setArtifactSchedule.mockRejectedValue(new ApiError(409, { title: "Conflict", code: "automation_suspended" } as never));
    draw();
    const schedule = await screen.findByTestId("automation-schedule");
    fireEvent.click(within(schedule).getByRole("button", { name: "Set the schedule" }));
    expect(await within(schedule).findByRole("alert")).toHaveTextContent("only they can resume it");
  });
});

describe("a read a scheduled run cannot make (S108-02)", () => {
  const REFUSED = [
    { connector: "ledger", operation: "list_expenses", code: "forbidden_by_policy", sentence: "server words" },
    { connector: "people", operation: "list_leaves", code: "connector_off_schedule", sentence: "server words" },
  ];
  const HELD = { artifact_id: "a9", version: 3, script_digest: "sha256:2", state: "none", agree_to: ["ledger__list_expenses"], reads: [{ connector: "ledger", operations: ["list_expenses"], identity: "person" }] };
  const newest = RECIPE.revisions[0]!;
  const HELD_RECIPE = { ...RECIPE, revisions: [{ ...newest, tools: [{ ...newest.tools[0]!, on_schedule: "not_on_schedule" }] }, RECIPE.revisions[1]!] };

  it("says which and why, that a run by hand makes them, and offers neither the schedule nor the agreement", async () => {
    mocks.artifactRecipe.mockResolvedValue(HELD_RECIPE);
    mocks.artifactSchedule.mockResolvedValue(SCHEDULE);
    mocks.artifactDelegation.mockImplementation(async (_id: string, version?: number) => ({ ...HELD, refused_reads: version === 1 ? [] : REFUSED }));
    draw();
    const schedule = await screen.findByTestId("automation-schedule");
    fireEvent.change(within(schedule).getByLabelText("Revision it runs"), { target: { value: "3" } });
    const said = await within(schedule).findByTestId("schedule-refused");
    expect(said).toHaveTextContent("list_expenses of ledger: your organisation's policy forbids it.");
    expect(said).toHaveTextContent("list_leaves of people: an administrator keeps this connector off schedules.");
    expect(said).toHaveTextContent("A run you start by hand still makes them. To schedule it, ask an administrator to allow them.");
    const save = within(schedule).getByRole("button", { name: "Save the schedule" });
    expect(save).toBeDisabled();
    expect(save).toHaveAccessibleDescription(/cannot make these reads/);
    const agreement = await screen.findByTestId("automation-delegation");
    expect(within(agreement).getByRole("button", { name: /Agree to the reads/ })).toBeDisabled();
    expect(within(screen.getByTestId("automation-reach")).getByText("By hand only")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Run it now" })).toBeEnabled();
    expect(within(screen.getByTestId("revision-2")).getByRole("button", { name: "Move the schedule here" })).toBeDisabled();

    // Another revision that reads none of them is scheduled as before.
    fireEvent.change(within(schedule).getByLabelText("Revision it runs"), { target: { value: "1" } });
    await waitFor(() => expect(within(schedule).queryByTestId("schedule-refused")).toBeNull());
    expect(within(schedule).getByRole("button", { name: "Save the schedule" })).toBeEnabled();
  });

  it("says the refusal of the server in the console's words", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.setArtifactSchedule.mockRejectedValue(new ApiError(409, { title: "Conflict", detail: "server words", code: "not_on_schedule" } as never));
    draw();
    const schedule = await screen.findByTestId("automation-schedule");
    fireEvent.click(within(schedule).getByRole("button", { name: "Set the schedule" }));
    expect(await within(schedule).findByRole("alert")).toHaveTextContent("A scheduled run cannot make some of its reads.");
  });
});
