// SPDX-License-Identifier: Apache-2.0
/**
 * The runs of an automation on its page (S102-08, ADR 0334 §9): each run says, in sentences, how it started, the
 * revision it ran, its state, its counts and its batch; one opened shows its calls by operation and as whom they went
 * out (never what they carried), what went wrong and the last lines its script printed, and runs it again after it.
 * The page a notice leads to opens that run. Never raw JSON.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Automation } from "@/components/person-artifacts/automation";

const mocks = vi.hoisted(() => ({
  artifactRecipe: vi.fn(),
  artifactSchedule: vi.fn(),
  artifactRuns: vi.fn(),
  artifactRun: vi.fn(),
  makeArtifactAgain: vi.fn(),
  replayArtifact: vi.fn(),
  writeBatch: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const RECIPE = {
  artifact_id: "a9",
  current_version: 2,
  scheduled_version: null,
  last_batch_id: null,
  revisions: [{ version: 1, last_version: 2, versions: 2, script_digest: "sha256:1", question: "The lines of the week", made_at: "2026-12-01T08:00:00Z", parameters: true, tools: [] }],
};
const FAILURE = "The script ended with exit code 1: its last lines are below.";
const FAILED = {
  work_item_id: "w2",
  key: "TASK-make-2",
  started: "schedule",
  started_at: "2026-12-18T07:00:00Z",
  ended_at: "2026-12-18T07:00:42Z",
  duration_s: 42,
  state: "failed",
  version: 1,
  made_version: null,
  script_digest: "sha256:1",
  params: { month: "2026-12", accounts: [{ code: "A" }, { code: "B" }] },
  reads: 3,
  proposed: 0,
  left_out: 0,
  batch_id: null,
  batch_state: null,
  failure: FAILURE,
};
const MADE = { ...FAILED, work_item_id: "w1", key: "TASK-make-1", started: "discussion", state: "succeeded", made_version: 2, failure: null, reads: 5, proposed: 2, left_out: 1, batch_id: "b1", batch_state: "waiting", params: null };
const DETAIL = {
  ...FAILED,
  calls: [
    { connector: "ledger", operation: "list_lines", access: "read", identity: "person", count: 3, succeeded: 2, refused: 1, failed: 0, first_at: "2026-12-18T07:00:01Z", last_at: "2026-12-18T07:00:09Z" },
    { connector: "target", operation: "record_line", access: "write", identity: null, count: 1, succeeded: 1, refused: 0, failed: 0, first_at: "2026-12-18T07:00:10Z", last_at: "2026-12-18T07:00:10Z" },
  ],
  output: ["line 1", "API_KEY=REDACTED", "Traceback: the script failed"],
};

function draw(run?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <Automation artifact="a9" run={run} />
    </QueryClientProvider>,
  );
}

beforeEach(async () => {
  vi.clearAllMocks();
  const { ApiError } = await import("@/lib/api");
  mocks.artifactRecipe.mockResolvedValue(RECIPE);
  mocks.artifactSchedule.mockRejectedValue(new ApiError(404, { title: "Not found" } as never));
  mocks.artifactRuns.mockResolvedValue({ items: [FAILED, MADE] });
  mocks.artifactRun.mockResolvedValue(DETAIL);
  mocks.makeArtifactAgain.mockResolvedValue({ work_item_id: "w3", key: "TASK-make-3" });
  mocks.writeBatch.mockResolvedValue({ id: "b1", state: "waiting", work_item_id: "w1", run_id: "r1", recipe_digest: "sha256:1", expires_at: "2026-12-25T08:00:00Z", created_at: "2026-12-18T08:00:00Z", lines: [] });
});

describe("the runs of an automation", () => {
  it("lists each run in sentences: how it started, what it ran and made, its counts, its batch and what went wrong", async () => {
    draw();
    const runs = await screen.findByTestId("automation-runs");
    const failed = await within(runs).findByTestId("run-w2");
    expect(within(failed).getByText("Failed")).toBeInTheDocument();
    expect(failed).toHaveTextContent("Run on its schedule on");
    expect(failed).toHaveTextContent("It ran version 1's recipe.");
    expect(failed).toHaveTextContent("It took 42 s.");
    expect(failed).toHaveTextContent("3 read(s) answered, 0 write(s) proposed, 0 left out as already done.");
    expect(failed).toHaveTextContent("Its parameters were: month = 2026-12, accounts = 2 row(s).");
    expect(within(failed).getByRole("alert")).toHaveTextContent(FAILURE);
    const made = within(runs).getByTestId("run-w1");
    expect(made).toHaveTextContent("Made in its discussion on");
    expect(made).toHaveTextContent("It made version 2.");
    expect(made).toHaveTextContent("Its batch: Waiting for you.");
    expect(runs.textContent).not.toContain("{");
    expect(mocks.artifactRun).not.toHaveBeenCalled();
  });

  it("opens a run: its calls as whom, never what they carried, its last lines, and runs it again after it", async () => {
    draw();
    const failed = await screen.findByTestId("run-w2");
    fireEvent.click(within(failed).getByRole("button", { name: "Open this run" }));
    await waitFor(() => expect(mocks.artifactRun).toHaveBeenCalledWith("a9", "w2"));
    const detail = await within(failed).findByTestId("automation-run-detail");
    expect(await within(detail).findByText(/3 call\(s\) of `list_lines` on ledger, as you: 2 answered, 1 refused, 0 failed\./)).toBeInTheDocument();
    expect(within(detail).getByText(/1 call\(s\) of `record_line` on target, sent as nobody/)).toBeInTheDocument();
    expect(within(detail).getByTestId("automation-run-output")).toHaveTextContent("API_KEY=REDACTED");
    fireEvent.click(within(detail).getByRole("button", { name: "Run it again" }));
    await waitFor(() => expect(mocks.makeArtifactAgain).toHaveBeenCalledWith("a9", { after: "w2", version: 1 }));
    expect(await within(detail).findByText("Started again as TASK-make-3.")).toBeInTheDocument();
    await waitFor(() => expect(mocks.artifactRuns).toHaveBeenCalledTimes(2));
  });

  it("opens the run a notice leads to, with its batch", async () => {
    mocks.artifactRun.mockResolvedValue({ ...MADE, calls: [], output: [] });
    draw("w1");
    const made = await screen.findByTestId("run-w1");
    const detail = await within(made).findByTestId("automation-run-detail");
    expect(mocks.artifactRun).toHaveBeenCalledWith("a9", "w1");
    expect(await within(detail).findByText("It called no tool.")).toBeInTheDocument();
    expect(within(detail).queryByTestId("automation-run-output")).toBeNull();
    await waitFor(() => expect(mocks.writeBatch).toHaveBeenCalledWith("b1"));
    expect(await within(detail).findByTestId("automation-batch")).toBeInTheDocument();
  });

  it("opens a run that went well: the figures it computed and what its script printed (S102-16)", async () => {
    mocks.artifactRun.mockResolvedValue({
      ...MADE,
      calls: [],
      output: [],
      printed: ["read 2 orders", "token=[REDACTED]"],
      figures: [
        { name: "total", value: 1150, unit: "EUR", from: [1] },
        { name: "month", value: "2026-11", unit: null, from: [] },
      ],
      figures_refused: null,
      trace: { calls: 2, bytes: 640, max_call_bytes: 65536, max_run_bytes: 4194304 },
    });
    draw("w1");
    const detail = await within(await screen.findByTestId("run-w1")).findByTestId("automation-run-detail");
    const figures = await within(detail).findByTestId("automation-run-figures");
    expect(figures).toHaveTextContent("total: 1150 EUR");
    expect(figures).toHaveTextContent("month: 2026-11");
    expect(within(detail).getByTestId("automation-run-printed")).toHaveTextContent("token=[REDACTED]");
    expect(detail.textContent).not.toContain("{");
  });

  it("says why a run's figures were not kept", async () => {
    mocks.artifactRun.mockResolvedValue({ ...MADE, calls: [], output: [], printed: [], figures: [], figures_refused: "it is not JSON", trace: { calls: 0, bytes: 0, max_call_bytes: 1, max_run_bytes: 1 } });
    draw("w1");
    const detail = await within(await screen.findByTestId("run-w1")).findByTestId("automation-run-detail");
    expect(await within(detail).findByText("Its figures were not kept: it is not JSON")).toBeInTheDocument();
    expect(within(detail).queryByTestId("automation-run-figures")).toBeNull();
  });

  it("replays the current revision on a run, and shows a replay's figures beside that run's (S102-18)", async () => {
    mocks.replayArtifact.mockResolvedValue({ work_item_id: "w4", key: "TASK-make-4" });
    mocks.artifactRun.mockResolvedValue({ ...MADE, calls: [], output: [], printed: [], figures: [], trace: { calls: 2, bytes: 1, max_call_bytes: 1, max_run_bytes: 1 } });
    draw("w1");
    const detail = await within(await screen.findByTestId("run-w1")).findByTestId("automation-run-detail");
    fireEvent.click(await within(detail).findByRole("button", { name: "Replay the current revision on this run" }));
    await waitFor(() => expect(mocks.replayArtifact).toHaveBeenCalledWith("a9", { run: "w1" }));
    expect(await within(detail).findByText(/Replay started as TASK-make-4/)).toBeInTheDocument();
  });

  it("shows a replay's figures beside the run it replayed, and offers neither to run it again nor to replay it", async () => {
    const REPLAY = { ...MADE, work_item_id: "w5", key: "TASK-make-5", started: "replay", made_version: null, batch_id: null, batch_state: null, replay_of: "w1" };
    mocks.artifactRuns.mockResolvedValue({ items: [REPLAY, MADE] });
    mocks.artifactRun.mockResolvedValue({
      ...REPLAY,
      calls: [],
      output: [],
      printed: [],
      figures: [],
      trace: { calls: 2, bytes: 1, max_call_bytes: 1, max_run_bytes: 1 },
      comparison: [
        { name: "total", before: 1150, after: 1200, unit: "EUR", difference: 50, changed: true },
        { name: "orders", before: 2, after: 2, unit: null, difference: 0, changed: false },
        { name: "late", before: null, after: 1, unit: null, difference: null, changed: true },
      ],
    });
    draw("w5");
    const run = await screen.findByTestId("run-w5");
    expect(run).toHaveTextContent("Replayed on an earlier run's recorded answers");
    const detail = await within(run).findByTestId("automation-run-detail");
    const table = await within(detail).findByTestId("automation-run-comparison");
    const rows = within(table).getAllByRole("row").map((row) => row.textContent);
    expect(rows).toEqual(["BeforeAfterDifference".replace(/^/, "Figure"), "total1150 EUR1200 EUR+50", "orders220", "latenot written1"]);
    expect(within(detail).getByText("A replay read no source, wrote nothing and made no version of the tool.")).toBeInTheDocument();
    expect(within(detail).queryByRole("button", { name: "Run it again" })).toBeNull();
    expect(within(detail).queryByRole("button", { name: "Replay the current revision on this run" })).toBeNull();
  });

  it("says when it has not run yet", async () => {
    mocks.artifactRuns.mockResolvedValue({ items: [] });
    draw();
    expect(await screen.findByText("It has not run yet.")).toBeInTheDocument();
  });
});
