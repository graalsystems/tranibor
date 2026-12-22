// SPDX-License-Identifier: Apache-2.0
/** What the knowledge pages say about a base and its documents (ADR 0051). */
import { relative } from "./format";
import { counted } from "./counted";
import { renderedLocale, tl, type MessageKey } from "./i18n";
import type {
  KnowledgeBase,
  KnowledgeDocument,
  KnowledgeEvalCase,
  KnowledgeGrant,
  KnowledgePermissions,
  KnowledgeSource,
  OrgConnector,
} from "./types";

/** Where a base is served, said in words: who reads it, which runs get it. */
export function scopeLabel(
  base: Pick<KnowledgeBase, "scope" | "projects" | "groups">,
): string {
  if (base.scope === "projects")
    return tl("lib.knowledge.scopeProjects", {
      projects: (base.projects ?? []).join(", "),
    });
  if (base.scope === "groups")
    return tl("lib.knowledge.scopeGroups", {
      groups: (base.groups ?? []).join(", "),
    });
  return tl("lib.knowledge.scopeOrg");
}

/** Whether a project's runs are served this base: an organisation-wide one, or one that names the project. */
export function servedToProject(
  base: Pick<KnowledgeBase, "scope" | "projects">,
  slug: string,
): boolean {
  return (
    base.scope === "org" ||
    (base.scope === "projects" && (base.projects ?? []).includes(slug))
  );
}

/** Whether a base is the project's own: created from it, so its owners curate it (`owner_project`). */
export function ownedByProject(
  base: Pick<KnowledgeBase, "owner_project">,
  slug: string,
): boolean {
  return base.owner_project === slug;
}

/** Whether the person is an administrator of the organisation (an `org_admin` role held on no project). */
export function isOrgAdminOf(
  memberships: readonly {
    org?: string | null;
    role?: string | null;
    project_slug?: string | null;
  }[],
  org: string,
): boolean {
  return memberships.some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
}

/** Who may create and curate a project's bases: an organisation administrator, or an owner of this project. */
export function managesKnowledgeOf(
  memberships: readonly {
    org?: string | null;
    role?: string | null;
    project_slug?: string | null;
  }[],
  org: string,
  slug: string,
): boolean {
  return (
    isOrgAdminOf(memberships, org) ||
    memberships.some(
      (m) =>
        m.org === org && m.project_slug === slug && m.role === "project_owner",
    )
  );
}

/** A base the project is served without owning: an organisation's base scoped to several projects. */
export function alsoServedToProject(
  base: Pick<KnowledgeBase, "scope" | "projects" | "owner_project">,
  slug: string,
): boolean {
  return (
    base.scope === "projects" &&
    (base.projects ?? []).includes(slug) &&
    !ownedByProject(base, slug)
  );
}

/** The registry's "Used by", in words: who is served, with the projects' names where known. */
export function usedByLabel(
  base: Pick<KnowledgeBase, "scope" | "projects" | "groups">,
  projectNames: Record<string, string> = {},
): string {
  if (base.scope === "projects")
    return (base.projects ?? []).map((p) => projectNames[p] ?? p).join(", ");
  if (base.scope === "groups")
    return tl("lib.knowledge.usedByGroups", {
      groups: (base.groups ?? []).join(", "),
    });
  return tl("lib.knowledge.usedByAll");
}

/** What a list says of a base's health (S88-23): a few words, the banner's sentence as its title. */
export interface HealthBadge {
  tone: HealthTone;
  label: string;
  /** What is wrong, each counted: `5 documents failed`. */
  wrong: string[];
  title: string;
  /** Something waits for a person: what the "To fix" filter keeps. */
  attention: boolean;
  /** The order of a sort: what needs a person first, then work running, ready, empty, archived. */
  rank: number;
}
const HEALTH_RANK: Record<BaseHealth["state"], number> = {
  attention: 1,
  converting: 2,
  ready: 3,
  empty: 4,
  archived: 5,
};

/** The state of a base in a list, read as its banner reads it, with what is wrong counted in a few words. */
export function healthBadge(base: KnowledgeBase): HealthBadge {
  const health = baseHealth(base);
  const counts = base.documents_by_status ?? {};
  const failed = (counts.failed ?? 0) + (counts.index_failed ?? 0);
  const failing = base.sources_failing ?? 0;
  const overdue = base.sources_overdue ?? 0;
  const disputed = base.conflicts_open ?? 0;
  const wrong =
    health.state === "attention"
      ? [
          failed
            ? counted(
                failed,
                "lib.knowledge.health.short.failed.one",
                "lib.knowledge.health.short.failed.many",
              )
            : "",
          failing
            ? counted(
                failing,
                "lib.knowledge.health.short.sourcesFailing.one",
                "lib.knowledge.health.short.sourcesFailing.many",
              )
            : "",
          overdue
            ? counted(
                overdue,
                "lib.knowledge.health.overdueSources.one",
                "lib.knowledge.health.overdueSources.many",
              )
            : "",
          disputed
            ? counted(
                disputed,
                "lib.knowledge.health.short.disputed.one",
                "lib.knowledge.health.short.disputed.many",
              )
            : "",
        ].filter(Boolean)
      : [];
  return {
    tone: health.tone,
    label: health.title,
    wrong,
    title: health.detail,
    attention: health.state === "attention",
    // A failure comes before a conflict, which stops nobody from being served.
    rank: health.tone === "danger" ? 0 : HEALTH_RANK[health.state],
  };
}

/** Below this share of expected documents found, a base's search misses more than it finds. */
const RECALL_POOR = 0.5;
/** Below this share, its search is worth a look. */
const RECALL_FAIR = 0.8;

/**
 * Whether an eval ran on an index that held no passage, by the health report's own rule
 * (`health.measured_nothing`, S88-32): its recall of 0 says nothing of the search.
 */
export function measuredNothing(result: KnowledgeBase["eval_result"]): boolean {
  if (!result?.ran_at) return false;
  if (typeof result.passages === "number") return result.passages === 0;
  const cases = result.cases ?? [];
  return (
    result.mode === "hybrid" &&
    cases.length > 0 &&
    cases.every((one) => !(one.returned ?? []).length)
  );
}

/** What the last eval says of a base's search (recall@5), or that nothing was measured (S88-23). */
export function searchQuality(
  base: Pick<KnowledgeBase, "eval_set" | "eval_result" | "index_backend">,
): { tone?: HealthTone; label: string; title: string; recall: number | null } {
  if (base.index_backend === "external") {
    return {
      label: "—",
      title: tl("lib.knowledge.quality.external"),
      recall: null,
    };
  }
  const questions = (base.eval_set ?? []).length;
  const recall = base.eval_result?.recall;
  if (questions && measuredNothing(base.eval_result)) {
    return {
      label: tl("lib.knowledge.quality.notMeasured"),
      title: tl("lib.knowledge.quality.emptyIndex"),
      recall: null,
    };
  }
  if (!questions || typeof recall !== "number") {
    return {
      label: tl("lib.knowledge.quality.notMeasured"),
      title: tl(
        questions
          ? "lib.knowledge.quality.neverRun"
          : "lib.knowledge.quality.noQuestion",
      ),
      recall: null,
    };
  }
  const tone: HealthTone | undefined =
    recall < RECALL_POOR ? "danger" : recall < RECALL_FAIR ? "warn" : undefined;
  return {
    ...(tone ? { tone } : {}),
    label: recallLabel(recall),
    title: counted(
      questions,
      "lib.knowledge.quality.measured.one",
      "lib.knowledge.quality.measured.many",
    ),
    recall,
  };
}

/** `{"ready": 3, "failed": 1}` → `3 ready · 1 failed`. */
export function statusSummary(
  counts: Record<string, number> | undefined,
): string {
  const order: [string, MessageKey, MessageKey][] = [
    [
      "ready",
      "lib.knowledge.status.ready.one",
      "lib.knowledge.status.ready.many",
    ],
    ["pending", "lib.knowledge.status.pending", "lib.knowledge.status.pending"],
    [
      "converting",
      "lib.knowledge.status.converting",
      "lib.knowledge.status.converting",
    ],
    ["failed", "lib.knowledge.status.failed", "lib.knowledge.status.failed"],
    // Converted, but the search index refused it (#3370): in no other count.
    [
      "index_failed",
      "lib.knowledge.status.indexFailed",
      "lib.knowledge.status.indexFailed",
    ],
  ];
  const parts = order
    .filter(([s]) => (counts ?? {})[s])
    .map(([s, one, many]) => counted(counts![s]!, one, many));
  return parts.length ? parts.join(" · ") : tl("lib.knowledge.noDocument");
}

/** Whether a conversion still runs in the background (the page then polls). */
export function stillConverting(
  base: Pick<KnowledgeBase, "documents_by_status"> | undefined,
): boolean {
  const counts = base?.documents_by_status ?? {};
  return Boolean(counts.pending || counts.converting);
}

/** How the index ranks here, in words: the page says when pgvector is missing. */
export function searchModeLabel(mode: string | undefined): string {
  if (mode === "hybrid") return tl("lib.knowledge.searchMode.hybrid");
  if (mode === "full-text") return tl("lib.knowledge.searchMode.fullText");
  if (mode === "in-process") return tl("lib.knowledge.searchMode.inProcess");
  if (mode === "external") return tl("lib.knowledge.searchMode.external");
  return mode ?? "—";
}

/**
 * One question per line: `question | expected.docx, other.pdf`, and optionally `| Section > Subsection`,
 * the section expected to answer. Lines without `|` are ignored.
 */
export function parseEvalSet(text: string): KnowledgeEvalCase[] {
  return text
    .split("\n")
    .map((line) => line.split("|"))
    .filter(
      (parts) =>
        (parts.length === 2 || parts.length === 3) &&
        parts[0]!.trim() &&
        parts[1]!.trim(),
    )
    .map(([question, expected, section]) => ({
      question: question!.trim(),
      expected: expected!
        .split(",")
        .map((e) => e.trim())
        .filter(Boolean),
      ...(section?.trim() ? { section: section.trim() } : {}),
    }));
}

export function formatEvalSet(cases: KnowledgeEvalCase[] | undefined): string {
  return (cases ?? [])
    .map(
      (c) =>
        `${c.question} | ${c.expected.join(", ")}${c.section ? ` | ${c.section}` : ""}`,
    )
    .join("\n");
}

/** `0.8` → `80 %`; nothing measured yet → `not measured`. */
export function recallLabel(recall: number | null | undefined): string {
  return recall === null || recall === undefined
    ? tl("lib.knowledge.notMeasured")
    : `${Math.round(recall * 100)} %`;
}

/** The documents a sync converted with part of their content left out, one sentence each. */
export function truncationsOf(
  summary: Record<string, unknown> | null | undefined,
): string[] {
  const reasons = summary?.truncated_reasons;
  return Array.isArray(reasons) ? reasons.map(String) : [];
}

/** What a sync did, in words: `2 added · 1 deleted`; nothing to say → `no change`. */
export function syncSummary(
  summary: Record<string, unknown> | null | undefined,
): string {
  if (!summary) return tl("lib.knowledge.sync.never");
  const kinds: [string, MessageKey, MessageKey][] = [
    ["added", "lib.knowledge.sync.added.one", "lib.knowledge.sync.added.many"],
    ["updated", "lib.knowledge.sync.updated", "lib.knowledge.sync.updated"],
    [
      "deleted",
      "lib.knowledge.sync.deleted.one",
      "lib.knowledge.sync.deleted.many",
    ],
    [
      "skipped",
      "lib.knowledge.sync.skipped.one",
      "lib.knowledge.sync.skipped.many",
    ],
    [
      "truncated",
      "lib.knowledge.sync.truncated.one",
      "lib.knowledge.sync.truncated.many",
    ],
  ];
  const parts = kinds
    .filter(([k]) => Number(summary[k] ?? 0) > 0)
    .map(([k, one, many]) => counted(Number(summary[k]), one, many));
  return parts.length ? parts.join(" · ") : tl("lib.knowledge.sync.noChange");
}

/**
 * The page ids in a field: numbers, or Confluence page addresses (`…/pages/<id>/Title`, `…pageId=<id>`),
 * separated by commas, spaces or lines. Order kept, repeats dropped.
 */
export function pageIdsOf(text: string): string[] {
  const found: string[] = [];
  for (const token of text.split(/[\s,;]+/).filter(Boolean)) {
    const id = /^\d+$/.test(token)
      ? token
      : (token.match(/\/pages\/(\d+)/) ?? token.match(/[?&]pageId=(\d+)/))?.[1];
    if (id && !found.includes(id)) found.push(id);
  }
  return found;
}

/** `Accept-Language: fr` lines → `{"Accept-Language": "fr"}`; a line without `:` is ignored, the last of a name wins. */
export function headersOf(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const at = line.indexOf(":");
    if (at <= 0) continue;
    const name = line.slice(0, at).trim();
    if (name) out[name] = line.slice(at + 1).trim();
  }
  return out;
}

/** The names a credential travels under: the API refuses them as plain headers (a connector holds them). */
export const CREDENTIAL_HEADER =
  /auth|cookie|token|key|secret|session|password|signature/i;

/** The configuration a source form sends, by kind. */
export function sourceConfig(
  kind: SourceKind,
  fields: {
    site: string;
    folder: string;
    url: string;
    ref: string;
    paths: string;
    uriPrefix?: string;
    mimeTypes?: string;
    space?: string;
    pageId?: string;
    attachments?: boolean;
    exclude?: string;
    descendants?: boolean;
    pageOnly?: boolean;
    depth?: string;
    maxPages?: string;
    documents?: boolean;
    headers?: string;
    githubApp?: boolean;
  },
): Record<string, unknown> {
  if (kind === "mcp") {
    // An MCP server's resources (ADR 0191): everything it lists, narrowed by a URI prefix and media types.
    const prefix = (fields.uriPrefix ?? "").trim();
    const types = (fields.mimeTypes ?? "")
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    return {
      ...(prefix ? { uri_prefix: prefix } : {}),
      ...(types.length ? { mime_types: types } : {}),
    };
  }
  if (kind === "confluence") {
    const ids = pageIdsOf(fields.pageId ?? "");
    const pages =
      ids.length === 1
        ? { page_id: ids[0] }
        : ids.length > 1
          ? { page_ids: ids }
          : {};
    // Sub-pages are the default; only "no" is sent, and only when a page was chosen.
    const alone =
      ids.length > 0 && fields.descendants === false
        ? { descendants: false }
        : {};
    return {
      space_key: (fields.space ?? "").trim(),
      ...pages,
      ...alone,
      include_attachments: Boolean(fields.attachments),
    };
  }
  if (kind === "sharepoint") {
    const site = fields.site.trim();
    const key = site.startsWith("b!") ? "drive_id" : "site_id";
    const exclude = (fields.exclude ?? "")
      .split(",")
      .map((p) => p.trim())
      .filter(Boolean);
    return {
      [key]: site,
      ...(fields.folder.trim() ? { folder: fields.folder.trim() } : {}),
      ...(exclude.length ? { exclude } : {}),
    };
  }
  if (kind === "web") {
    const exclude = (fields.exclude ?? "")
      .split(",")
      .map((p) => p.trim())
      .filter(Boolean);
    // "This page only" is a crawl of depth 0 and one page; otherwise the depth and cap the form shows.
    const bounded = (
      raw: string | undefined,
      fallback: number,
      low: number,
      high: number,
    ) => {
      const n = Number.parseInt((raw ?? "").trim(), 10);
      return Number.isFinite(n) ? Math.max(low, Math.min(high, n)) : fallback;
    };
    const pageOnly = Boolean(fields.pageOnly);
    return {
      url: fields.url.trim(),
      max_depth: pageOnly ? 0 : bounded(fields.depth, 2, 0, 5),
      max_pages: pageOnly ? 1 : bounded(fields.maxPages, 50, 1, 500),
      ...(exclude.length ? { exclude } : {}),
      ...(fields.documents ? { include_documents: true } : {}),
      ...(Object.keys(headersOf(fields.headers ?? "")).length
        ? { headers: headersOf(fields.headers ?? "") }
        : {}),
    };
  }
  return {
    url: fields.url.trim(),
    ref: fields.ref.trim() || "main",
    paths: fields.paths
      .split(",")
      .map((p) => p.trim())
      .filter(Boolean),
    ...(fields.githubApp ? { github_app: true } : {}),
  };
}

/** True for an https github.com repository address: the only one the GitHub App can read. */
export function isGithubUrl(url: string): boolean {
  try {
    const u = new URL(url.trim());
    return u.protocol === "https:" && u.hostname.toLowerCase() === "github.com";
  } catch {
    return false;
  }
}

/** The App is offered for a git source on github.com, to an organisation administrator, and not behind a connector. */
export function githubAppOffered(
  kind: string,
  url: string,
  admin: boolean,
  connector?: string | null,
): boolean {
  return admin && !connector && kind === "git" && isGithubUrl(url);
}

/** The GitHub App checkbox's label and help, in English: `githubAppLabel()` and `githubAppHelp()` follow the locale. */
export const GITHUB_APP_LABEL = "Read through the GitHub App";
export const GITHUB_APP_HELP =
  "The App reads with a one-hour, read-only token, and only repositories of an installation this organisation claimed (Settings, Connections).";

/** `GITHUB_APP_LABEL` in the rendered locale. */
export function githubAppLabel(): string {
  return tl("lib.knowledge.githubAppLabel");
}

/** `GITHUB_APP_HELP` in the rendered locale. */
export function githubAppHelp(): string {
  return tl("lib.knowledge.githubAppHelp");
}

const FAILURES: Record<string, MessageKey> = {
  too_large: "lib.knowledge.failure.tooLarge",
  over_budget: "lib.knowledge.failure.overBudget",
  no_document: "lib.knowledge.failure.noDocument",
  model_refused: "lib.knowledge.failure.modelRefused",
  nothing_cited: "lib.knowledge.failure.nothingCited",
  gateway: "lib.knowledge.failure.gateway",
  cancelled: "lib.knowledge.failure.cancelled",
};

/** Why a distillation failed, in words, from its code; `undefined` for a code the console does not know. */
function failureOf(code: unknown): string | undefined {
  const key = FAILURES[String(code ?? "")];
  return key ? tl(key) : undefined;
}

/** ` · $0.92 spent`, or nothing when nothing was spent. */
function spentSuffix(spent: number): string {
  return spent > 0
    ? tl("lib.knowledge.spent", { amount: spent.toFixed(2) })
    : "";
}

/** "map 3/8 - $0.92 spent": where a running distillation is. */
export function distillationProgress(d: Record<string, unknown>): string {
  const total = Number(d.parts_total ?? 0);
  const phase = String(d.phase ?? "plan");
  const where =
    phase === "map" && total
      ? `map ${Number(d.parts_done ?? 0)}/${total}`
      : phase;
  return `${where}${spentSuffix(Number(d.spent_usd ?? 0))}`;
}

/** The last distillation, in words, and the skill version it waits on. */
export function distillationLabel(
  d: Record<string, unknown> | null | undefined,
): string {
  if (!d) return tl("lib.knowledge.distillation.none");
  if (d.status === "running") {
    const progress =
      d.phase && d.phase !== "plan" ? ` ${distillationProgress(d)}` : "";
    return tl("lib.knowledge.distillation.running", { progress });
  }
  if (d.status === "failed") {
    const why = failureOf(d.code);
    const detail = String(d.error ?? "");
    return tl("lib.knowledge.distillation.failed", {
      why: why ? `${why} (${detail})` : detail,
      spent: spentSuffix(Number(d.spent_usd ?? 0)),
    });
  }
  if (d.status === "stopped") {
    const by = d.stopped_by
      ? tl("lib.knowledge.distillation.stoppedBy", {
          who: String(d.stopped_by),
        })
      : "";
    return tl("lib.knowledge.distillation.stopped", {
      by,
      spent: spentSuffix(Number(d.spent_usd ?? 0)),
    });
  }
  const dropped = Array.isArray(d.dropped) ? d.dropped.length : 0;
  const conflicts = Number(d.conflicts ?? 0);
  return tl("lib.knowledge.distillation.waiting", {
    skill: String(d.skill),
    version: String(d.version),
    principles: String(d.principles),
    dropped: dropped
      ? counted(
          dropped,
          "lib.knowledge.distillation.dropped.one",
          "lib.knowledge.distillation.dropped.many",
        )
      : "",
    disagree: conflicts
      ? counted(
          conflicts,
          "lib.knowledge.distillation.disagree.one",
          "lib.knowledge.distillation.disagree.many",
        )
      : "",
  });
}

const WEEKDAYS = [
  "Sunday",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
];
/**
 * The days of a weekly refresh, in the console's order (Monday first); cron numbers them from Sunday = 0.
 * `short` is English: `weekdayShort(day)` follows the locale.
 */
export const WEEK: { day: number; short: string }[] = [1, 2, 3, 4, 5, 6, 0].map(
  (day) => ({ day, short: WEEKDAYS[day]!.slice(0, 3) }),
);

const DAY_NAMES: MessageKey[] = [
  "lib.knowledge.day.0",
  "lib.knowledge.day.1",
  "lib.knowledge.day.2",
  "lib.knowledge.day.3",
  "lib.knowledge.day.4",
  "lib.knowledge.day.5",
  "lib.knowledge.day.6",
];
const DAY_SHORT: MessageKey[] = [
  "lib.knowledge.dayShort.0",
  "lib.knowledge.dayShort.1",
  "lib.knowledge.dayShort.2",
  "lib.knowledge.dayShort.3",
  "lib.knowledge.dayShort.4",
  "lib.knowledge.dayShort.5",
  "lib.knowledge.dayShort.6",
];

/** A weekday's name, by its cron number (Sunday = 0), in the rendered locale. */
export function weekdayName(day: number): string {
  return tl(DAY_NAMES[day] ?? DAY_NAMES[1]!);
}

/** A weekday's short name (`Mon`), by its cron number, in the rendered locale: what `WEEK`'s `short` says in English. */
export function weekdayShort(day: number): string {
  return tl(DAY_SHORT[day] ?? DAY_SHORT[1]!);
}

const pad = (n: number) => String(n).padStart(2, "0");

/** A cron the console offers as a choice, read back from its five fields; anything else stays a cron. */
function presetOf(
  cron: string,
): Pick<RefreshDraft, "mode" | "time" | "days" | "dayOfMonth"> | null {
  const match = cron.trim().split(/\s+/);
  if (match.length !== 5) return null;
  const [minute, hour, dom, month, dow] = match as [
    string,
    string,
    string,
    string,
    string,
  ];
  if (!/^\d{1,2}$/.test(minute) || !/^\d{1,2}$/.test(hour) || month !== "*")
    return null;
  const m = Number(minute);
  const h = Number(hour);
  if (m > 59 || h > 23) return null;
  const time = `${pad(h)}:${pad(m)}`;
  const base = { time, days: [1], dayOfMonth: "1" };
  if (dom === "*" && dow === "*") return { ...base, mode: "daily" };
  if (dom === "*" && dow === "1-5") return { ...base, mode: "weekdays" };
  if (dom === "*" && /^[0-6](,[0-6])*$/.test(dow))
    return {
      ...base,
      mode: "weekly",
      days: [...new Set(dow.split(",").map(Number))],
    };
  if (
    /^\d{1,2}$/.test(dom) &&
    Number(dom) >= 1 &&
    Number(dom) <= 28 &&
    dow === "*"
  )
    return { ...base, mode: "monthly", dayOfMonth: dom };
  return null;
}

/** `every 2 hours`, `every day at 06:00`, `every Monday and Thursday at 18:30`: a refresh, said in words. */
export function describeRefresh(draft: RefreshDraft): string {
  const at = tl("lib.knowledge.refresh.at", { time: draft.time || "00:00" });
  switch (draft.mode) {
    case "manual":
      return tl("lib.knowledge.refresh.manual");
    case "minutes":
      return tl("lib.knowledge.refresh.everyMinutes", {
        n: Number(draft.interval) || 60,
      });
    case "hours": {
      const n = Number(draft.hours) || 1;
      return n === 1
        ? tl("lib.knowledge.refresh.everyHour")
        : tl("lib.knowledge.refresh.everyHours", { n });
    }
    case "daily":
      return tl("lib.knowledge.refresh.everyDay", { at });
    case "weekdays":
      return tl("lib.knowledge.refresh.everyWeekday", { at });
    case "weekly": {
      const names = WEEK.filter((w) => draft.days.includes(w.day)).map((w) =>
        weekdayName(w.day),
      );
      const list =
        names.length > 1
          ? tl("lib.knowledge.refresh.and", {
              head: names.slice(0, -1).join(", "),
              last: names.at(-1)!,
            })
          : (names[0] ?? weekdayName(1));
      return tl("lib.knowledge.refresh.everyDays", { days: list, at });
    }
    case "monthly":
      return tl("lib.knowledge.refresh.monthly", {
        day: Number(draft.dayOfMonth) || 1,
        at,
      });
    default:
      return tl("lib.knowledge.refresh.cron", {
        cron: draft.cron.trim() || "…",
      });
  }
}

/** How a source refreshes, in words: `every hour`, `every weekday … at 06:00 (Europe/Paris)`, `cron …` or `manual`. */
export function refreshLabel(
  source: Pick<
    KnowledgeSource,
    "refresh_mode" | "refresh_cron" | "refresh_timezone" | "interval_minutes"
  >,
): string {
  if (source.refresh_mode === "manual")
    return tl("lib.knowledge.refresh.manualShort");
  if (source.refresh_mode === "cron") {
    const zone = source.refresh_timezone ?? "UTC";
    const preset = presetOf(source.refresh_cron ?? "");
    return preset
      ? `${describeRefresh({ ...draftOf(), ...preset })} (${zone})`
      : `cron ${source.refresh_cron} (${zone})`;
  }
  return intervalLabel(source.interval_minutes);
}

/** An interval in words: `every 15 minutes`, `every hour`, `every 6 hours`, `every day`, `every 2 days`. */
export function intervalLabel(minutes: number | null | undefined): string {
  const m = Number(minutes) || 60;
  const day = 24 * 60;
  if (m % day === 0)
    return m === day
      ? tl("lib.knowledge.refresh.everyDay", { at: "" })
      : tl("lib.knowledge.refresh.everyNDays", { n: m / day });
  if (m % 60 === 0)
    return m === 60
      ? tl("lib.knowledge.refresh.everyHour")
      : tl("lib.knowledge.refresh.everyHours", { n: m / 60 });
  return tl("lib.knowledge.refresh.everyMinutes", { n: m });
}

/** When it syncs next (an estimate: the worker may be down): `next in 23 minutes`; manual → `—`. */
export function nextSyncLabel(
  source: Pick<KnowledgeSource, "refresh_mode" | "next_sync_at">,
): string {
  if (source.refresh_mode === "manual") return "—";
  return source.next_sync_at
    ? tl("lib.knowledge.nextSync", { when: relative(source.next_sync_at) })
    : tl("lib.knowledge.dueNow");
}

/**
 * The refresh as the console edits it: a choice a person reads (every N hours, every weekday at 06:00…)
 * that the API stores as one of its three modes — an interval, a cron in a time zone, or manual.
 */
export type RefreshDraft = {
  mode:
    | "minutes"
    | "hours"
    | "daily"
    | "weekdays"
    | "weekly"
    | "monthly"
    | "cron"
    | "manual";
  /** `minutes`: every N minutes, at least 5. */
  interval: string;
  /** `hours`: every N hours. */
  hours: string;
  /** `daily`, `weekdays`, `weekly`, `monthly`: the time of day, `HH:MM`. */
  time: string;
  /** `weekly`: the days, cron numbers (Sunday = 0). */
  days: number[];
  /** `monthly`: the day of the month, 1 to 28 (every month has it). */
  dayOfMonth: string;
  /** `cron`: five fields, as typed. */
  cron: string;
  timezone: string;
};

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

/** Whether a mode is a time of day, read in a time zone (the cron-backed choices). */
export function inTimezone(mode: RefreshDraft["mode"]): boolean {
  return mode !== "minutes" && mode !== "hours" && mode !== "manual";
}

export function draftOf(source?: Partial<KnowledgeSource>): RefreshDraft {
  const minutes = source?.interval_minutes ?? 60;
  const draft: RefreshDraft = {
    mode: minutes % 60 === 0 ? "hours" : "minutes",
    interval: String(minutes),
    hours: String(minutes % 60 === 0 ? minutes / 60 : 1),
    time: "06:00",
    days: [1],
    dayOfMonth: "1",
    cron: source?.refresh_cron ?? "",
    timezone:
      source?.refresh_timezone && source.refresh_timezone !== "UTC"
        ? source.refresh_timezone
        : browserTimezone(),
  };
  if (source?.refresh_mode === "manual") return { ...draft, mode: "manual" };
  if (source?.refresh_mode === "cron") {
    const preset = presetOf(source.refresh_cron ?? "");
    return { ...draft, ...(preset ?? { mode: "cron" }) };
  }
  return draft;
}

export type RefreshBody = {
  refresh_mode: "interval" | "cron" | "manual";
  interval_minutes?: number;
  refresh_cron?: string;
  refresh_timezone?: string;
};

/** The five cron fields of a choice made by time of day. */
function cronOf(draft: RefreshDraft): string {
  const [h, m] = (draft.time || "00:00")
    .split(":")
    .map((part) => Number.parseInt(part, 10));
  const minute = Number.isFinite(m) ? m : 0;
  const hour = Number.isFinite(h) ? h : 0;
  if (draft.mode === "daily") return `${minute} ${hour} * * *`;
  if (draft.mode === "weekdays") return `${minute} ${hour} * * 1-5`;
  if (draft.mode === "weekly") {
    const days = [...new Set(draft.days)].sort((a, b) => a - b);
    return `${minute} ${hour} * * ${days.length ? days.join(",") : "1"}`;
  }
  if (draft.mode === "monthly")
    return `${minute} ${hour} ${Math.max(1, Math.min(28, Number(draft.dayOfMonth) || 1))} * *`;
  return draft.cron.trim();
}

/** The body of a create or a patch: only the fields the mode uses. */
export function refreshBody(draft: RefreshDraft): RefreshBody {
  if (draft.mode === "manual") return { refresh_mode: "manual" };
  if (draft.mode === "minutes")
    return {
      refresh_mode: "interval",
      interval_minutes: Number(draft.interval) || 60,
    };
  if (draft.mode === "hours")
    return {
      refresh_mode: "interval",
      interval_minutes: (Number(draft.hours) || 1) * 60,
    };
  return {
    refresh_mode: "cron",
    refresh_cron: cronOf(draft),
    refresh_timezone: draft.timezone,
  };
}

const EVERYTHING: KnowledgePermissions = {
  edit: true,
  distill: true,
  share: true,
  archive: true,
  widen: true,
  hide_from_ask: true,
};

/**
 * What the caller may do with a base, as the server said (`can`, S42-11). A response without it
 * (an older API) allows everything: the console never hides a gesture on a guess, and the server
 * refuses what the caller may not do anyway.
 */
export function permissionsOf(
  base: Pick<KnowledgeBase, "can">,
): KnowledgePermissions {
  return base.can ?? EVERYTHING;
}

/** Who may read the base, in words: the reach, and whether people need a grant. */
export function accessLabel(
  base: Pick<KnowledgeBase, "restricted" | "scope" | "projects" | "groups">,
): string {
  return base.restricted
    ? tl("lib.knowledge.access.restricted")
    : tl("lib.knowledge.access.readableBy", { scope: scopeLabel(base) });
}

export const GRANT_ROLES: KnowledgeGrant["role"][] = [
  "viewer",
  "editor",
  "owner",
];

/** What a role lets one do, for the role select's hint. */
export function roleHint(
  role: KnowledgeGrant["role"] | string | null | undefined,
): string {
  if (role === "owner") return tl("lib.knowledge.role.owner");
  if (role === "editor") return tl("lib.knowledge.role.editor");
  if (role === "viewer") return tl("lib.knowledge.role.viewer");
  return tl("lib.knowledge.role.reach");
}

/** A grant's name on screen: the server's display, else its subject. */
export function grantName(
  grant: Pick<KnowledgeGrant, "subject" | "display" | "subject_type">,
): string {
  return grant.display || grant.subject;
}

/** The key of a grant in a list: one per (type, subject). */
export const grantKey = (
  g: Pick<KnowledgeGrant, "subject_type" | "subject">,
): string => `${g.subject_type}:${g.subject}`;

/** The grants as the PUT sends them: only what the server reads. */
export function grantsBody(grants: KnowledgeGrant[]): KnowledgeGrant[] {
  return grants.map((g) => ({
    subject_type: g.subject_type,
    subject: g.subject,
    role: g.role,
  }));
}

/** One finished run of the history, in words: `failed (the model gateway failed) \u00b7 $1.20 \u00b7 by a@b.c`. */
export function runLabel(run: Record<string, unknown>): string {
  const status = String(run.status ?? "");
  const why = failureOf(run.code);
  const spent = Number(run.spent_usd ?? 0);
  const parts = Number(run.parts_total ?? 0)
    ? tl("lib.knowledge.run.parts", {
        done: Number(run.parts_done ?? 0),
        total: Number(run.parts_total),
      })
    : "";
  const by = run.requested_by
    ? tl("lib.knowledge.run.by", { who: String(run.requested_by) })
    : "";
  return `${status}${why && status !== "pending_review" ? ` (${why})` : ""}${parts} \u00b7 $${spent.toFixed(2)}${by}`;
}

// ───────────────────────────── what the base's page says first ─────────────────────────────

/** The tones the page speaks in: those of the console's `Badge` (`components/ui`). */
export type HealthTone = "ok" | "running" | "danger" | "neutral" | "warn";

/** Whether the base can be used now, in one state the page shows first, with its next action. */
export type BaseHealth = {
  state: "ready" | "converting" | "attention" | "empty" | "archived";
  tone: HealthTone;
  title: string;
  detail: string;
  /** Converting: the documents ready out of all of them, for a progress bar. */
  progress?: { done: number; total: number };
};

/** `1 document`, `3 documents`: the same word in English and French, whose singular also says zero in French. */
const documents = (n: number) =>
  `${n} ${n === 1 || (n === 0 && renderedLocale() === "fr") ? "document" : "documents"}`;

/**
 * One state for the whole base, worst first: archived, then something to fix (a failed document,
 * a source whose sync failed), then work still running (a conversion, a sync), then empty, then
 * ready. What is ready is served even while the rest converts or failed, and the sentence says so.
 */
export function baseHealth(
  base: Pick<
    KnowledgeBase,
    "status" | "documents_by_status" | "sources" | "serving_mode"
  > &
    Partial<
      Pick<
        KnowledgeBase,
        | "index_backend"
        | "index"
        | "sources_failing"
        | "sources_overdue"
        | "conflicts_open"
      >
    >,
): BaseHealth {
  const counts = base.documents_by_status ?? {};
  const ready = counts.ready ?? 0;
  const failed = counts.failed ?? 0;
  // Converted, but the search index refused them (#3370): not searchable, so not ready.
  const unindexed = counts.index_failed ?? 0;
  const embeddingRefusal =
    base.serving_mode === "index" ? base.index?.embedding_refusal : null;
  const busy = (counts.pending ?? 0) + (counts.converting ?? 0);
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  const sources = base.sources ?? [];
  const broken = sources.filter(
    (s) => s.status === "failed" || Boolean(s.last_error),
  );
  // A listing carries no source, only how many failed (S88-22): the state is the same, without the names.
  const brokenCount = base.sources
    ? broken.length
    : (base.sources_failing ?? 0);
  const overdue = base.sources_overdue ?? 0;
  const syncing = sources.filter((s) => s.status === "syncing");
  const served = ready
    ? counted(
        ready,
        "lib.knowledge.health.served.one",
        "lib.knowledge.health.served.many",
      )
    : tl("lib.knowledge.health.servedNone");
  if (base.status !== "active") {
    return {
      state: "archived",
      tone: "neutral",
      title: tl("lib.knowledge.health.archivedTitle"),
      detail: tl("lib.knowledge.health.archivedDetail"),
    };
  }
  if (base.index_backend === "external") {
    // No document is held here: what is told is what the index says, or why it cannot say.
    const error = externalStatsOf(base)?.error;
    if (error) {
      return {
        state: "attention",
        tone: "danger",
        title: tl("lib.knowledge.health.externalDownTitle"),
        detail: error,
      };
    }
    return {
      state: "ready",
      tone: "ok",
      title: tl("lib.knowledge.health.externalTitle"),
      detail: tl("lib.knowledge.health.externalDetail"),
    };
  }
  if (failed || unindexed || brokenCount || overdue || embeddingRefusal) {
    const what = [
      embeddingRefusal
        ? tl("lib.knowledge.health.embeddingRefused", {
            reason: embeddingRefusal,
          })
        : "",
      unindexed
        ? counted(
            unindexed,
            "lib.knowledge.health.unindexedDocs.one",
            "lib.knowledge.health.unindexedDocs.many",
          )
        : "",
      failed
        ? counted(
            failed,
            "lib.knowledge.health.failedDocs.one",
            "lib.knowledge.health.failedDocs.many",
          )
        : "",
      broken.length
        ? counted(
            broken.length,
            "lib.knowledge.health.brokenSources.one",
            "lib.knowledge.health.brokenSources.many",
            {
              names: broken.map((s) => s.name).join(", "),
            },
          )
        : brokenCount
          ? counted(
              brokenCount,
              "lib.knowledge.health.short.sourcesFailing.one",
              "lib.knowledge.health.short.sourcesFailing.many",
            )
          : "",
      overdue
        ? counted(
            overdue,
            "lib.knowledge.health.overdueSources.one",
            "lib.knowledge.health.overdueSources.many",
          )
        : "",
    ].filter(Boolean);
    return {
      state: "attention",
      tone: "danger",
      title: tl("lib.knowledge.health.attentionTitle"),
      detail: tl("lib.knowledge.health.attentionDetail", {
        what: what.join(" · "),
        served,
      }),
    };
  }
  if (busy || syncing.length) {
    const doing = busy
      ? tl("lib.knowledge.health.converting", { ready, total })
      : tl("lib.knowledge.health.syncing", {
          names: syncing.map((s) => s.name).join(", "),
        });
    return {
      state: "converting",
      tone: "running",
      title: doing,
      detail: tl("lib.knowledge.health.convertingDetail", { served }),
      ...(busy ? { progress: { done: ready, total } } : {}),
    };
  }
  if (!total) {
    return {
      state: "empty",
      tone: "neutral",
      title: tl("lib.knowledge.health.emptyTitle"),
      detail: tl("lib.knowledge.health.emptyDetail"),
    };
  }
  const disputed = base.conflicts_open ?? 0;
  if (disputed) {
    // Served and searched, but two passages cannot both hold: a person decides (ADR 0346 §7).
    return {
      state: "attention",
      tone: "warn",
      title: tl("lib.knowledge.health.disputedTitle"),
      detail: tl("lib.knowledge.health.attentionDetail", {
        what: counted(
          disputed,
          "lib.knowledge.health.disputed.one",
          "lib.knowledge.health.disputed.many",
        ),
        served,
      }),
    };
  }
  const how = tl(
    base.serving_mode === "index"
      ? "lib.knowledge.health.howIndex"
      : "lib.knowledge.health.howFiles",
  );
  return {
    state: "ready",
    tone: "ok",
    title: tl("lib.knowledge.health.readyTitle"),
    detail: counted(
      ready,
      "lib.knowledge.health.readyDetail.one",
      "lib.knowledge.health.readyDetail.many",
      { how },
    ),
  };
}

/**
 * Who reads the base, said precisely (`knowledge/access.py`, `_reaches`): the reach needs an
 * organisation role, a project's members read a project base, a group base needs both the group and
 * an organisation role; `restricted` withdraws the reach and leaves only the grants. An
 * organisation administrator reads every base.
 */
export function readersLabel(
  base: Pick<KnowledgeBase, "restricted" | "scope" | "projects" | "groups">,
): {
  open: boolean;
  text: string;
} {
  if (base.restricted) {
    return { open: false, text: tl("lib.knowledge.readers.restricted") };
  }
  if (base.scope === "projects") {
    const projects = base.projects ?? [];
    return {
      open: true,
      text: tl(
        projects.length === 1
          ? "lib.knowledge.readers.projects.one"
          : "lib.knowledge.readers.projects.many",
        {
          projects: projects.join(", "),
        },
      ),
    };
  }
  if (base.scope === "groups") {
    const groups = base.groups ?? [];
    return {
      open: true,
      text: tl(
        groups.length === 1
          ? "lib.knowledge.readers.groups.one"
          : "lib.knowledge.readers.groups.many",
        {
          groups: groups.join(", "),
        },
      ),
    };
  }
  return { open: true, text: tl("lib.knowledge.readers.org") };
}

/** Which runs may be served the base: those of the projects its scope names, and never a group's. */
export function servedRunsLabel(
  base: Pick<KnowledgeBase, "scope" | "projects" | "restricted">,
): string {
  const projects = base.projects ?? [];
  const who =
    base.scope === "groups"
      ? tl("lib.knowledge.servedRuns.groups")
      : base.scope === "projects"
        ? tl(
            projects.length === 1
              ? "lib.knowledge.servedRuns.projects.one"
              : "lib.knowledge.servedRuns.projects.many",
            {
              projects: projects.join(", "),
            },
          )
        : tl("lib.knowledge.servedRuns.org");
  return base.restricted && base.scope !== "groups"
    ? tl("lib.knowledge.servedRuns.restricted", { who })
    : who;
}

/** What a serving mode does, said as a choice and never as a limit. English: `servingMode(mode)` follows the locale. */
export const SERVING_MODES: Record<
  "files" | "index",
  { label: string; text: string }
> = {
  files: {
    label: "Files",
    text: "The documents are copied into the run's workspace and the agent reads them whole. Suits a small corpus, below about 200k tokens: a larger one would crowd the agent's context.",
  },
  index: {
    label: "Index",
    text: "The documents are cut into passages and searched — full text plus embeddings (hybrid) where the deployment has them — and the agent cites the passages it used. No size ceiling: the right choice for a large corpus.",
  },
};

/** `SERVING_MODES[mode]` in the rendered locale. */
export function servingMode(mode: "files" | "index"): {
  label: string;
  text: string;
} {
  // "Index" is the same word in English and French.
  return mode === "index"
    ? {
        label: SERVING_MODES.index.label,
        text: tl("lib.knowledge.serving.index.text"),
      }
    : {
        label: tl("lib.knowledge.serving.files.label"),
        text: tl("lib.knowledge.serving.files.text"),
      };
}

/** The index in one line: `14 documents in 230 passages · hybrid search`. */
export function indexLine(index: KnowledgeBase["index"]): string {
  if (!index) return tl("lib.knowledge.index.none");
  const how =
    index.mode === "hybrid"
      ? tl("lib.knowledge.index.hybrid")
      : index.mode === "full-text"
        ? tl("lib.knowledge.index.fullText")
        : index.mode === "external"
          ? tl("lib.knowledge.index.external")
          : (index.mode ?? tl("lib.knowledge.index.search"));
  return tl("lib.knowledge.index.line", {
    documents: documents(index.documents ?? 0),
    passages: counted(
      index.chunks ?? 0,
      "lib.knowledge.passages.one",
      "lib.knowledge.passages.many",
    ),
    how,
  });
}

/** A document's status, said in words and in a tone. English: `documentStatus(status)` follows the locale. */
export const DOCUMENT_STATUS: Record<
  string,
  { label: string; tone: HealthTone }
> = {
  ready: { label: "Ready", tone: "ok" },
  pending: { label: "Waiting", tone: "running" },
  converting: { label: "Converting", tone: "running" },
  failed: { label: "Failed", tone: "danger" },
  index_failed: { label: "Not indexed", tone: "danger" },
};

const DOCUMENT_STATUS_KEYS: Record<string, MessageKey> = {
  ready: "lib.knowledge.document.ready",
  pending: "lib.knowledge.document.pending",
  converting: "lib.knowledge.document.converting",
  failed: "lib.knowledge.document.failed",
  index_failed: "lib.knowledge.document.indexFailed",
};

/** `DOCUMENT_STATUS[status]` in the rendered locale; `undefined` for a status the console does not know. */
export function documentStatus(
  status: string,
): { label: string; tone: HealthTone } | undefined {
  const known = DOCUMENT_STATUS[status];
  const key = DOCUMENT_STATUS_KEYS[status];
  return known && key ? { label: tl(key), tone: known.tone } : undefined;
}

/** A source's state: up to date, syncing, failed, or never synced. */
export function sourceState(
  source: Pick<KnowledgeSource, "status" | "last_error" | "last_synced_at">,
): {
  label: string;
  tone: HealthTone;
} {
  if (source.status === "syncing")
    return { label: tl("lib.knowledge.source.syncing"), tone: "running" };
  if (source.status === "failed" || source.last_error)
    return { label: tl("lib.knowledge.source.failed"), tone: "danger" };
  if (source.last_synced_at)
    return { label: tl("lib.knowledge.source.upToDate"), tone: "ok" };
  return { label: tl("lib.knowledge.source.never"), tone: "neutral" };
}

export type SourceKind = "sharepoint" | "confluence" | "web" | "git" | "mcp";
/** The kinds that cannot sync without a connector: `documents/<kind>`, or an `mcp` one for `mcp`. */
export const CONNECTED_KINDS: SourceKind[] = [
  "sharepoint",
  "confluence",
  "mcp",
];

/** The connector kind a source kind is served by (ADR 0191: an `mcp` source reads an `mcp` connector). */
export function connectorKindOf(kind: SourceKind): "documents" | "mcp" {
  return kind === "mcp" ? "mcp" : "documents";
}

/** Whether `connector` can serve a source of `kind`: the API's `SOURCE_CONNECTOR_TYPES`, kept in step. */
export function servesSource(
  kind: SourceKind,
  connector: Pick<OrgConnector, "kind" | "type">,
): boolean {
  if (kind === "mcp")
    return (
      connector.kind === "mcp" &&
      (connector.type === "mcp" || connector.type === "mcp-gateway")
    );
  return connector.kind === "documents" && connector.type === kind;
}

/**
 * The kind the "add a source" form opens on: the first connected kind the organisation has a
 * connector for, else a web site (which needs none). Never a kind that could not be saved.
 */
export function firstUsableKind(
  connectors: Pick<OrgConnector, "kind" | "type">[] | undefined,
): SourceKind {
  const has = (kind: SourceKind) =>
    (connectors ?? []).some((c) => servesSource(kind, c));
  // Not `mcp`: an organisation declares MCP servers for its runs, and a run's server is no reason to
  // open the form on reading one's resources.
  return CONNECTED_KINDS.filter((k) => k !== "mcp").find(has) ?? "web";
}

/**
 * What a document's own Open Knowledge Format header says of its lifecycle (ADR 0174), as a badge:
 * withdrawn (served to no run, no conversation, no search), a draft, or past its `stale_after`. `null`
 * when there is nothing to say: no header, or a current stable document.
 */
export function okfBadge(
  doc: Pick<KnowledgeDocument, "okf">,
): { label: string; tone: HealthTone; title: string } | null {
  const okf = doc.okf;
  if (!okf) return null;
  if (okf.status === "deprecated")
    return {
      label: tl("lib.knowledge.okf.withdrawn"),
      tone: "neutral",
      title: tl("lib.knowledge.okf.withdrawnTitle"),
    };
  if (okf.stale)
    return {
      label: tl("lib.knowledge.okf.stale"),
      tone: "warn",
      title: tl("lib.knowledge.okf.staleTitle", {
        after: okf.stale_after ?? "?",
      }),
    };
  if (okf.status === "draft")
    return {
      label: tl("lib.knowledge.okf.draft"),
      tone: "neutral",
      title: tl("lib.knowledge.okf.draftTitle"),
    };
  return null;
}

/** A base that is a window on an index the organisation runs (ADR 0291): it holds no document. */
export function isExternal(
  base: Pick<KnowledgeBase, "index_backend"> | undefined,
): boolean {
  return base?.index_backend === "external";
}

/**
 * What an external index says it holds, as the base's own page reads it. The contract's `index` block names
 * `restricted_documents`, `last_ingest_at` and `error` for an external base (`error` is the reason when the
 * index is misconfigured or not answering, never a zero).
 */
export type ExternalStats = {
  documents: number;
  sections: number;
  restricted_documents: number | null;
  last_ingest_at: string | null;
  error: string | null;
};

export function externalStatsOf(
  base: Partial<Pick<KnowledgeBase, "index">>,
): ExternalStats | null {
  const index = base.index;
  if (!index) return null;
  return {
    documents: index.documents ?? 0,
    sections: index.chunks ?? 0,
    restricted_documents: index.restricted_documents ?? null,
    last_ingest_at: index.last_ingest_at ?? null,
    error: index.error ? String(index.error) : null,
  };
}

/** The search languages of a built-in base (`KnowledgeBase.language`), `simple` first: the default. */
export const SEARCH_LANGUAGES = [
  "simple",
  "french",
  "english",
  "german",
  "spanish",
  "italian",
  "dutch",
  "portuguese",
] as const;
export type SearchLanguage = (typeof SEARCH_LANGUAGES)[number];

export function languageLabel(language: SearchLanguage): string {
  return tl(`lib.knowledge.language.${language}`);
}

/** `a, b ,, a` → `["a", "b"]`: a comma list typed in a form, trimmed and without repeats. */
export function splitList(text: string): string[] {
  return [
    ...new Set(
      text
        .split(",")
        .map((part) => part.trim())
        .filter(Boolean),
    ),
  ];
}

/** What a person typed to point a base at an index. */
export type IndexFields = {
  connector: string;
  project: string;
  sources: string;
  containers: string;
  everyone: string;
};

export const NO_INDEX_FIELDS: IndexFields = {
  connector: "",
  project: "",
  sources: "",
  containers: "",
  everyone: "",
};

/** The fields as the API takes them: only what was filled is sent (an empty list or principal is "none"). */
export function indexConfigOf(
  fields: IndexFields,
): NonNullable<KnowledgeBase["index_config"]> {
  return {
    project: fields.project.trim(),
    sources: splitList(fields.sources),
    containers: splitList(fields.containers),
    everyone_principal: fields.everyone.trim() || null,
  };
}

/** The form's fields from a base already pointed at an index. */
export function indexFieldsOf(
  base: Pick<KnowledgeBase, "index_connector" | "index_config">,
): IndexFields {
  const config = base.index_config;
  return {
    connector: base.index_connector ?? "",
    project: config?.project ?? "",
    sources: (config?.sources ?? []).join(", "),
    containers: (config?.containers ?? []).join(", "),
    everyone: config?.everyone_principal ?? "",
  };
}

/** A citation's source address, only when it is a web address a click may open (`http:` or `https:`); else `null`. */
export function linkableUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const protocol = new URL(url).protocol;
    return protocol === "https:" || protocol === "http:" ? url.trim() : null;
  } catch {
    return null;
  }
}
