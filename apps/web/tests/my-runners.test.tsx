// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { Suspense } from "react";
import { act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RunPage from "@/app/p/[slug]/runs/[id]/page";
import { runAccess, runDiff, runs } from "@/mocks/data";
import MyRunnersPage from "@/app/me/runners/page";
import { OutpostView } from "@/components/outposts/outpost-view";
import { OutpostsList } from "@/components/outposts/outposts-list";
import { RunPlacement, SignInStopNotice } from "@/components/runners/run-placement";
import { api, ApiError } from "@/lib/api";
import {
  CONNECT_CLAUDE_LINK,
  connectClaudeStep,
  dockerLoginCommand,
  LOCAL_LOGIN_COMMAND,
} from "@/lib/my-runners";
import type { Outpost, PersonalRunner, PersonalRunnerInstance } from "@/lib/types";

/**
 * My runner (S89-54, ADR 0262, ADR 0264): the person's instances with what each announced (never a value), Claude
 * connected or not and the one next step, the run page's place and credential, and the administrators' page, which
 * shows a person's own runner apart and offers no approval. No page has a field for a token.
 */
const posture = vi.hoisted(() => ({ value: "organisation" as "organisation" | "personal" }));
vi.mock("next/navigation", () => ({ usePathname: () => "/me/runners", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/sse", () => ({ useEventStream: () => ({ events: [], connected: false, error: null }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      run: vi.fn(),
      workItem: vi.fn(),
      runEvents: vi.fn(),
      runAccess: vi.fn(),
      runDiff: vi.fn(),
      transcript: vi.fn(),
      runLogs: vi.fn(),
      myRunners: vi.fn(),
      authMethods: vi.fn(),
      edition: vi.fn().mockResolvedValue({ version: "0.30.4" }),
      outposts: vi.fn(),
      outpost: vi.fn(),
      outpostInstances: vi.fn(),
      outpostEnrolments: vi.fn().mockResolvedValue({ items: [] }),
      outpostCalls: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
    },
  };
});

const instance = (changes: Partial<PersonalRunnerInstance> = {}): PersonalRunnerInstance => ({
  id: "i-laptop",
  status: "active",
  fingerprint: `SHA256:${"a".repeat(43)}`,
  daemon_version: "0.30.8",
  protocol: 2,
  modes: ["docker"],
  providers: ["claude"],
  capacity: 2,
  runs_running: 1,
  facts: { hostname: "laptop", platform: "darwin/arm64" },
  enrolled_at: "2026-11-30T09:00:00Z",
  approval_step_up_minutes: 15,
  approved_at: "2026-11-30T09:05:00Z",
  last_seen_at: "2026-12-05T09:59:00Z",
  online: true,
  ...changes,
});

const runner = (instances: PersonalRunnerInstance[], changes: Partial<PersonalRunner> = {}): PersonalRunner => ({
  org: "acme",
  slug: "runner-ada",
  owner: "ada@example.com",
  status: "active",
  paused_by: null,
  online: true,
  last_seen_at: "2026-12-05T09:59:00Z",
  instances,
  runs_waiting: 3,
  created_at: "2026-11-30T09:00:00Z",
  ...changes,
});

const outpost = (changes: Partial<Outpost> = {}): Outpost => ({
  slug: "factory-floor",
  display_name: "Factory floor",
  status: "active",
  capabilities: ["tools"],
  epoch: 0,
  online: true,
  last_seen_at: "2026-12-05T09:59:00Z",
  instances: { pending: 0, active: 1, revoked: 0 },
  endpoints: ["tracker"],
  connectors: [],
  control_plane: null,
  door_keys: [],
  created_by: "admin@example.com",
  created_at: "2026-11-01T09:00:00Z",
  personal: false,
  ...changes,
});

function wrap(node: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 0 } } })}>{node}</QueryClientProvider>,
  );
}

beforeEach(() => {
  posture.value = "organisation";
  vi.mocked(api.authMethods).mockImplementation(async () => ({
    posture: posture.value,
    door: posture.value === "personal" ? "loopback" : null,
    methods: [],
  }));
});

describe("My runner", () => {
  it("lists each instance with its modes, the providers it announced, when it was last seen and the runs waiting", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({
      items: [runner([instance(), instance({ id: "i-desk", facts: { hostname: "desk" }, modes: [], providers: [], online: false, last_seen_at: null })])],
    });
    wrap(<MyRunnersPage />);
    const laptop = await screen.findByTestId("instance-i-laptop");
    expect(within(laptop).getByText("laptop")).toBeInTheDocument();
    expect(within(laptop).getByText("docker")).toBeInTheDocument();
    expect(within(laptop).getByText("claude")).toBeInTheDocument();
    expect(within(laptop).getByText(/Running 1 of 2/)).toBeInTheDocument();
    expect(screen.getByTestId("runs-waiting")).toHaveTextContent("3 runs waiting");
    const desk = screen.getByTestId("instance-i-desk");
    expect(within(desk).getByText("none announced")).toBeInTheDocument();
    expect(within(desk).getByText("none announced yet")).toBeInTheDocument();
    expect(within(desk).getByText(/never seen/i)).toBeInTheDocument();
  });

  it("joins several modes, and says the modes and the providers are none separately", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({
      items: [
        runner([
          instance({ modes: ["docker", "native"], providers: [] }),
          instance({ id: "i-desk", facts: { hostname: "desk" }, modes: [], providers: ["claude"] }),
        ]),
      ],
    });
    wrap(<MyRunnersPage />);
    const laptop = await screen.findByTestId("instance-i-laptop");
    expect(within(laptop).getByText("docker, native")).toBeInTheDocument();
    expect(within(laptop).queryByText("none announced yet")).toBeNull();
    expect(within(laptop).getByText("none announced")).toBeInTheDocument();
    const desk = screen.getByTestId("instance-i-desk");
    expect(within(desk).getByText("none announced yet")).toBeInTheDocument();
    expect(within(desk).queryByText("none announced")).toBeNull();
  });

  it("is a list: one row per machine, searched and sorted, with no tick, no Create and no row page (ADR 0265)", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({
      items: [runner([instance(), instance({ id: "i-desk", facts: { hostname: "desk" }, modes: ["native"] })])],
    });
    wrap(<MyRunnersPage />);
    await screen.findByTestId("instance-i-laptop");
    expect(screen.getByRole("table", { name: "Instances" })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByRole("link", { name: /create/i })).toBeNull();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "native" } });
    expect(screen.queryByTestId("instance-i-laptop")).toBeNull();
    expect(screen.getByTestId("instance-i-desk")).toBeInTheDocument();
  });

  it("says one run waiting in the singular", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({ items: [runner([instance()], { runs_waiting: 1 })] });
    wrap(<MyRunnersPage />);
    expect(await screen.findByTestId("runs-waiting")).toHaveTextContent("1 run waiting for an instance to poll");
  });

  it("says Claude connected or not for each instance, and the next step only where it is not", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({
      items: [runner([instance(), instance({ id: "i-desk", facts: { hostname: "desk" }, providers: [] })])],
    });
    wrap(<MyRunnersPage />);
    const laptop = await screen.findByTestId("instance-i-laptop");
    expect(within(laptop).getByTestId("claude-state")).toHaveTextContent("Claude connected");
    expect(screen.queryByTestId("step-i-laptop")).toBeNull();
    const desk = screen.getByTestId("instance-i-desk");
    expect(within(desk).getByTestId("claude-state")).toHaveTextContent("Claude not connected");
    const step = screen.getByTestId("step-i-desk");
    expect(step).toHaveTextContent("Connect Claude on desk");
    expect(within(step).getByRole("link", { name: /Connect Claude window/ })).toHaveAttribute("href", CONNECT_CLAUDE_LINK);
    expect(screen.getAllByTestId("next-step")).toHaveLength(1);
  });

  it("gives the terminal's command on a personal installation, and the image's docker command on Windows", async () => {
    posture.value = "personal";
    vi.mocked(api.myRunners).mockResolvedValue({ items: [runner([instance({ providers: [] })])] });
    const first = wrap(<MyRunnersPage />);
    expect(await screen.findByText(LOCAL_LOGIN_COMMAND)).toBeInTheDocument();
    first.unmount();

    posture.value = "organisation";
    vi.mocked(api.myRunners).mockResolvedValue({
      items: [runner([instance({ providers: [], facts: { hostname: "pc", platform: "windows/amd64" } })])],
    });
    wrap(<MyRunnersPage />);
    const docker = await screen.findByText(/^docker run --rm -i -v /);
    expect(docker.textContent).toBe(dockerLoginCommand("0.30.4"));
    expect(docker.textContent).toContain("personal login claude");
  });

  it("has no field for a token, and names no value", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({ items: [runner([instance({ providers: [] })])] });
    const { container } = wrap(<MyRunnersPage />);
    await screen.findByTestId("next-step");
    // The list's search box finds a machine; nothing else on the page takes typing.
    expect(container.querySelectorAll("input:not([type=search]), textarea, select, [contenteditable]")).toHaveLength(0);
    expect(container.textContent).not.toMatch(/sk-ant-|oauth/i);
  });

  it("says personal runners are not turned on where the route answers 404, not a failed read, and asks once", async () => {
    vi.mocked(api.myRunners)
      .mockReset()
      .mockRejectedValue(
        new ApiError(404, { title: "Not Found", detail: "personal runners are not served on this deployment (`TRANIBOR_PERSONAL_RUNNERS`)" }),
      );
    wrap(<MyRunnersPage />);
    const sentence = await screen.findByText(/Personal runners are not turned on for this deployment/);
    expect(sentence).toHaveTextContent("an administrator turns them on (`global.outposts.personalRunners` in the chart)");
    expect(screen.queryByText(/Could not read/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.queryByText(/You have no runner yet/)).toBeNull();
    expect(api.myRunners).toHaveBeenCalledTimes(1);
  });

  it("still shows any other failure as a failed read with its retry, never as personal runners turned off", async () => {
    vi.mocked(api.myRunners).mockReset().mockRejectedValue(new ApiError(500, { title: "Internal Server Error" }));
    wrap(<MyRunnersPage />);
    expect(await screen.findByText(/Could not read your runners: Internal Server Error/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.queryByText(/not turned on/)).toBeNull();
  });

  it("chooses its step by posture and platform, never by what a credential looks like", () => {
    const mac = { facts: { platform: "darwin/arm64" } };
    expect(connectClaudeStep("organisation", mac, null)).toEqual({ kind: "link", href: "tranibor://connect-claude" });
    expect(connectClaudeStep("personal", mac, null)).toEqual({ kind: "cli", command: "tranibor local runner login claude" });
    expect(connectClaudeStep("organisation", { facts: { platform: "Windows/AMD64" } }, "0.30.4").kind).toBe("docker");
    expect(dockerLoginCommand(null)).toContain("<version>");
  });
});

describe("A run's place and credential", () => {
  it("shows where the run executed and on which credential", () => {
    wrap(<RunPlacement executedAt="outpost:abc123" credential="subscription" />);
    expect(screen.getByTestId("run-executed-at")).toHaveTextContent("On your runner (abc123)");
    expect(screen.getByTestId("run-credential")).toHaveTextContent("Your own subscription");
  });

  it("says the platform ran a gateway run, and says nothing it was not told for an old run", () => {
    const first = wrap(<RunPlacement executedAt="platform" credential="gateway" />);
    expect(screen.getByTestId("run-executed-at")).toHaveTextContent("On the platform");
    expect(screen.getByTestId("run-credential")).toHaveTextContent("The organisation's gateway");
    first.unmount();
    wrap(<RunPlacement executedAt={null} credential={null} />);
    expect(screen.getByTestId("run-executed-at")).toHaveTextContent("Not recorded");
    expect(screen.queryByTestId("run-credential")).toBeNull();
  });

  it("links a run stopped on subscription_login_required to My runner, and no other stop", () => {
    const first = wrap(<SignInStopNotice result={{ reason: "subscription_login_required" }} />);
    expect(screen.getByRole("link", { name: "Open My runner" })).toHaveAttribute("href", "/me/runners");
    first.unmount();
    wrap(<SignInStopNotice result={{ reason: "subscription_limit" }} />);
    expect(screen.queryByTestId("sign-in-stop")).toBeNull();
  });
});

describe("The run page", () => {
  it("shows where the run executed and its credential, and the notice of a sign-in stop with its link", async () => {
    vi.mocked(api.run).mockResolvedValue({
      ...runs[0]!,
      status: "failed",
      executed_at: "outpost:abc123",
      credential: "subscription",
      result: { schema: "tranibor/StageResult/v1", status: "failed", reason: "subscription_login_required", summary: "signed out" },
    } as never);
    vi.mocked(api.workItem).mockResolvedValue({ tracker_key: "demo:inv-1" } as never);
    vi.mocked(api.runAccess).mockResolvedValue(runAccess as never);
    vi.mocked(api.runDiff).mockResolvedValue(runDiff as never);
    vi.mocked(api.transcript).mockResolvedValue({ url: null } as never);
    vi.mocked(api.runEvents).mockResolvedValue([]);
    await act(async () => {
      wrap(
        <Suspense fallback={null}>
          <RunPage params={Promise.resolve({ slug: "netops", id: "r1" })} />
        </Suspense>,
      );
    });
    expect(await screen.findByTestId("run-executed-at")).toHaveTextContent("On your runner (abc123)");
    expect(screen.getByTestId("run-credential")).toHaveTextContent("Your own subscription");
    expect(within(screen.getByTestId("sign-in-stop")).getByRole("link")).toHaveAttribute("href", "/me/runners");
  });
});

describe("The administrators' pages", () => {
  it("show a person's own runner apart, and without any approve action", async () => {
    vi.mocked(api.outposts).mockResolvedValue({
      items: [outpost(), outpost({ slug: "runner-ada", display_name: "runner-ada", personal: true, instances: { pending: 1, active: 0, revoked: 0 } })],
      enabled: true,
      door_signing_key: true,
    });
    wrap(<OutpostsList org="acme" />);
    const apart = await screen.findByTestId("personal-runners");
    expect(within(apart).getByText("runner-ada")).toBeInTheDocument();
    expect(within(screen.getByTestId("outposts")).queryByText("runner-ada")).toBeNull();
    expect(within(screen.getByTestId("outposts")).getByText("Factory floor")).toBeInTheDocument();
    // No gesture on someone's own runner: no tick, and no button but the sortable headers.
    expect(within(apart).queryByRole("checkbox")).toBeNull();
    expect(within(apart).queryByRole("button", { name: /approve|revoke|pause|delete/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /approve/i })).toBeNull();
  });

  it("do not read, approve or enrol the machines of a person's runner", async () => {
    vi.mocked(api.outpost).mockResolvedValue(outpost({ slug: "runner-ada", personal: true, instances: { pending: 1, active: 0, revoked: 0 } }));
    vi.mocked(api.outposts).mockResolvedValue({ items: [], enabled: true, door_signing_key: true });
    wrap(<OutpostView org="acme" slug="runner-ada" />);
    expect(await screen.findByTestId("outpost-personal")).toBeInTheDocument();
    expect(api.outpostInstances).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /approve/i })).toBeNull();
    expect(screen.queryByText(/Enrol an instance/i)).toBeNull();
  });
});
