// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  Activity,
  ArrowLeft,
  Bell,
  BookOpen,
  Boxes,
  Building2,
  ChartColumn,
  Database,
  FileStack,
  Fingerprint,
  Gauge,
  KeyRound,
  Lock,
  LogIn,
  Palette,
  ShieldCheck,
  Sparkles,
  Bot,
  Brain,
  Cpu,
  PlugZap,
  ChevronsUpDown,
  FolderKanban,
  House,
  IdCard,
  Inbox,
  Cable,
  Library,
  LayoutDashboard,
  AppWindow,
  Network,
  Globe,
  Plug,
  Puzzle,
  RadioTower,
  ScrollText,
  Server,
  MessagesSquare,
  Settings,
  Route,
  SquareKanban,
  TriangleAlert,
  UserRound,
  Users,
  UsersRound,
  Wallet,
  Workflow,
  Zap,
  BadgeCheck,
  GitBranch,
  MessageSquareText,
  CalendarClock,
  Terminal,
  Smartphone,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { Fragment, useId } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAdminSections } from "@/lib/admin-sections";
import { api } from "@/lib/api";
import { canManageOutposts } from "@/lib/memberships";
import { cn } from "@/lib/cn";
import type { Hue } from "@/lib/workflow-hue";
import type { BreadcrumbStep } from "@/components/ui";
import { shortId } from "@/lib/audit";
import { useCodeSessionsSetting } from "@/lib/code-sessions";
import { useSession } from "@/lib/session";
import { isSpaceSlug, SPACE_PATH } from "@/lib/spaces";
import type { AdminSection } from "@/lib/types";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import { NAV_CAPTION } from "./nav-caption";
import { RecentResources } from "./recent-resources";

/** A translator, `useMessages().t` in a component (ADR 0241); English when none is given. */
export type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

// Skills have their own entry (review of 7 Oct: "there is no direct link in the menu"). The
// `/integrations` page is where a person connects their AI assistant to Tranibor through the MCP
// door (inbound, whereas the connectors are where Tranibor reaches out). It is a person's own gesture, with
// their own token, not something one administers: it is opened from the menu under their name (S91-39).
// `label` is the English one; `key` is its message, translated at render (ADR 0241).
export const NAV: {
  href: string;
  label: string;
  key: MessageKey;
  icone: LucideIcon;
}[] = [
  // The home comes first (OR-1205-02): the Ask box as its hero, what waits, and where the person left off.
  { href: "/", label: "Home", key: "shell.nav.home", icone: House },
  // My space follows (ADR 0348 §1): what the person does on their own behalf, what runs in their name and its cost.
  {
    href: SPACE_PATH,
    label: "My space",
    key: "shell.nav.mySpace",
    icone: UserRound,
  },
  // Ask follows: the discussions (S63-55).
  {
    href: "/ask",
    label: "Ask",
    key: "shell.nav.ask",
    icone: MessageSquareText,
  },
  // The door Code beside Ask (S104-23, ADR 0344): the person's own coding CLI on a project. Shown only while the
  // organisation's `code_sessions` is `on` (`orgGroups`).
  { href: "/code", label: "Code", key: "shell.nav.code", icone: Terminal },
  // What the person kept of what Ask wrote for them (S95-04, ADR 0295 §6): beside the discussions.
  {
    href: "/artifacts",
    label: "Artifacts",
    key: "shell.nav.artifacts",
    icone: FileStack,
  },
  {
    href: "/projects",
    label: "Projects",
    key: "shell.nav.projects",
    icone: FolderKanban,
  },
  { href: "/agents", label: "Agents", key: "shell.nav.agents", icone: Bot },
  {
    href: "/skills",
    label: "Skills",
    key: "shell.nav.skills",
    icone: BookOpen,
  },
  {
    href: "/knowledge",
    label: "Knowledge",
    key: "shell.nav.knowledge",
    icone: Library,
  },
  {
    href: "/memories",
    label: "Memories",
    key: "shell.nav.memories",
    icone: Brain,
  },
  // What agents reach (2026-12-02): installed connectors, MCP servers and connector types, one space.
  {
    href: "/connectors",
    label: "Connectors",
    key: "shell.nav.connectors",
    icone: Cable,
  },
  {
    href: "/library/plugins",
    label: "Plugins",
    key: "shell.nav.plugins",
    icone: Puzzle,
  },
  // What a member may give an agent, and for which data (S106-16, ADR 0351).
  {
    href: "/library/models",
    label: "Models",
    key: "shell.nav.models",
    icone: Cpu,
  },
  {
    href: "/assistants",
    label: "Assistants",
    key: "shell.nav.assistants",
    icone: MessagesSquare,
  },
  { href: "/inbox", label: "Inbox", key: "shell.nav.inbox", icone: Inbox },
  // What is running now, and stopping it (S64-06, ADR 0142 §1).
  {
    href: "/activity",
    label: "Activity",
    key: "shell.nav.activity",
    icone: Activity,
  },
  {
    href: "/integrations",
    label: "Connect my assistant",
    key: "shell.nav.connectAssistant",
    icone: Plug,
  },
  { href: "/costs", label: "Spend", key: "shell.nav.spend", icone: Wallet },
  { href: "/admin", label: "Admin", key: "shell.nav.admin", icone: Settings },
];

/**
 * The pages that are a tab of another entry's space, not an entry of their own (S91-33, product owner's review of
 * 2026-12-22: seventeen entries made the menu dense): the memories in Knowledge, the plugins in Connectors.
 */
export const FOLDED_INTO: Readonly<Record<string, string>> = {
  "/memories": "/knowledge",
  "/library/plugins": "/connectors",
};

/** The organisation's pages the administration lists among its sections (S91-33): what it spends. */
export const IN_ADMINISTRATION: readonly string[] = ["/costs"];

/**
 * The pages opened from the menu under the person's name, not from the sidebar (S91-39, product owner's review of
 * 2026-12-23): connecting one's own assistant. The sidebar stays the organisation's there, with no current entry.
 */
export const IN_ACCOUNT_MENU: readonly string[] = ["/integrations"];

function under(prefix: string, pathname: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

export function isActiveEntry(href: string, pathname: string): boolean {
  // A space's entry stays current on the pages folded into it.
  if (Object.entries(FOLDED_INTO).some(([page, entry]) => entry === href && under(page, pathname))) return true;
  // The home is current on itself only: every address starts with `/`.
  if (href === "/") return pathname === "/";
  // A space's work item, run or action keeps its address under its slug (ADR 0348 §5): it is in My space.
  const inASpace = isSpaceSlug(/^\/p\/([^/]+)/.exec(pathname)?.[1]);
  if (href === SPACE_PATH)
    return pathname === href || pathname.startsWith(`${href}/`) || inASpace;
  // Projects own the list (`/projects`; `/projects/new` has its own header) and everything inside a project (`/p/*`).
  if (href === "/projects")
    return pathname === href || (pathname.startsWith("/p/") && !inASpace);
  return pathname.startsWith(href);
}

/**
 * The hue of each family of sections (ADR 0120): what one works in, what one defines, what one
 * configures. It tints the header of every page in the family. It no longer tints the navigation
 * itself: the tiles carry one accent (ADR 0259).
 */
export const GROUP_HUES = {
  work: 1,
  define: 2,
  configure: 7,
} as const satisfies Record<string, Hue>;

/** The entries, grouped: the work, what agents use, the organisation (S40-08). */
export const GROUPS: {
  titre: string;
  key: MessageKey;
  hue: Hue;
  entrees: string[];
}[] = [
  {
    titre: "Work",
    key: "shell.nav.groupWork",
    hue: GROUP_HUES.work,
    entrees: [
      "/",
      SPACE_PATH,
      "/ask",
      "/code",
      "/artifacts",
      "/projects",
      "/assistants",
      "/inbox",
      "/activity",
    ],
  },
  {
    titre: "Library",
    key: "shell.nav.groupLibrary",
    hue: GROUP_HUES.define,
    entrees: [
      "/agents",
      "/skills",
      "/knowledge",
      "/connectors",
      "/library/models",
    ],
  },
  {
    titre: "Organisation",
    key: "shell.nav.groupOrganisation",
    hue: GROUP_HUES.configure,
    entrees: ["/admin"],
  },
];

// ───────────────────────────── scopes (S30-03) ─────────────────────────────

/**
 * Where the navigation stands (S30-03, plan item 11): the sidebar switches scope, Temporal-style.
 * At the organisation's level it lists the organisation's pages; inside a project, the project's
 * sections; inside the administration, its sections. The tab rows of the project and of the
 * administration are gone: this list and the breadcrumbs carry the hierarchy.
 */
export type Scope =
  | { kind: "org" }
  | { kind: "project"; slug: string }
  | { kind: "admin" };

export function scopeOf(pathname: string): Scope {
  const project = /^\/p\/([^/]+)/.exec(pathname);
  // A space is not a project (ADR 0348 §5): its pages under its slug are in the organisation's navigation.
  if (project && !isSpaceSlug(project[1]))
    return { kind: "project", slug: decodeURIComponent(project[1]!) };
  if (under("/admin", pathname) || IN_ADMINISTRATION.some((page) => under(page, pathname)))
    return { kind: "admin" };
  return { kind: "org" };
}

export interface NavEntry {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Counts what waits for a person (the inbox). */
  counts?: boolean;
  active: (pathname: string) => boolean;
}

export interface NavGroup {
  title: string;
  /** The family's hue (ADR 0120). */
  hue?: Hue;
  /**
   * What the group is about, where it is drawn as a box (the administration's overview); the sidebar's caption
   * stays words alone (ADR 0259). It is none of the core's entries' pictograms: the eye tells a box from its rows.
   */
  icon?: LucideIcon;
  entries: NavEntry[];
}

export function orgGroups(
  t: Translate = english,
  options: { code?: boolean } = {},
): NavGroup[] {
  return GROUPS.map((group) => ({
    title: t(group.key),
    hue: group.hue,
    // Code is an entry only where the organisation opened code sessions (S104-23).
    entries: group.entrees
      .filter((href) => href !== "/code" || options.code)
      .map((href) => {
        const navEntry = NAV.find((n) => n.href === href)!;
        return {
          href,
          label: t(navEntry.key),
          icon: navEntry.icone,
          counts: href === "/inbox",
          active: (pathname: string) => isActiveEntry(href, pathname),
        };
      }),
  }));
}

/**
 * A project's sections, grouped: Work, Define, Configure (plan item 11). Only routes that exist
 * are linked: costs have no page of their own yet — they are on the overview, which leads the list.
 */
export function projectGroups(
  slug: string,
  t: Translate = english,
): NavGroup[] {
  const base = `/p/${encodeURIComponent(slug)}`;
  const section = (
    suffix: string,
    label: string,
    icon: LucideIcon,
    also: string[] = [],
  ): NavEntry => ({
    href: `${base}${suffix}`,
    label,
    icon,
    active: (pathname: string) =>
      suffix === ""
        ? pathname === base
        : [suffix, ...also].some(
            (s) =>
              pathname === `${base}${s}` || pathname.startsWith(`${base}${s}/`),
          ),
  });
  return [
    {
      title: t("shell.nav.groupWork"),
      hue: GROUP_HUES.work,
      entries: [
        section("", t("shell.nav.overview"), LayoutDashboard),
        // A ticket and its runs belong to the board (S23-12).
        section("/board", t("shell.nav.board"), SquareKanban, [
          "/items",
          "/runs",
        ]),
        // The workflow as a line, with the tickets travelling through it (S67-29).
        section("/flow", t("shell.nav.flow"), Route),
        { ...section("/inbox", t("shell.nav.inbox"), Inbox), counts: true },
        // The organisation's Activity narrowed to the project (S64-06): one screen, not a route per
        // project, which cost the bundle a second copy of the screen's chunks.
        {
          href: `/activity?project=${encodeURIComponent(slug)}`,
          label: t("shell.nav.activity"),
          icon: Activity,
          active: () => false,
        },
        section("/findings", t("shell.nav.findings"), TriangleAlert),
      ],
    },
    {
      title: t("shell.nav.groupDefine"),
      hue: GROUP_HUES.define,
      entries: [
        section("/workflows", t("shell.nav.workflows"), Workflow, [
          "/workflow",
        ]),
        section("/agents", t("shell.nav.agents"), Bot),
        section("/knowledge", t("shell.nav.knowledge"), Library),
        section("/actions", t("shell.nav.actions"), Zap),
        section("/memory", t("shell.nav.memory"), Brain),
      ],
    },
    {
      title: t("shell.nav.groupConfigure"),
      hue: GROUP_HUES.configure,
      entries: [
        section("/integrations", t("shell.nav.integrations"), Plug),
        section("/members", t("shell.nav.members"), Users),
        section("/settings", t("shell.nav.settings"), Settings),
      ],
    },
  ];
}

/**
 * The icon an extension's section names (`icon` in `ui-manifest.schema.json`, S42-15): a closed vocabulary
 * the console draws itself, so an extension never ships an asset. An absent or unknown name is the
 * generic settings icon.
 */
export const SECTION_ICONS: Record<
  NonNullable<AdminSection["icon"]>,
  LucideIcon
> = {
  building: Building2,
  shield: ShieldCheck,
  gauge: Gauge,
  fingerprint: Fingerprint,
  "log-in": LogIn,
  palette: Palette,
  users: Users,
  key: KeyRound,
  lock: Lock,
  plug: Plug,
  globe: Globe,
  server: Server,
  database: Database,
  wallet: Wallet,
  scroll: ScrollText,
  bell: Bell,
  settings: Settings,
};

export function sectionIcon(name: string | undefined): LucideIcon {
  return (
    (name && SECTION_ICONS[name as keyof typeof SECTION_ICONS]) || Settings
  );
}

/**
 * The icons that say an extension's section is about identity (who people are, how they sign in). Such a
 * section is drawn inside the core's Identity page rather than as an entry of its own (S44-04):
 * an extension could declare two identity sections next to the Platform page's own sign-in card: three
 * places for one subject, two of them showing the same rows.
 */
export const IDENTITY_ICONS: readonly NonNullable<AdminSection["icon"]>[] = [
  "fingerprint",
  "log-in",
];

export function isIdentitySection(section: {
  icon?: AdminSection["icon"];
}): boolean {
  return !!section.icon && IDENTITY_ICONS.includes(section.icon);
}

/**
 * The administration's sections: the core's screens, then one per section an extension declares (ADR 0032),
 * grouped by what one comes for (owner review of 2026-12-22); the overview shows the same groups as boxes.
 * What one organisation administers comes first; what spans
 * the whole instance (every organisation, the deployment) is its own group, so a platform
 * administrator does not read the list of every tenant as a page of their organisation. A section of
 * scope `platform` is only served to a platform administrator (`/ui/admin-sections`), so an
 * organisation administrator of a shared instance sees the instance group with the core's read-only
 * pages alone.
 *
 * Outposts are listed for whoever manages them (`outpost:manage`, the organisation's administrator):
 * every route behind that page refuses anyone else, so the entry would lead to a refusal.
 */
export function adminGroups(
  extensionSections: {
    id: string;
    title: string;
    icon?: AdminSection["icon"];
    scope?: AdminSection["scope"];
    page?: AdminSection["page"];
  }[] = [],
  can: { outposts?: boolean; apps?: boolean } = {},
  t: Translate = english,
): NavGroup[] {
  const page = (href: string, label: string, icon: LucideIcon): NavEntry => ({
    href,
    label,
    icon,
    active: (pathname: string) => pathname === href,
  });
  // A page that has pages below it (one outpost): the entry stays the current one there.
  const pages = (href: string, label: string, icon: LucideIcon): NavEntry => ({
    ...page(href, label, icon),
    active: (pathname: string) =>
      pathname === href || pathname.startsWith(`${href}/`),
  });
  const extension = (s: {
    id: string;
    title: string;
    icon?: AdminSection["icon"];
  }) => pages(`/admin/x/${s.id}`, s.title, sectionIcon(s.icon));
  // A section drawn on a page of the core (Identity, or the one its `page` names) has no entry of its own.
  const shown = extensionSections.filter((s) => !isIdentitySection(s) && !s.page);
  // What one configures (S55-11): the administration wears the hue of Admin in the sidebar.
  const group = (
    title: MessageKey,
    icon: LucideIcon,
    entries: NavEntry[],
  ): NavGroup => ({
    title: t(title),
    hue: GROUP_HUES.configure,
    icon,
    entries,
  });
  return [
    group("shell.nav.groupOrganisation", Building2, [
      page("/admin", t("shell.nav.overview"), LayoutDashboard),
      page("/admin/settings", t("shell.nav.settings"), Settings),
      page("/admin/policy-ceiling", t("shell.nav.policyCeiling"), Gauge),
      pages("/costs", t("shell.nav.spend"), Wallet),
      page("/admin/usage", t("shell.nav.usage"), ChartColumn),
      ...shown.filter((s) => s.scope !== "platform").map(extension),
    ]),
    group("shell.nav.groupPeople", IdCard, [
      pages("/admin/members", t("shell.nav.members"), Users),
      pages("/admin/groups", t("shell.nav.groups"), UsersRound),
      page("/admin/identity", t("shell.nav.identity"), Fingerprint),
    ]),
    group("shell.nav.groupNetwork", Network, [
      // Its tabs, a host's rule and the creation page are below it: the entry stays the current one there.
      pages("/admin/egress", t("shell.nav.network"), Globe),
      ...(can.outposts
        ? [pages("/admin/outposts", t("shell.nav.outposts"), RadioTower)]
        : []),
      // One entry has its own page below the log (#2953): the entry stays the current one there.
      pages("/admin/audit", t("shell.nav.audit"), ScrollText),
    ]),
    group("shell.nav.groupAi", Sparkles, [
      // Its Requests tab is below it (ADR 0384); the providers are an entry of their own.
      {
        ...page("/admin/models", t("shell.nav.models"), Cpu),
        active: (pathname: string) =>
          pathname === "/admin/models" || pathname === "/admin/models/requests",
      },
      page("/admin/models/providers", t("shell.nav.providers"), PlugZap),
      page("/admin/data-classes", t("shell.nav.dataClasses"), ShieldCheck),
      page("/admin/remote-agents", t("shell.nav.remoteAgents"), Bot),
    ]),
    group("shell.nav.groupUses", AppWindow, [
      page("/admin/ask", t("shell.nav.ask"), MessageSquareText),
      page("/admin/automations", t("shell.nav.automations"), CalendarClock),
      // Members' spaces (ADR 0348 §6, §7): the organisation's policy and each member's amounts, never a content.
      page("/admin/spaces", t("shell.nav.spaces"), UserRound),
      page("/admin/code-sessions", t("shell.nav.codeSessions"), Terminal),
      page("/admin/artifacts", t("shell.nav.artifactSettings"), FileStack),
      page("/admin/notifications", t("shell.nav.notifications"), Bell),
      // The partner's customers (S112-34): `app:manage`, the organisation's administrator only.
      ...(can.apps ? [pages("/admin/apps", t("shell.nav.apps"), Smartphone)] : []),
    ]),
    {
      title: t("shell.nav.groupInstance"),
      icon: Boxes,
      entries: [
        page("/admin/platform", t("shell.nav.platform"), Server),
        page("/admin/data-retention", t("shell.nav.dataRetention"), Database),
        page("/admin/github-app", t("shell.nav.githubApp"), GitBranch),
        page("/admin/edition", t("shell.nav.edition"), BadgeCheck),
        ...shown.filter((s) => s.scope === "platform").map(extension),
      ],
    },
  ];
}

/** The label of the section a path is in, for the breadcrumbs. */
export function sectionOf(
  pathname: string,
  groups: NavGroup[],
): NavEntry | undefined {
  return groups
    .flatMap((g) => g.entries)
    .find((e) => e.href !== "/inbox" && e.active(pathname));
}

/**
 * The steps of an administration page below "Administration": its section, then, on a page below
 * the section (one outpost), what that page is: an identifier, shown as written.
 */
export function adminTrail(
  pathname: string,
  section: NavEntry | undefined,
  t: Translate = english,
): BreadcrumbStep[] {
  if (!section || section.href === "/admin") return [];
  const below = pathname.slice(section.href.length).split("/").filter(Boolean);
  if (below.length === 0) return [{ label: section.label }];
  if (section.href === "/admin/models")
    return [
      { href: section.href, label: section.label },
      { label: t("partsB.adminModelRequests.tab") },
    ];
  // A member's page is named by an opaque id: the trail says what it is, the page says whose (ADR 0162).
  if (section.href === "/admin/members")
    return [
      { href: section.href, label: section.label },
      // The invitation page is the list's creation page (OR-1204-14).
      {
        label:
          below[0] === "new" ? t("partsB.memberInvite.title") : t("shell.nav.profile"),
      },
    ];
  // A host's rule is named by an opaque id too, and its creation page is not a host (OR-1204-16).
  if (section.href === "/admin/egress")
    return [
      { href: section.href, label: section.label },
      {
        label:
          below[0] === "new"
            ? t("admin.egress.newTitle")
            : below[0] === "activity"
              ? t("admin.egress.tabActivity")
              : below[0] === "settings"
                ? t("admin.egress.tabSettings")
                : t("admin.egress.ruleTitle"),
      },
    ];
  // A new customer, or one by its short name (S112-34).
  if (section.href === "/admin/apps")
    return [
      { href: section.href, label: section.label },
      {
        label:
          below[0] === "new" ? (
            t("appsAdmin.addCustomer")
          ) : below[0] === "updates" ? (
            t("appsRollouts.title")
          ) : (
            <span data-verbatim>{decodeURIComponent(below.at(-1)!)}</span>
          ),
      },
    ];
  // A section's list has its creation page and its rows' pages below it (ADR 0265).
  if (section.href.startsWith("/admin/x/"))
    return [
      { href: section.href, label: section.label },
      {
        label:
          below[1] === "new" ? (
            t("dataTable.create")
          ) : (
            <span data-verbatim>{decodeURIComponent(below.at(-1)!)}</span>
          ),
      },
    ];
  // An audit entry is named by its id, shortened as the log shows it.
  if (section.href === "/admin/audit")
    return [
      { href: section.href, label: section.label },
      { label: <span data-verbatim>{shortId(decodeURIComponent(below[0]!))}</span> },
    ];
  return [
    { href: section.href, label: section.label },
    { label: <span data-verbatim>{decodeURIComponent(below[0]!)}</span> },
  ];
}

/**
 * The steps below a project's section, from its path: a workflow, an action, a client — an
 * identifier, shown as written. A ticket and a run write their own trail (they know its key).
 */
export function projectTrail(
  slug: string,
  pathname: string,
  t: Translate = english,
): BreadcrumbStep[] | null {
  const base = `/p/${encodeURIComponent(slug)}`;
  // A ticket and a run write their own trail; the page that files a new ticket does not.
  if (/\/(items|runs)\/(?!new$)/.test(pathname.slice(base.length))) return null;
  const section = sectionOf(pathname, projectGroups(slug, t));
  if (!section || section.href === base) return [];
  const reste = pathname.slice(section.href.length).split("/").filter(Boolean);
  if (reste.length === 0) return [{ label: section.label }];
  const pageKey =
    PAGES_OF_A_SECTION[`${section.href.slice(base.length)}/${reste[0]}`];
  const page = pageKey ? t(pageKey) : undefined;
  return [
    { href: section.href, label: section.label },
    // A page the console names ("Library") is written as a label; anything else is data — a
    // workflow's name, an action's id — shown as written.
    {
      label: page ?? <span data-verbatim>{decodeURIComponent(reste[0]!)}</span>,
    },
  ];
}

/** The fixed pages under a section, by their path below the project: named, never shown as a raw segment. */
const PAGES_OF_A_SECTION: Record<string, MessageKey> = {
  "/workflows/library": "shell.nav.pageLibrary",
  "/agents/pin": "shell.nav.pagePinAgent",
  "/knowledge/new": "shell.nav.pageNewKnowledgeBase",
  // `/items/new` sits under the board's section, which `/items` belongs to.
  "/board/new": "shell.nav.pageNewWorkItem",
  "/workflows/new": "shell.nav.pageNewWorkflow",
  "/members/new": "shell.nav.pageInviteMember",
  // The settings' groups (S55-07, `components/project-settings/groups.tsx`).
  "/settings/general": "shell.nav.pageGeneral",
  "/settings/connections": "shell.nav.pageConnections",
  "/settings/agents": "shell.nav.agents",
  "/settings/security": "shell.nav.pageGuardrails",
  "/settings/people": "shell.nav.pagePeople",
  "/settings/danger": "shell.nav.pageDangerZone",
};

/**
 * The organisation's page a path is in, with its family's hue (S55-11): the header of an organisation
 * page wears the icon and the colour of its entry in the sidebar, as a project's pages do.
 */
export function orgSection(
  pathname: string,
  t: Translate = english,
): { entry: NavEntry; hue?: Hue } | undefined {
  const scope = scopeOf(pathname).kind;
  if (scope === "project") return undefined;
  // A page folded into a space keeps its own icon in its header, on the hue of the space's family (S91-33).
  const folded = Object.keys(FOLDED_INTO).find((page) => under(page, pathname));
  if (folded) {
    const own = NAV.find((n) => n.href === folded)!;
    const space = orgGroups(t).find((g) => g.entries.some((e) => e.href === FOLDED_INTO[folded]));
    return {
      entry: { href: folded, label: t(own.key), icon: own.icone, active: (path: string) => under(folded, path) },
      hue: space?.hue,
    };
  }
  // A page of the account menu has no entry in the sidebar: its header wears its own icon (S91-39).
  const personal = IN_ACCOUNT_MENU.find((page) => under(page, pathname));
  if (personal) {
    const own = NAV.find((n) => n.href === personal)!;
    return {
      entry: { href: personal, label: t(own.key), icon: own.icone, active: (path: string) => under(personal, path) },
      hue: GROUP_HUES.configure,
    };
  }
  // Spend is listed by the administration: its header wears its hue.
  // The header of /code wears its entry's icon whatever the setting: the page itself says when it is off (S104-23).
  for (const group of scope === "admin" ? adminGroups([], {}, t) : orgGroups(t, { code: true })) {
    const entry = group.entries.find((e) => e.active(pathname));
    if (entry) return { entry, hue: group.hue };
  }
  return undefined;
}

/** The section a project path is in, with its family's hue: what a page's header shows (S55-02). */
export function projectSection(
  slug: string,
  pathname: string,
  t: Translate = english,
): { entry: NavEntry; hue?: Hue } | undefined {
  for (const group of projectGroups(slug, t)) {
    const entry = group.entries.find((e) => e.active(pathname));
    if (entry) return { entry, hue: group.hue };
  }
  return undefined;
}

/** The groups of the current scope; the queries are those the pages read too (one request each). */
export function useNavGroups(
  pathname: string,
): { scope: Scope; groups: NavGroup[] } {
  const scope = scopeOf(pathname);
  const { org, me } = useSession();
  const { t } = useMessages();
  const codeSessions = useCodeSessionsSetting();
  const sections = useAdminSections(org, {
    retry: false,
    enabled: scope.kind === "admin",
  });
  const groups =
    scope.kind === "project"
      ? projectGroups(scope.slug, t)
      : scope.kind === "admin"
        ? adminGroups(
            sections.data ?? [],
            {
              outposts: canManageOutposts(me?.memberships ?? [], org),
              apps: (me?.memberships ?? []).some((m) => m.org === org && !m.project_slug && m.role === "org_admin"),
            },
            t,
          )
        : orgGroups(t, { code: codeSessions.on });
  return { scope, groups };
}

// ───────────────────────────── rendering ─────────────────────────────

/** The number of things waiting for someone: read aloud as such, not as a bare digit. */
export function Count({ n, className }: { n: number; className?: string }) {
  const { t } = useMessages();
  return (
    <span
      className={cn(
        "ml-1.5 inline-flex min-w-5 items-center justify-center rounded-pill bg-primary px-1.5 font-mono text-[11px] tabular-nums text-primary-foreground",
        className,
      )}
    >
      <span aria-hidden>{n}</span>
      <span className="sr-only">, {t("shell.nav.waiting", { n })}</span>
    </span>
  );
}

/**
 * The head of a scope: inside a project, the way back to the organisation and the project switcher;
 * inside the administration, the way back. A `<details>` menu of links: no script, a keyboard
 * opens it with Enter.
 */
function ScopeHeader({
  scope,
  compact,
  rail,
}: {
  scope: Scope;
  compact: boolean;
  rail: boolean;
}) {
  const { org } = useSession();
  const { t } = useMessages();
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: scope.kind === "project",
  });
  const project = useQuery({
    queryKey: ["project", scope.kind === "project" ? scope.slug : ""],
    queryFn: () => api.project(scope.kind === "project" ? scope.slug : ""),
    enabled: scope.kind === "project",
  });
  if (scope.kind === "org") return null;
  const back = (
    <Link
      href="/projects"
      title={rail ? t("shell.nav.allOfTitle", { org }) : undefined}
      className={cn(
        "flex items-center gap-2 rounded px-2 text-xs text-ink-muted no-underline hover:bg-surface-muted hover:text-ink",
        compact
          ? "h-7 pointer-coarse:min-h-11 rail:justify-center rail:px-0"
          : "min-h-11",
      )}
    >
      <ArrowLeft aria-hidden className="size-4 shrink-0" strokeWidth={1.75} />
      <span className={cn(compact && "rail:sr-only")}>
        {t("shell.nav.allOf")}{" "}
        <span data-verbatim className="font-mono">
          {org}
        </span>
      </span>
    </Link>
  );
  if (scope.kind === "admin") return <div className="mb-3">{back}</div>;
  const name = project.data?.name ?? scope.slug;
  return (
    <div className="mb-3 space-y-1" data-testid="project-switcher">
      {back}
      <details className={cn("group relative", compact && "rail:hidden")}>
        <summary
          className="flex cursor-pointer list-none items-center gap-2 rounded border border-line px-2 py-1.5 text-sm font-medium text-ink hover:bg-surface-muted [&::-webkit-details-marker]:hidden"
          aria-label={t("shell.nav.projectSwitchLabel", { name })}
        >
          <FolderKanban
            aria-hidden
            className="size-4 shrink-0 text-ink-muted"
            strokeWidth={1.75}
          />
          <span data-verbatim className="min-w-0 flex-1 truncate">
            {name}
          </span>
          <ChevronsUpDown
            aria-hidden
            className="size-4 shrink-0 text-ink-muted"
            strokeWidth={1.75}
          />
        </summary>
        <ul
          aria-label={t("shell.nav.switchProject")}
          className="raised absolute inset-x-0 z-30 mt-1 max-h-72 overflow-y-auto rounded-md border border-line p-1 shadow-raised"
        >
          {(projects.data?.items ?? []).map((p) => (
            <li key={p.slug}>
              <Link
                href={`/p/${p.slug}`}
                aria-current={p.slug === scope.slug ? "true" : undefined}
                className={cn(
                  "flex min-h-8 items-center rounded px-2 text-sm no-underline hover:bg-surface-muted",
                  p.slug === scope.slug
                    ? "font-medium text-ink"
                    : "text-ink-muted",
                )}
              >
                <span data-verbatim>{p.name ?? p.slug}</span>
              </Link>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

/**
 * The navigation in groups, the same everywhere: in the sidebar (dense, folds into a rail) and in the
 * menu panel below 1280 px (44 px targets). It follows the scope: the organisation's, a project's or
 * the administration's (S30-03).
 *
 * Both can be in the page at once — the bar is only hidden below 1280 px —: the captions' ids come
 * from `useId`, or `aria-labelledby` would point at a duplicate.
 */
export function NavigationList({
  pathname,
  aDecider,
  variante,
  rail = false,
}: {
  pathname: string;
  /** What waits for a person, counted on the "inbox" entry (S23-02). */
  aDecider: number;
  variante: "barre" | "panneau";
  /** The bar is folded: the icons carry their label as a tooltip. */
  rail?: boolean;
}) {
  const id = useId();
  const barre = variante === "barre";
  const { scope, groups } = useNavGroups(pathname);
  return (
    <>
      <ScopeHeader scope={scope} compact={barre} rail={rail} />
      {groups.map((group, rank) => {
        // A title may hold spaces, and `aria-labelledby` reads a space as two ids.
        const titleId = `${id}-${group.title.replace(/[^A-Za-z0-9_-]+/g, "-")}`;
        return (
          <Fragment key={group.title}>
            <div className={barre ? "mb-5 rail:mb-3" : "mt-4"}>
              {/* A caption, not a heading: the page carries its only h1 and its sections. */}
              <p
                id={titleId}
                className={cn(NAV_CAPTION, barre && "rail:sr-only")}
              >
                {group.title}
              </p>
              <ul aria-labelledby={titleId} className="space-y-0.5">
                {group.entries.map((entry) => {
                  const Icone = entry.icon;
                  const active = entry.active(pathname);
                  return (
                    <li key={entry.href}>
                      <Link
                        href={entry.href}
                        aria-current={active ? "page" : undefined}
                        title={barre && rail ? entry.label : undefined}
                        data-nav-row
                        className={cn(
                          "relative flex items-center rounded-nav-item no-underline",
                          barre
                            ? "h-9 gap-2.5 px-1.5 text-[13.5px] pointer-coarse:min-h-11 rail:justify-center rail:px-0"
                            : "min-h-11 gap-3 px-2 text-sm",
                          // The label is in the body ink at rest (owner review of 2026-12-22: muted labels
                          // read as disabled); the current row adds the weight, the surface and the filled tile.
                          active
                            ? "bg-surface-muted font-semibold text-ink"
                            : "text-ink hover:bg-surface-muted/60",
                        )}
                      >
                        {/* The tile (ADR 0259): neutral, and filled with the accent when the row is the current one. */}
                        <span
                          data-nav-tile
                          className={cn(
                            "grid size-[26px] shrink-0 place-items-center rounded-tile border",
                            active
                              ? "border-primary bg-primary text-primary-foreground"
                              : "border-line bg-surface-muted text-ink-muted",
                          )}
                        >
                          <Icone
                            aria-hidden
                            className="size-[15px]"
                            strokeWidth={1.75}
                          />
                        </span>
                        {/* One line: a long label (the inbox in French) is cut, never wrapped onto a second line. */}
                        <span className={cn("min-w-0 truncate", barre && "rail:sr-only")}>
                          {entry.label}
                        </span>
                        {entry.counts && aDecider > 0 && (
                          <Count
                            n={aDecider}
                            className={cn(
                              "ml-auto",
                              barre &&
                                "rail:absolute rail:-top-0.5 rail:right-0 rail:ml-0 rail:min-w-4 rail:px-1 rail:text-[10px]",
                            )}
                          />
                        )}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
            {/* What the person opened lately: a section of its own after the work, not rows wedged inside it. */}
            {rank === 0 && scope.kind === "org" && (
              <RecentResources pathname={pathname} compact={barre} />
            )}
          </Fragment>
        );
      })}
    </>
  );
}
