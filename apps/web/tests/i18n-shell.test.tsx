// SPDX-License-Identifier: Apache-2.0
// The French rendering of the shell: the account menu and its language choice, the sidebar's navigation, the
// Activity screen and the project wizard (ADR 0241). The expected texts are read from the French catalogue, so
// that no French is written here (ADR 0098), and each is checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import NewProjectPage from "@/app/projects/new/page";
import { TopNav } from "@/app/top-nav";
import { ActivityView } from "@/components/activity/activity-view";
import { Sidebar } from "@/components/shell/sidebar";
import { LANGUAGE_NAMES, LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { ThemeProvider } from "@/lib/theme";

const route = { current: "/" };
const session = vi.hoisted(() => ({
  me: null as null | Record<string, unknown>,
}));
vi.mock("next/navigation", () => ({
  usePathname: () => route.current,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    me: session.me,
    orgs: [],
    org: "acme",
    selectOrg: vi.fn(),
    deconnecter: vi.fn(),
  }),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return {
    ...real,
    assistantsApi: {
      ...real.assistantsApi,
      installations: vi.fn().mockResolvedValue({ items: [] }),
    },
  };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const empty = { items: [], meta: { has_more: false, next_cursor: null } };
  return {
    ...real,
    api: {
      ...real.api,
      edition: vi
        .fn()
        .mockResolvedValue({ edition: "community", features: [] }),
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      workItems: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      orgActions: vi.fn().mockResolvedValue(empty),
      myPending: vi.fn().mockResolvedValue({ items: [] }),
      activity: vi.fn().mockResolvedValue({ in_flight: [], finished: [] }),
      agents: vi.fn().mockResolvedValue([]),
      templates: vi.fn().mockResolvedValue([]),
      connectorTypes: vi.fn().mockResolvedValue([]),
      workflowCatalogue: vi.fn().mockResolvedValue([]),
    },
  };
});

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
const english = (key: Key, values?: Record<string, string | number>) =>
  translate("en", key, values);
/** The French text of a key, checked first to differ from the English one. */
const fr = (key: Key, values?: Record<string, string | number>) => {
  expect(french(key, values)).not.toBe(english(key, values));
  return french(key, values);
};

function show(node: ReactNode) {
  document.body.innerHTML = "";
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ThemeProvider>{node}</ThemeProvider>
    </QueryClientProvider>,
  );
}

const ada = {
  id: "u1",
  display_name: "Ada Lovelace",
  email: "ada@globex.test",
  memberships: [],
};

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
  session.me = null;
  route.current = "/";
});

describe("the shell in French (ADR 0241)", () => {
  it("translates every key of the shell, rather than repeating the English, except the few listed", () => {
    const kept = new Set([
      "shell.nav.agents",
      "shell.nav.ask",
      "shell.nav.code",
      "shell.code.title",
      "shell.nav.plugins",
      "shell.nav.assistants",
      "shell.nav.groupOrganisation",
      "shell.nav.workflows",
      "shell.nav.usage",
      "shell.search.kindAgent",
      "shell.search.kindAssistant",
      "shell.search.kindWorkflow",
      "shell.search.pages",
      "shell.nav.actions",
      "shell.topNav.menu",
      "shell.title.action",
      "shell.activity.agent",
      "shell.activity.assistant",
      "shell.spend.doorScript",
      "shell.home.eyebrow",
      "shell.myRunners.col.machine",
      "shell.myRunners.col.org",
      "shell.myRunners.col.claude",
      "shell.device.code",
      "shell.accountPage.organisations",
      "shell.memories.descriptionLabel",
      "shell.knowledge.descIndex",
      "shell.knowledge.base",
      "shell.knowledge.documents",
      "shell.knowledge.sources",
      "shell.common.workflow",
      "shell.common.sessions",
      "shell.nav.notifications",
      "shell.notifications.title",
      "shell.common.organisation",
      "shell.eventRules.action",
      "shell.eventRules.installation",
      "shell.eventRules.workflow",
      // My space (S105-10): the same words in French.
      "shell.space.tab.discussions",
      "shell.space.statDiscussions",
      "shell.space.state.active",
      "shell.space.spendGroup.assistant",
    ]);
    const keys = (Object.keys(en) as Key[]).filter((key) =>
      key.startsWith("shell."),
    );
    expect(keys.length).toBeGreaterThan(400);
    expect(
      keys.filter((key) => !kept.has(key) && french(key) === english(key)),
    ).toEqual([]);
  });

  describe("with French chosen", () => {
    beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));

    it("names the account menu and its entries in French", () => {
      session.me = ada;
      show(<TopNav />);
      const button = screen.getByRole("button", {
        name: fr("shell.account.label", { name: "Ada Lovelace" }),
      });
      fireEvent.click(button);
      const panel = document.getElementById(
        button.getAttribute("aria-controls")!,
      )!;
      expect(
        within(panel).getByRole("link", {
          name: fr("shell.account.myAccount"),
        }),
      ).toHaveAttribute("href", "/account");
      expect(
        within(panel).getByRole("link", {
          name: fr("shell.account.mySessions"),
        }),
      ).toBeInTheDocument();
      expect(
        within(panel).getByRole("link", { name: fr("shell.account.myTokens") }),
      ).toBeInTheDocument();
      expect(
        within(panel).getByRole("button", {
          name: fr("shell.account.signOut"),
        }),
      ).toBeInTheDocument();
      expect(
        // The menu's own caption (the theme picker's legend may say it too).
        within(panel).getAllByText(fr("shell.account.theme"))[0],
      ).toBeInTheDocument();
      // The French choice is the checked one.
      expect(
        within(panel).getByRole("radio", {
          name: LANGUAGE_NAMES.fr,
        }),
      ).toBeChecked();
    });

    it("draws the sidebar's groups and entries in French", () => {
      show(<Sidebar />);
      const bar = screen.getByRole("complementary", {
        name: fr("shell.sidebar.label"),
      });
      const navigation = within(bar).getByRole("navigation", {
        name: fr("shell.sidebar.mainNavigation"),
      });
      expect(
        within(navigation).getByRole("list", {
          name: fr("shell.nav.groupWork"),
        }),
      ).toBeInTheDocument();
      expect(
        within(navigation).getByRole("list", {
          name: fr("shell.nav.groupLibrary"),
        }),
      ).toBeInTheDocument();
      // The Models page of the library (S106-16) is in the library's own list, named in French.
      const library = within(navigation).getByRole("list", { name: fr("shell.nav.groupLibrary") });
      expect(within(library).getByRole("link", { name: fr("shell.nav.models") })).toHaveAttribute("href", "/library/models");
      expect(
        within(navigation).getByRole("link", {
          name: fr("shell.nav.projects"),
        }),
      ).toHaveAttribute("href", "/projects");
      expect(
        within(navigation).getByRole("link", { name: fr("shell.nav.inbox") }),
      ).toHaveAttribute("href", "/inbox");
      expect(
        within(navigation).getByRole("link", { name: fr("shell.nav.admin") }),
      ).toHaveAttribute("href", "/admin");
      expect(
        within(bar).getByRole("button", {
          name: new RegExp(fr("shell.sidebar.collapse")),
        }),
      ).toBeInTheDocument();
    });

    it("says what is running in French", async () => {
      await act(async () => show(<ActivityView org="acme" />));
      expect(
        screen.getByRole("group", { name: fr("shell.activity.filters") }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("option", { name: fr("shell.activity.everyAgent") }),
      ).toBeInTheDocument();
      expect(
        await screen.findByText(fr("shell.activity.nothingRunning")),
      ).toBeInTheDocument();
      expect(
        screen.getByText(fr("shell.activity.nothingEnded")),
      ).toBeInTheDocument();
      expect(
        screen.getByText(fr("shell.activity.inFlight", { count: 0 })),
      ).toBeInTheDocument();
    });

    it("walks the project wizard in French", async () => {
      show(<NewProjectPage />);
      expect(
        screen.getByRole("heading", { name: fr("shell.newProject.title") }),
      ).toBeInTheDocument();
      expect(
        screen.getByText(fr("shell.newProject.stepSummary")),
      ).toBeInTheDocument();
      const next = screen.getByRole("button", {
        name: fr("shell.newProject.next"),
      });
      expect(next).toBeDisabled();
      expect(next).toHaveAccessibleDescription(fr("shell.newProject.waitKind"));
      fireEvent.click(
        screen.getByLabelText(new RegExp(fr("shell.newProject.kindProcess"))),
      );
      fireEvent.click(next);
      await waitFor(() =>
        expect(next).toHaveAccessibleDescription(
          fr("shell.newProject.waitSlug"),
        ),
      );
      expect(
        screen.getByLabelText(fr("shell.newProject.slugLabel")),
      ).toBeInTheDocument();
    });
  });

  it("switches the account menu's own labels to French when French is chosen in it", () => {
    session.me = ada;
    show(<TopNav />);
    const button = () => screen.getByRole("button", { name: /Ada Lovelace/ });
    fireEvent.click(button());
    const panel = () =>
      document.getElementById(button().getAttribute("aria-controls")!)!;
    expect(
      within(panel()).getByRole("link", {
        name: english("shell.account.myAccount"),
      }),
    ).toBeInTheDocument();
    expect(
      within(panel()).getByRole("radio", {
        name: LANGUAGE_NAMES.en,
      }),
    ).toBeChecked();

    act(() =>
      fireEvent.click(
        within(panel()).getByRole("radio", {
          name: LANGUAGE_NAMES.fr,
        }),
      ),
    );

    expect(window.localStorage.getItem(LOCALE_KEY)).toBe("fr");
    expect(button()).toHaveAccessibleName(
      fr("shell.account.label", { name: "Ada Lovelace" }),
    );
    expect(
      within(panel()).getByRole("link", {
        name: fr("shell.account.myAccount"),
      }),
    ).toBeInTheDocument();
    expect(
      within(panel()).getByRole("link", { name: fr("shell.account.myTokens") }),
    ).toBeInTheDocument();
    expect(
      within(panel()).getByRole("button", {
        name: fr("shell.account.signOut"),
      }),
    ).toBeInTheDocument();
    expect(
      within(panel()).getByRole("group", { name: fr("shell.language.label") }),
    ).toBeInTheDocument();
    expect(
      within(panel()).queryByRole("link", {
        name: english("shell.account.myAccount"),
      }),
    ).toBeNull();
    expect(
      within(panel()).getByRole("radio", {
        name: LANGUAGE_NAMES.fr,
      }),
    ).toBeChecked();
  });
});
