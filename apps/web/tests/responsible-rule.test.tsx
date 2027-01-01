import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  ResponsibleRuleCard,
  ruleToStore,
  techLeadChoices,
} from "@/components/project-settings/responsible-rule-card";
import { api } from "@/lib/api";
import type { Membership } from "@/lib/types";

const member = (email: string, role: string, project_slug: string | null = null) =>
  ({ email, role, project_slug }) as unknown as Membership;
const members = [
  member("boss@acme.dev", "org_admin"),
  member("ada@acme.dev", "project_owner", "dev"),
  member("grace@acme.dev", "approver", "dev"),
  member("lea@acme.dev", "project_owner", "other"),
];
const project = (responsibility?: unknown) => ({
  id: "p",
  slug: "dev",
  org: "acme",
  config_revision: "r1",
  config: { slug: "dev", org: "acme", tools: ["*"], ...(responsibility ? { responsibility } : {}) },
});

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      project: vi.fn(),
      updateProject: vi.fn(async () => ({})),
      projectReadiness: vi.fn(async () => ({
        items: [{ id: "people-tech-lead", section: "people", state: "done", detail: "ada@acme.dev, the oldest owner." }],
      })),
    },
  };
});

async function show(responsibility?: unknown) {
  vi.mocked(api.project).mockResolvedValue(project(responsibility) as never);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ResponsibleRuleCard slug="dev" members={members} />
    </QueryClientProvider>,
  );
  await screen.findByTestId("responsible-rule");
}
const save = async () => act(async () => fireEvent.click(screen.getByRole("button", { name: "Save the rule" })));
const sent = () => vi.mocked(api.updateProject).mock.calls.at(-1)![1].config as Record<string, unknown>;

describe("who answers for a work item nobody is named for (ADR 0403)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("offers the project's owners and the administrators, and says who it is now", async () => {
    expect(techLeadChoices(members, "dev")).toEqual(["ada@acme.dev", "boss@acme.dev"]);
    await show();
    expect(await screen.findByText(/Now: ada@acme.dev/)).toBeTruthy();
  });

  it("writes the three choices and keeps the rest of the configuration", async () => {
    await show();
    fireEvent.change(screen.getByTestId("tech-lead"), { target: { value: "ada@acme.dev" } });
    fireEvent.change(screen.getByTestId("responsible-default"), { target: { value: "maintainers_in_turn" } });
    fireEvent.change(screen.getByTestId("accept-within-hours"), { target: { value: "48" } });
    fireEvent.change(screen.getByTestId("standing-acceptance"), { target: { value: "none" } });
    await save();
    expect(sent()).toMatchObject({
      tools: ["*"],
      responsibility: { tech_lead: "ada@acme.dev", rule: "maintainers_in_turn", accept_within_hours: 48, standing_acceptance: "none" },
    });
  });

  it("writes nothing for a project back on the defaults, and refuses a wrong delay", async () => {
    await show({ rule: "maintainers_in_turn", accept_within_hours: 24 });
    fireEvent.change(screen.getByTestId("responsible-default"), { target: { value: "tech_lead" } });
    fireEvent.change(screen.getByTestId("accept-within-hours"), { target: { value: "0" } });
    expect((screen.getByRole("button", { name: "Save the rule" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId("accept-within-hours"), { target: { value: "24" } });
    await save();
    expect(sent()).not.toHaveProperty("responsibility");
    expect(ruleToStore("", "tech_lead", 24)).toBeUndefined();
  });

  it("keeps someone the settings name who may no longer be chosen", async () => {
    await show({ tech_lead: "left@acme.dev" });
    expect((screen.getByTestId("tech-lead") as HTMLSelectElement).value).toBe("left@acme.dev");
  });
});
