// SPDX-License-Identifier: Apache-2.0
// The French rendering of the administration (ADR 0241). The expected texts are read from the French
// catalogue, so that no French is written here (ADR 0098), and each is checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import GroupsPage from "@/app/admin/groups/page";
import OutpostsPage from "@/app/admin/outposts/page";
import { EgressModal, HONEST_SENTENCE } from "@/components/egress/egress-modal";
import { api } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import type { EgressVerdict, Membership, OrgGroup, Outpost } from "@/lib/types";

const ADMIN = [
  {
    org: "acme",
    project_slug: null,
    role: "org_admin",
    user_id: "u-admin",
    email: "ada@acme.dev",
  },
] as Membership[];

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { memberships: ADMIN } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, orgGroups: vi.fn(), outposts: vi.fn() },
  };
});

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
/** The French text of a key, checked first to be a translation and not the English repeated. */
function translated(
  key: Key,
  values?: Record<string, string | number>,
): string {
  expect([key, fr[key]]).not.toEqual([key, en[key]]);
  return french(key, values);
}

const group = (changes: Partial<OrgGroup> = {}): OrgGroup => ({
  slug: "release-captains",
  name: "Release captains",
  description: "Who ships",
  source: "internal",
  member_count: 1,
  created_by: "ada@acme.dev",
  created_at: "2026-11-12T09:00:00Z",
  ...changes,
});

const outpost = (changes: Partial<Outpost> = {}): Outpost => ({
  slug: "factory-floor",
  display_name: "Factory floor",
  status: "active",
  capabilities: ["tools"],
  epoch: 0,
  online: true,
  last_seen_at: "2026-11-12T09:59:55Z",
  instances: { pending: 1, active: 2, revoked: 1 },
  endpoints: ["tracker"],
  connectors: [],
  control_plane: null,
  door_keys: [],
  created_by: "ada@example.com",
  created_at: "2026-11-01T09:00:00Z",
  personal: false,
  ...changes,
});

function wrap(children: ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {children}
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.setItem(LOCALE_KEY, "fr");
});
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the administration's catalogue (ADR 0241)", () => {
  it("translates most of its keys, and keeps every placeholder", () => {
    const keys = (Object.keys(en) as Key[]).filter((key) =>
      key.startsWith("admin."),
    );
    expect(keys.length).toBeGreaterThan(500);
    const same = keys.filter((key) => fr[key] === en[key]);
    expect(same.length).toBeLessThan(keys.length / 20);
    const names = (message: string) =>
      [...message.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
    for (const key of keys)
      expect([key, names(fr[key])]).toEqual([key, names(en[key])]);
  });
});

describe("the Groups page, in French", () => {
  it("says what a group is for, heads its table and offers to create one", async () => {
    vi.mocked(api.orgGroups).mockResolvedValue({
      items: [
        group(),
        group({
          slug: "scim-team",
          name: "SCIM team",
          source: "scim",
          description: null,
        }),
      ],
    });
    wrap(<GroupsPage />);
    const table = await screen.findByTestId("org-groups");
    expect(
      screen.getByText(translated("admin.groups.title")),
    ).toBeInTheDocument();
    for (const key of [
      "admin.groups.group",
      "admin.groups.source",
      "admin.groups.members",
    ] as const)
      expect(
        within(table).getByRole("columnheader", { name: translated(key) }),
      ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("group-release-captains")).getByTestId(
        "group-source",
      ),
    ).toHaveTextContent(translated("admin.groupSource.internal"));
    expect(
      within(screen.getByTestId("group-scim-team")).getByTestId("group-source"),
    ).toHaveTextContent(translated("admin.groupSource.scim"));
    // Creating a group opens its own page (ADR 0265 §4), named in French.
    expect(
      screen.getByRole("link", { name: translated("admin.groups.newTitle") }),
    ).toHaveAttribute("href", "/admin/groups/new");
    expect(screen.queryByText("New group")).toBeNull();
  });

  it("says there is no group yet, and who creates them", async () => {
    vi.mocked(api.orgGroups).mockResolvedValue({ items: [] });
    wrap(<GroupsPage />);
    expect(
      await screen.findByText(translated("admin.groups.emptyTitle")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("admin.groups.emptyManage")),
    ).toBeInTheDocument();
  });
});

describe("the Outposts page, in French", () => {
  it("counts an outpost's instances in French and names its columns", async () => {
    vi.mocked(api.outposts).mockResolvedValue({
      items: [outpost()],
      enabled: true,
      door_signing_key: true,
    });
    wrap(<OutpostsPage />);
    const row = within(await screen.findByTestId("outpost-factory-floor"));
    expect(
      row.getByText(translated("admin.outposts.approvedMany", { count: 2 })),
    ).toBeInTheDocument();
    expect(
      row.getByText(translated("admin.outposts.pending", { count: 1 })),
    ).toBeInTheDocument();
    expect(
      row.getByText(translated("admin.outposts.revokedOne", { count: 1 })),
    ).toBeInTheDocument();
    const table = screen.getByTestId("outposts");
    for (const key of [
      "admin.outposts.status",
      "admin.outposts.presence",
      "admin.outposts.endpoints",
    ] as const)
      expect(
        within(table).getByRole("columnheader", { name: translated(key) }),
      ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: translated("admin.outposts.newTitle") }),
    ).toHaveAttribute("href", "/admin/outposts/new");
  });

  it("says when outposts are switched off by the deployment", async () => {
    vi.mocked(api.outposts).mockResolvedValue({
      items: [],
      enabled: false,
      door_signing_key: true,
    });
    wrap(<OutpostsPage />);
    expect(
      await screen.findByText(translated("admin.outposts.switchedOff")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("admin.outposts.emptyTitle")),
    ).toBeInTheDocument();
  });
});

describe("the network access modal, in French", () => {
  const verdict = {
    host: "mcp.example.test",
    port: 443,
    used_by: "api",
    org: "absent",
    ceiling: "inside",
    can_allow: true,
    approvers: [],
    platform_change: {
      needed: false,
      snippet: null,
      owner: null,
      issue_url: null,
    },
  } as unknown as EgressVerdict;

  it("titles itself, says why and offers the gestures in French", () => {
    render(
      <EgressModal
        open
        verdicts={[verdict]}
        gesture="Install the server"
        onAllow={vi.fn()}
        onRequest={vi.fn()}
        onClose={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("dialog", {
        name: translated("admin.egressModal.title"),
      }),
    ).toBeInTheDocument();
    const modal = screen.getByTestId("egress-modal");
    expect(modal).toHaveTextContent(
      translated("admin.egressModal.introGestureOne", {
        gesture: "install the server",
      }),
    );
    expect(modal).toHaveTextContent(translated("admin.egressModal.honest"));
    expect(modal).not.toHaveTextContent(HONEST_SENTENCE);
    expect(
      screen.getByRole("button", {
        name: translated("admin.egressModal.allow"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: translated("admin.openTokens.cancel"),
      }),
    ).toBeInTheDocument();
  });
});

describe("the form facts and exclusions in French (#2955, #2956)", () => {
  it("translates the three keys, the placeholders kept", () => {
    expect(translated("admin.sectionBlocks.facts")).toBeTruthy();
    expect(translated("admin.identity.status.excluded")).toBeTruthy();
    const warning = translated("admin.identity.excludedBy", { others: "SAML", title: "OIDC" });
    expect(warning).toContain("SAML");
    expect(warning).toContain("OIDC");
  });
});
