// SPDX-License-Identifier: Apache-2.0
// The French rendering of the shared components m to z (ADR 0241). The expected texts are read from the
// French catalogue, so that no French is written here (ADR 0098), and each is checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MembersTable } from "@/components/members-table";
import { Passages } from "@/components/passages";
import { PodLogs } from "@/components/pod-logs";
import { ActorIcon, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import type { HandOffEvent, Membership, RunLogs } from "@/lib/types";

vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    me: {
      email: "augustin@acme.dev",
      memberships: [{ org: "acme", role: "org_admin", project_slug: null }],
    },
  }),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/p/billing-api/members",
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      members: vi.fn(),
      addMember: vi.fn().mockResolvedValue({}),
      projects: vi.fn().mockResolvedValue({
        items: [{ slug: "billing-api", name: "Billing API" }],
        meta: { has_more: false },
      }),
    },
  };
});

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
const english = (key: Key, values?: Record<string, string | number>) =>
  translate("en", key, values);

/** The French text of a key, checked first to differ from its English. */
function frenchOnly(key: Key, values?: Record<string, string | number>) {
  expect(french(key, values)).not.toBe(english(key, values));
  return french(key, values);
}

const M = (email: string, role: string, project_slug?: string): Membership =>
  ({
    org: "acme",
    user_id: email,
    email,
    role,
    project_slug: project_slug ?? null,
  }) as Membership;

beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the shared components m to z, in French", () => {
  it("has a French message for every key of the area", () => {
    const keys = (Object.keys(en) as Key[]).filter((key) =>
      key.startsWith("partsB."),
    );
    expect(keys.length).toBeGreaterThan(400);
    for (const key of keys) expect(fr[key].trim()).not.toBe("");
  });

  it("speaks French on the members of a project: headings, roles and gestures", async () => {
    vi.mocked(api.members).mockResolvedValue({
      items: [
        M("augustin@acme.dev", "org_admin"),
        M("lea@acme.dev", "project_owner", "billing-api"),
      ],
      meta: { has_more: false, next_cursor: null },
    });
    render(
      <QueryClientProvider
        client={
          new QueryClient({ defaultOptions: { queries: { retry: false } } })
        }
      >
        <MembersTable project="billing-api" />
      </QueryClientProvider>,
    );
    const table = await screen.findByTestId("members");
    expect(
      screen.getByRole("heading", {
        name: frenchOnly("partsB.membersTable.titleProject"),
      }),
    ).toBeInTheDocument();
    expect(
      within(table).getByText(frenchOnly("partsB.membersTable.col.projectRole")),
    ).toBeInTheDocument();
    expect(
      within(table).getByText("lea@acme.dev").closest("tr"),
    ).toHaveTextContent(frenchOnly("partsB.members.role.projectOwner"));
    expect(
      screen.getByRole("link", {
        name: frenchOnly("partsB.membersList.invite"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: frenchOnly("partsB.membersTable.removeFromProject"),
      }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("additive-roles")).toHaveTextContent(
      frenchOnly("partsB.members.additiveRoles"),
    );
  });

  it("speaks French on a ticket's hand-off receipts", () => {
    const event = (kind: "produced" | "read"): HandOffEvent => ({
      kind,
      digest: `sha256:${"a".repeat(64)}`,
      run_id: kind === "produced" ? "r1" : "r2",
      stage: kind === "produced" ? "refine" : "implement",
      attempt: 1,
      at: "2026-10-10T14:00:00Z",
    });
    render(
      <Passages
        passages={[
          {
            output: "spec_markdown",
            current_digest: `sha256:${"c".repeat(64)}`,
            events: [event("produced"), event("read")],
          },
        ]}
      />,
    );
    const list = screen.getByRole("list", {
      name: frenchOnly("partsB.passages.label"),
    });
    expect(list).toHaveTextContent(frenchOnly("partsB.passages.name.spec"));
    expect(screen.getByTestId("modified-afterwards")).toHaveTextContent(
      frenchOnly("partsB.passages.modified"),
    );
    expect(
      screen.getByText(frenchOnly("partsB.passages.reading.same")),
    ).toBeInTheDocument();
    expect(list).toHaveTextContent(
      `${frenchOnly("partsB.passages.producedBy")} refine · ${frenchOnly("partsB.passages.attempt", { n: 1 })}`,
    );
  });

  it("speaks French on a pod's log tail", () => {
    const logs = {
      source: "archive",
      state: "failed",
      exit_code: 137,
      lines: ["one", "two"],
      truncated: false,
    } as RunLogs;
    render(<PodLogs logs={logs} />);
    expect(screen.getByTestId("pod-logs-source")).toHaveTextContent(
      frenchOnly("partsB.podLogs.archived"),
    );
    expect(screen.getByTestId("pod-exit-code")).toHaveTextContent(
      frenchOnly("partsB.podLogs.exit", { code: 137 }),
    );
    expect(screen.getByTestId("pod-logs")).toHaveTextContent(
      frenchOnly("partsB.podLogs.lines", { n: 2 }),
    );
  });

  it("speaks French in the console's primitives: a read that fails, an actor", () => {
    const refetch = vi.fn();
    render(
      <>
        <ReadState
          lecture={{
            data: undefined,
            error: new Error("boom"),
            fetchStatus: "idle",
            refetch,
          }}
          quoi={french("partsB.membersTable.readWhat")}
        />
        <ActorIcon kind="human" />
      </>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      frenchOnly("partsB.ui.couldNotRead", {
        what: french("partsB.membersTable.readWhat"),
        message: "boom",
      }),
    );
    expect(
      screen.getByRole("button", { name: frenchOnly("partsB.ui.retry") }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(frenchOnly("partsB.ui.actor.human")),
    ).toBeInTheDocument();
  });
});
