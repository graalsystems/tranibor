import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Triggers } from "@/components/project-settings/triggers";
import { api } from "@/lib/api";
import type { Trigger } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      triggersPage: vi.fn(),
      rotateTriggerToken: vi.fn(),
      fireTrigger: vi.fn(),
      project: vi.fn(),
      updateProject: vi.fn(),
      workflows: vi.fn(),
      workflowNamed: vi.fn(),
      projectOrgConnectors: vi.fn(),
    },
  };
});

const trigger = (name: string, extra: Partial<Trigger> = {}): Trigger => ({
  name,
  url: `https://tranibor.example/api/v1/webhooks/triggers/acme/desk/${name}`,
  title: "{/summary}",
  workflow: null,
  key: null,
  labels: [],
  fields: {},
  when: {},
  auth: "token",
  has_token: false,
  token_created_at: null,
  ...extra,
});

const project = {
  id: "p-1",
  slug: "desk",
  name: "Desk",
  config_revision: "r-1",
  org: "acme",
  config: {
    slug: "desk",
    org: "acme",
    notify: { emails: ["ops@acme.test"] },
    triggers: [{ name: "incident", title: "{/number}", body: "From {/caller}", key: "/sys_id" }],
  },
};

const onePage = (items: ReturnType<typeof trigger>[]) => ({ items, meta: { has_more: false, next_cursor: null } });

const view = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Triggers slug="desk" />
    </QueryClientProvider>,
  );

describe("a project's HTTP triggers (S56-02)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.project).mockResolvedValue(project as never);
  });

  it("lists each trigger with its URL, its workflow or the routing, and whether it has a token", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(onePage([
      trigger("incident", { workflow: "incident", has_token: true }),
      trigger("signed", { auth: "signature" }),
    ]));
    view();

    const incident = await screen.findByTestId("trigger-incident");
    expect(incident).toHaveTextContent("workflow incident");
    expect(incident).toHaveTextContent("token set");
    expect(within(incident).getByTestId("trigger-url-incident")).toHaveTextContent(
      "POST https://tranibor.example/api/v1/webhooks/triggers/acme/desk/incident",
    );
    const signed = screen.getByTestId("trigger-signed");
    expect(signed).toHaveTextContent("the project's routing");
    expect(signed).toHaveTextContent("token to create");
    expect(signed).toHaveTextContent("signed");
  });

  it("shows no trigger when the page is empty", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(onePage([]));
    view();

    expect(await screen.findByTestId("triggers-none")).toHaveTextContent("No trigger");
  });

  it("pages the list: More asks the next page by its cursor (ADR 0206)", async () => {
    vi.mocked(api.triggersPage)
      .mockResolvedValueOnce({ items: [trigger("first")], meta: { has_more: true, next_cursor: "c1" } } as never)
      .mockResolvedValueOnce(onePage([trigger("second")]) as never);
    view();

    await screen.findByTestId("trigger-first");
    expect(screen.queryByTestId("trigger-second")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    await screen.findByTestId("trigger-second");
    expect(api.triggersPage).toHaveBeenLastCalledWith("desk", { cursor: "c1", limit: 50 });
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  });

  it("shows a chat-bound trigger with its connector, no URL, no token and nothing to fire", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(
      onePage([trigger("chat-review", { url: null, connector: "slack-main" })]),
    );
    view();

    expect(await screen.findByTestId("trigger-connector-chat-review")).toHaveTextContent("slack-main");
    expect(screen.queryByTestId("trigger-url-chat-review")).toBeNull();
    expect(screen.queryByRole("button", { name: "Create the token" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Fire" })).toBeNull();
  });

  it("shows a minted token once, with the signing secret of a signed trigger", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(onePage([trigger("signed", { auth: "signature" })]));
    vi.mocked(api.rotateTriggerToken).mockResolvedValue({
      name: "signed",
      url: "u",
      token: "chtrg_abc",
      signing_secret: "chsig_def",
    });
    view();

    fireEvent.click(await screen.findByRole("button", { name: "Create the token" }));

    const shown = await screen.findByTestId("trigger-token-signed");
    expect(shown).toHaveTextContent("chtrg_abc");
    expect(shown).toHaveTextContent("chsig_def");
    expect(api.rotateTriggerToken).toHaveBeenCalledWith("desk", "signed");
  });

  it("says in words what a trigger opens, for what, and how many per number", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(
      onePage([trigger("alert", { title: "Fix {/title}", key: "/id", when: { "/level": ["error", "fatal"] } })]),
    );
    view();

    expect(await screen.findByTestId("trigger-alert")).toHaveTextContent(
      "Opens “Fix {/title}” · One work item per /id · Only if /level is error or fatal",
    );
  });

  it("tries a trigger with one field per value it reads, typed as its workflow declares them", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(
      onePage([
        trigger("incident", {
          workflow: "incident",
          title: "{/number} {/where/site}",
          key: "/sys_id",
          fields: { urgency: "/urgency" },
        }),
      ]),
    );
    vi.mocked(api.workflowNamed).mockResolvedValue({
      json: { metadata: { inputs: { properties: { urgency: { type: "integer" } } } } },
    } as never);
    vi.mocked(api.fireTrigger).mockResolvedValue({
      accepted: true,
      duplicate: false,
      outcome: "created_work_item",
      work_item_id: "wi-1",
      work_item_key: "DESK-incident.42",
      workflow: "incident",
    });
    view();

    const line = within(await screen.findByTestId("trigger-incident"));
    const tryIt = line.getByText("Try it").closest("details")!;
    tryIt.open = true;
    fireEvent(tryIt, new Event("toggle"));
    await waitFor(() => expect(api.workflowNamed).toHaveBeenCalledWith("desk", "incident"));
    for (const [place, value] of [["/sys_id", "42"], ["/number", "INC1"], ["/where/site", "Lyon"], ["/urgency", "2"]])
      fireEvent.change(line.getByLabelText(place!), { target: { value } });
    // The body's place comes from the configuration: the list of triggers does not carry it.
    expect(line.getByLabelText("/caller")).toBeInTheDocument();
    await act(async () => {});
    fireEvent.click(line.getByRole("button", { name: "Fire" }));

    expect(await line.findByTestId("trigger-fired-incident")).toHaveTextContent(
      "started a new work item — DESK-incident.42 in incident",
    );
    expect(api.fireTrigger).toHaveBeenCalledWith("desk", "incident", {
      sys_id: "42",
      number: "INC1",
      where: { site: "Lyon" },
      urgency: 2,
    });
  });

  it("takes a whole message pasted, and refuses what is not a JSON object before calling", async () => {
    vi.mocked(api.triggersPage).mockResolvedValue(onePage([trigger("incident")]));
    vi.mocked(api.fireTrigger).mockResolvedValue({ accepted: true, duplicate: true });
    view();

    fireEvent.click(await screen.findByText("Paste a whole message instead"));
    const box = screen.getByLabelText("Example message");
    fireEvent.change(box, { target: { value: "[1, 2]" } });
    fireEvent.click(screen.getByText("Fire"));
    expect(await screen.findByText("This is not a JSON object: { … }")).toBeInTheDocument();
    expect(api.fireTrigger).not.toHaveBeenCalled();

    fireEvent.change(box, { target: { value: '{"sys_id": "42"}' } });
    fireEvent.click(screen.getByText("Fire"));
    expect(await screen.findByTestId("trigger-fired-incident")).toHaveTextContent("already received");
    expect(api.fireTrigger).toHaveBeenCalledWith("desk", "incident", { sys_id: "42" });
  });
});

describe("editing the triggers and the start rules in forms (S56-06)", () => {
  const written = () => vi.mocked(api.updateProject).mock.calls.at(-1)![1] as { config: Record<string, unknown> };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.triggersPage).mockResolvedValue(onePage([trigger("incident")]));
    vi.mocked(api.project).mockResolvedValue(project as never);
    vi.mocked(api.updateProject).mockResolvedValue(project as never);
    vi.mocked(api.workflows).mockResolvedValue([{ name: "ship" }] as never);
    vi.mocked(api.projectOrgConnectors).mockResolvedValue({ items: [], meta: { has_more: false } } as never);
    vi.mocked(api.workflowNamed).mockResolvedValue({
      json: { metadata: { inputs: { required: ["ticket"], properties: { ticket: { type: "string" } } } } },
    } as never);
  });

  it("shows no raw configuration", async () => {
    view();
    await screen.findByTestId("start-rules");
    expect(document.querySelectorAll("textarea")).toHaveLength(0);
    expect(document.body.textContent).not.toMatch(/labels_any|item_type|\(JSON\)/);
  });

  it("adds a trigger from its fields, beside the one already there and the rest of the configuration", async () => {
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Add a trigger" }));
    const form = within(await screen.findByTestId("trigger-form"));

    fireEvent.click(form.getByRole("button", { name: "Save the trigger" }));
    expect(form.getByText("A work item needs a title.")).toBeInTheDocument();
    expect(api.updateProject).not.toHaveBeenCalled();

    fireEvent.change(form.getByLabelText("Name"), { target: { value: "incident" } });
    expect(form.getByText("Another trigger has this name.")).toBeInTheDocument();
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "Error Alert" } });

    fireEvent.change(form.getByLabelText("A message of the other tool"), {
      target: { value: '{"issue": {"id": 7, "title": "Division by zero"}, "level": "error"}' },
    });
    fireEvent.change(form.getByLabelText("Work item title"), { target: { value: "Fix:" } });
    fireEvent.change(form.getByLabelText("Insert a value in: Work item title"), { target: { value: "/issue/title" } });
    expect(form.getByText("With the example: Fix: Division by zero")).toBeInTheDocument();

    // The workflow's required field is asked for, and prefilled on the line added.
    await form.findByRole("option", { name: "ship" });
    fireEvent.change(form.getByLabelText("Workflow to start"), { target: { value: "ship" } });
    expect(await form.findByText(/The workflow requires ticket/)).toBeInTheDocument();
    fireEvent.click(form.getByText("Add a field"));
    expect(form.getByLabelText("Field")).toHaveValue("ticket");
    fireEvent.change(form.getByLabelText("Found at"), { target: { value: "issue/id" } });
    expect(form.queryByText(/The workflow requires/)).toBeNull();

    fireEvent.click(form.getByText("Add a condition"));
    fireEvent.change(form.getByLabelText("The value at"), { target: { value: "/level" } });
    fireEvent.change(form.getByLabelText("is one of"), { target: { value: "error,fatal," } });

    fireEvent.click(form.getByRole("button", { name: "Save the trigger" }));
    expect(await screen.findByText("Trigger saved")).toBeInTheDocument();
    expect(api.updateProject).toHaveBeenCalledWith("desk", {
      config: {
        ...project.config,
        triggers: [
          ...project.config.triggers,
          {
            name: "error-alert",
            title: "Fix: {/issue/title}",
            workflow: "ship",
            fields: { ticket: "/issue/id" },
            when: { "/level": ["error", "fatal"] },
          },
        ],
      },
      base_revision: "r-1",
    });
  });

  it("edits a trigger in the latest configuration, and keeps what the form does not show", async () => {
    const own = { ...project.config.triggers[0], added_later: 1 };
    vi.mocked(api.project).mockResolvedValue({ ...project, config: { ...project.config, triggers: [own] } } as never);
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Edit incident" }));
    const form = within(await screen.findByTestId("trigger-form"));
    expect(form.getByLabelText("Name")).toBeDisabled();
    expect(form.getByLabelText("Description")).toHaveValue("From {/caller}");
    fireEvent.change(form.getByLabelText("Work item title"), { target: { value: "Incident {/number}" } });
    // Someone else added a trigger since the page was read.
    const other = { name: "other", title: "x" };
    vi.mocked(api.project).mockResolvedValue({
      ...project,
      config: { ...project.config, triggers: [other, own] },
    } as never);
    fireEvent.click(form.getByRole("button", { name: "Save the trigger" }));
    await screen.findByText("Trigger saved");
    expect(written().config.triggers).toEqual([other, { ...own, title: "Incident {/number}" }]);
  });

  it("deletes a trigger once confirmed", async () => {
    view();
    fireEvent.click(await screen.findByRole("button", { name: "Delete incident" }));
    const question = within(screen.getAllByTestId("confirmation").find((d) => d.hasAttribute("open"))!);
    expect(question.getByText("Delete the trigger incident?")).toBeInTheDocument();
    fireEvent.click(question.getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Trigger deleted")).toBeInTheDocument();
    expect(written().config.triggers).toEqual([]);
  });

  it("reads a start rule as a sentence, refuses one without a condition, and writes the conditions given", async () => {
    const rule = { item_type: "Incident", states: ["New", "1"], labels_all: [], labels_any: [] };
    vi.mocked(api.project).mockResolvedValue({ ...project, config: { ...project.config, start_rules: [rule] } } as never);
    view();
    const card = within(await screen.findByTestId("start-rules"));
    expect(card.getByText("Starts a ticket: type Incident and state New or 1")).toBeInTheDocument();

    fireEvent.click(card.getByRole("button", { name: "Add a rule" }));
    let form = within(await screen.findByTestId("start-rule-form"));
    fireEvent.click(form.getByRole("button", { name: "Save the rule" }));
    expect(form.getByText(/without any, every ticket would start/)).toBeInTheDocument();
    expect(api.updateProject).not.toHaveBeenCalled();
    fireEvent.change(form.getByLabelText("Carries all these labels"), { target: { value: "payroll,urgent," } });
    fireEvent.click(form.getByRole("button", { name: "Save the rule" }));
    expect(await card.findByText("Start rule saved")).toBeInTheDocument();
    expect(written().config.start_rules).toEqual([rule, { labels_all: ["payroll", "urgent"] }]);

    fireEvent.click(card.getByRole("button", { name: "Edit rule 1" }));
    form = within(await screen.findByTestId("start-rule-form"));
    fireEvent.change(form.getByLabelText("Ticket type"), { target: { value: "Bug" } });
    fireEvent.click(form.getByRole("button", { name: "Save the rule" }));
    await waitFor(() => expect(written().config.start_rules).toEqual([{ item_type: "Bug", states: ["New", "1"] }]));
  });
});
