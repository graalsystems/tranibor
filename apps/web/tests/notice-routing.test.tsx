// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgNoticeRulesAdmin } from "@/components/admin/org-notice-rules";
import { NotificationsSection } from "@/components/project-settings/notifications-section";
import { api } from "@/lib/api";
import type { ConnectorDto, NoticeOptions, NoticeRecordList, OrgNoticeRules, ProjectDto } from "@/lib/types";

/** Where a project's and an organisation's notices go (ADR 0294 §3, §4, §8): declared, tried and read back. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const names = [
    "project",
    "updateProject",
    "connectors",
    "noticeOptions",
    "projectNotices",
    "testNoticeDestination",
    "mintNoticeSigningKey",
    "orgNoticeRules",
    "putOrgNoticeRules",
    "orgNotices",
    "testOrgNoticeDestination",
  ];
  return { ...real, api: { ...real.api, ...Object.fromEntries(names.map((name) => [name, vi.fn()])) } };
});

const CONNECTORS: NoticeOptions["connectors"] = [
  {
    connector: "slack-acme",
    connector_type: "chat/slack",
    label: "Slack",
    target_schema: { type: "object", properties: { channel: { type: "string", title: "Channel" } }, required: ["channel"] },
    ready: true,
  },
  { connector: "pager", connector_type: "notify/acme-pager", label: "Acme pager", target_schema: { type: "object", properties: {} }, ready: true },
  { connector: "half", connector_type: "notify/teams", label: "Microsoft Teams", target_schema: {}, ready: false },
];
const EVENTS: NoticeOptions["events"] = [
  { name: "work_item.decision_needed", label: "A decision or a task is waiting for someone" },
  { name: "finding.recorded", label: "An agent recorded a finding" },
  { name: "acme.shipped", label: "Acme shipped a crate" },
];
type Notify = NonNullable<ProjectDto["config"]["notify"]>;
const TEAM = { name: "team", connector: "slack-acme", target: { channel: "#billing" } };

function project(notify: Notify) {
  const dto = { id: "p1", slug: "dev", config: { slug: "dev", org: "acme", envs: ["dev"], notify }, config_revision: "r1" };
  vi.mocked(api.project).mockResolvedValue(dto as unknown as ProjectDto);
}
const notices = (...items: Partial<NoticeRecordList["items"][number]>[]) =>
  vi.mocked(api.projectNotices).mockResolvedValue({
    items: items.map((item, at) => ({
      id: `n${at}`,
      event: "finding.recorded",
      destination: "team",
      title: "A title",
      line: "",
      url: "/p/dev/board",
      status: "sent",
      attempts: 1,
      outcome: "sent",
      error: null,
      created_at: "2026-12-12T09:00:00Z",
      closed_at: null,
      ...item,
    })),
  });

const show = (node: React.ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
const savedNotify = () => vi.mocked(api.updateProject).mock.calls.at(-1)?.[1].config?.notify;
const save = () => screen.getByRole("button", { name: "Save destinations and rules" });

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.noticeOptions).mockResolvedValue({ events: EVENTS, connectors: CONNECTORS, own_connector: false });
  vi.mocked(api.connectors).mockResolvedValue([]);
  vi.mocked(api.updateProject).mockResolvedValue({} as ProjectDto);
  notices();
});

describe("a project's notices", () => {
  it("declares a first destination that takes everything, and saves it whole", async () => {
    project({});
    show(<NotificationsSection slug="dev" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add a destination" }));
    const row = screen.getByTestId("notice-destination-team");
    expect(within(row).getByRole("option", { name: /Microsoft Teams/ })).toBeDisabled();
    fireEvent.change(within(row).getByLabelText("Connector"), { target: { value: "slack-acme" } });
    expect(save()).toBeDisabled();
    fireEvent.change(within(row).getByLabelText(/Channel/), { target: { value: "#billing" } });
    fireEvent.click(save());
    expect(await screen.findByText("Destinations and rules saved")).toBeInTheDocument();
    expect(savedNotify()).toEqual({ destinations: [TEAM], rules: [{ events: ["*"], to: ["team"] }] });
  });

  it("renames a destination without losing the rules that name it, and narrows findings by severity", async () => {
    project({ destinations: [TEAM], rules: [{ events: ["finding.*"], to: ["team"] }] });
    show(<NotificationsSection slug="dev" />);
    const row = await screen.findByTestId("notice-destination-team");
    fireEvent.change(within(row).getByLabelText("Name"), { target: { value: "billing" } });
    const rule = screen.getByTestId("notice-rule-1");
    expect(within(rule).getByLabelText("finding.*")).toBeChecked();
    fireEvent.click(within(rule).getByLabelText("Acme shipped a crate"));
    fireEvent.change(within(rule).getByLabelText("Findings, from this severity"), { target: { value: "critical" } });
    fireEvent.click(save());
    await waitFor(() =>
      expect(savedNotify()).toEqual({
        destinations: [{ ...TEAM, name: "billing" }],
        rules: [{ events: ["finding.*", "acme.shipped"], min_severity: "critical", to: ["billing"] }],
      }),
    );
  });

  it("removes a destination with the rule that told it alone", async () => {
    const pager = { name: "on-call", connector: "pager", target: {} };
    project({
      destinations: [TEAM, pager],
      rules: [
        { events: ["*"], to: ["team"] },
        { events: ["acme.shipped"], to: ["team", "on-call"] },
      ],
    });
    show(<NotificationsSection slug="dev" />);
    fireEvent.click(within(await screen.findByTestId("notice-destination-team")).getByRole("button", { name: "Remove" }));
    fireEvent.click(save());
    await waitFor(() =>
      expect(savedNotify()).toEqual({ destinations: [pager], rules: [{ events: ["acme.shipped"], to: ["on-call"] }] }),
    );
  });

  it("tries a saved destination, and only a saved one", async () => {
    project({ destinations: [TEAM], rules: [] });
    vi.mocked(api.testNoticeDestination).mockResolvedValue({ outcome: "failed", detail: "channel_not_found" });
    show(<NotificationsSection slug="dev" />);
    const row = await screen.findByTestId("notice-destination-team");
    fireEvent.click(within(row).getByRole("button", { name: "Send a test" }));
    expect(await within(row).findByText("Not sent: channel_not_found")).toBeInTheDocument();
    expect(api.testNoticeDestination).toHaveBeenCalledWith("dev", "team");
    fireEvent.change(within(row).getByLabelText(/Channel/), { target: { value: "#other" } });
    expect(within(row).getByRole("button", { name: "Send a test" })).toBeDisabled();
  });

  it("says that a connector was withdrawn, and shows the API's refusal", async () => {
    project({ destinations: [{ name: "old", connector: "gone", target: {} }], rules: [] });
    vi.mocked(api.updateProject).mockRejectedValue(new Error("`gone` is not available to this project"));
    show(<NotificationsSection slug="dev" />);
    const row = await screen.findByTestId("notice-destination-old");
    expect(within(row).getByText(/This connector was deleted/)).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Send a test" })).toBeDisabled();
    fireEvent.change(within(row).getByLabelText("Name"), { target: { value: "older" } });
    fireEvent.click(save());
    expect(await screen.findByText("`gone` is not available to this project")).toBeInTheDocument();
    expect(screen.queryByText("Destinations and rules saved")).not.toBeInTheDocument();
  });

  it("declares a webhook of its own, whose key is created once it is saved and shown once", async () => {
    vi.mocked(api.noticeOptions).mockResolvedValue({ events: EVENTS, connectors: [], own_connector: false });
    vi.mocked(api.mintNoticeSigningKey).mockResolvedValue({ key: "trnotice_abc", version: 1 });
    project({});
    show(<NotificationsSection slug="dev" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add a destination" }));
    const row = screen.getByTestId("notice-destination-team");
    fireEvent.change(within(row).getByLabelText("Connector"), { target: { value: "@webhook" } });
    const url = within(row).getByLabelText(/Webhook URL/);
    fireEvent.change(url, { target: { value: "http://hooks.x.dev/in" } });
    expect(save()).toBeDisabled();
    fireEvent.change(url, { target: { value: "https://hooks.x.dev/in" } });
    expect(within(row).queryByRole("button", { name: "Create the signing key" })).not.toBeInTheDocument();
    fireEvent.click(save());
    fireEvent.click(await within(row).findByRole("button", { name: "Create the signing key" }));
    expect(savedNotify()?.destinations).toEqual([{ name: "team", webhook: "https://hooks.x.dev/in" }]);
    expect(await within(row).findByText("trnotice_abc")).toBeInTheDocument();
    expect(api.mintNoticeSigningKey).toHaveBeenCalledWith("dev", "team");
    expect(within(row).getByRole("button", { name: "Replace the signing key" })).toBeEnabled();
  });

  it("keeps the form of the project's own connector until a destination is declared", async () => {
    vi.mocked(api.connectors).mockResolvedValue([{ id: "c", kind: "notify", type: "slack", status: "ok" } as ConnectorDto]);
    project({ slack_channel: "#old" });
    const { unmount } = show(<NotificationsSection slug="dev" />);
    expect(await screen.findByLabelText("Slack channel")).toHaveValue("#old");
    unmount();
    project({ slack_channel: "#old", destinations: [TEAM], rules: [] });
    show(<NotificationsSection slug="dev" />);
    await screen.findByTestId("notice-destination-team");
    expect(screen.queryByLabelText("Slack channel")).not.toBeInTheDocument();
  });

  it("shows the notices that told nobody, with why", async () => {
    project({});
    notices(
      {},
      { status: "undelivered", attempts: 5, error: "ConnectTimeout" },
      { status: "unrouted", event: "acme.shipped", destination: "", outcome: null },
    );
    show(<NotificationsSection slug="dev" />);
    const failed = await screen.findByTestId("notice-n1");
    expect(within(failed).getByText("Not delivered")).toBeInTheDocument();
    expect(within(failed).getByText("Attempt 5: ConnectTimeout")).toBeInTheDocument();
    expect(await within(screen.getByTestId("notice-n2")).findByText("Acme shipped a crate")).toBeInTheDocument();
    expect(within(screen.getByTestId("notice-n2")).getByText("No destination")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Only those that told nobody (2)"));
    expect(screen.queryByTestId("notice-n0")).not.toBeInTheDocument();
  });
});

describe("the organisation's own notices", () => {
  it("routes its own events through its own rules", async () => {
    const view: OrgNoticeRules = {
      destinations: [],
      rules: [],
      events: [{ name: "agent.budget", label: "An agent nears or reaches its monthly budget" }],
      connectors: [CONNECTORS[1]!],
    };
    vi.mocked(api.orgNoticeRules).mockResolvedValue(view);
    vi.mocked(api.orgNotices).mockResolvedValue({ items: [] });
    vi.mocked(api.putOrgNoticeRules).mockImplementation(async (_, body) => ({ ...view, ...body }) as OrgNoticeRules);
    show(<OrgNoticeRulesAdmin org="acme" />);
    fireEvent.click(await screen.findByRole("button", { name: "Add a destination" }));
    const rule = screen.getByTestId("notice-rule-1");
    fireEvent.click(within(rule).getByLabelText("Anything happens"));
    expect(save()).toBeDisabled();
    fireEvent.click(within(rule).getByLabelText("An agent nears or reaches its monthly budget"));
    expect(within(rule).queryByLabelText("Findings, from this severity")).not.toBeInTheDocument();
    fireEvent.click(save());
    await screen.findByText("Destinations and rules saved");
    expect(api.putOrgNoticeRules).toHaveBeenCalledWith("acme", {
      destinations: [{ name: "team", connector: "pager", target: {} }],
      rules: [{ events: ["agent.budget"], to: ["team"] }],
    });
  });
});
