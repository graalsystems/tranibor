// SPDX-License-Identifier: Apache-2.0
"use client";

import { PlaceName } from "@/components/space/place-name";
import { isSpaceSlug } from "@/lib/spaces";
import { ImportedBadge } from "@/components/imported-badge";
import { CircleCheck, ExternalLink } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { Status, propose } from "@/components/actions/status";
import { orgConnectorHref } from "@/lib/connector-link";
import { WatchedAgentsCard } from "@/components/agents/social";
import { MemoryFailuresCard } from "@/components/project-memories";
import { ChangeBrief } from "@/components/change-brief";
import { requestBriefOf } from "@/lib/change-brief";
import { DecisionBar } from "@/components/decision-bar";
import {
  Alert,
  Badge,
  Button,
  Disclosure,
  Dot,
  Empty,
  ErrorNote,
  Eyebrow,
  Heading,
  Input,
  buttonClasses,
  tabClasses,
  type Tone,
} from "@/components/ui";
import {
  requestLabel,
  budgetOwner,
  phraseDeBudget,
  requestSummary,
  useADecider,
  addressedTo,
} from "@/lib/a-decider";
import {
  NEEDS,
  countByNeed,
  filterEntries,
  inboxEntries,
  selectedEntry,
  type InboxEntry,
  type Need,
} from "@/lib/inbox-entries";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { relative } from "@/lib/format";
import { familyLabel, seenIn } from "@/lib/egress";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** How many rows the list renders at a time; "Show more" adds as many. */
const PAGE = 100;

/** The hue of each need: a blocked stage stands out, a budget warns, the rest stays calm. */
const NEED_TONE: Record<Need, Tone> = {
  fix: "danger",
  decide: "info",
  answer: "info",
  do: "neutral",
  acknowledge: "warn",
};

/**
 * The inbox of what waits for a person (S23-02), as one list and one detail (the redesign of 2026-12-02):
 * every ticket stopped on a human request, governed action (ADR 0035), host to open (S39-22) and budget
 * crossed (S29-04) is one entry, classed by what is expected of the person — fix, decide, answer, do,
 * acknowledge — filtered by that and by a search, and shown in full on the right, where it is decided.
 * The tickets are those addressed to the person, as `GET /me/pending` lists them, which is the decision
 * route's own rule (#2399); what waits for someone else is behind an explicit "Addressed to others" tab
 * that offers no decision, since the API would refuse it.
 */
export function InboxView({
  project,
  heading = "h1",
  projectControl,
}: {
  project?: string;
  heading?: "h1" | "h2";
  /** The organisation's inbox puts its project picker in the header. */
  projectControl?: ReactNode;
}) {
  const { org } = useSession();
  const queryClient = useQueryClient();
  const inbox = useADecider(org, project);
  const { t } = useMessages();
  // A developer sees the alert but is not offered the gesture (`can_acknowledge`); should the role
  // change between the read and the click, the API's refusal is shown, not swallowed.
  const [refus, setRefus] = useState<string | null>(null);
  const [audience, setAudience] = useState<"mine" | "others">("mine");
  const [need, setNeed] = useState<Need | "all">("all");
  const [search, setSearch] = useState("");
  // The chosen entry is in the address (`?item=`), so a link or a reload opens the same one.
  const [chosen, setChosen] = useState<{ key: string; index: number } | null>(
    () => {
      if (typeof window === "undefined") return null;
      const key = new URLSearchParams(window.location.search).get("item");
      return key ? { key, index: 0 } : null;
    },
  );
  const [limit, setLimit] = useState(PAGE);
  const list = useRef<HTMLUListElement>(null);
  const detail = useRef<HTMLElement>(null);
  const focusRow = useRef<number | null>(null);
  const busy = useRef(false);

  // The tickets are split by addressee only once `GET /me/pending` is read (or could not be): until then
  // none is listed, rather than every one as someone else's; the rest does not wait for them.
  const ticketsRead = inbox.ticketsReady;
  // A host waits for an administrator: it is the caller's only when they may decide it, as the count says.
  const mine = inboxEntries({
    tickets: ticketsRead ? inbox.tickets : [],
    actions: inbox.actions,
    egress: inbox.canDecideEgress ? inbox.egressRequests : [],
    // Listed only for who may install a server (ADR 0267): `useADecider` reads them for no one else.
    mcp: inbox.mcpRequests,
    budgets: inbox.budgets,
  });
  const others = inboxEntries({
    tickets: ticketsRead ? inbox.othersTickets : [],
    egress: inbox.canDecideEgress ? [] : inbox.egressRequests,
  });
  const pool = audience === "mine" ? mine : others;
  const counts = countByNeed(pool);
  const shown = filterEntries(pool, need, search);
  const selected = selectedEntry(shown, chosen);
  const overdue = mine.filter((entry) => entry.overdue).length;

  // A long list shows a page at a time, and always as far as the chosen entry.
  const at = selected ? shown.indexOf(selected) : -1;
  const visible = shown.slice(0, Math.max(limit, at + 1));
  // The row to focus is focused once rendered: moving past the page renders it first.
  useEffect(() => {
    if (focusRow.current === null) return;
    list.current
      ?.querySelectorAll<HTMLButtonElement>("button[data-entry]")
      [focusRow.current]?.focus();
    focusRow.current = null;
  });

  const choose = (entry: InboxEntry, index: number, focus = false) => {
    setChosen({ key: entry.key, index });
    if (focus) focusRow.current = index;
    const url = new URL(window.location.href);
    url.searchParams.set("item", entry.key);
    window.history.replaceState(null, "", url);
  };
  /**
   * A approves the chosen entry from the list: only what the person may decide in one gesture — an
   * approval or a scope change addressed to them, a host when they are an administrator. A stage to fix
   * is not approved from the keyboard: approving does not unblock it.
   */
  const approve = (entry: InboxEntry): boolean => {
    if (audience !== "mine" || busy.current) return false;
    let call: Promise<unknown> | null = null;
    if (entry.kind === "ticket" && entry.need === "decide")
      call = api.decide(entry.waiting.item.id, { kind: "approve" });
    if (entry.kind === "egress" && inbox.canDecideEgress)
      call = api.approveOrgEgressRequest(
        org,
        entry.rule.id,
        seenIn(entry.rule),
      );
    if (!call) return false;
    busy.current = true;
    setRefus(null);
    call
      .then(() => refresh(entry))
      .catch((error: unknown) =>
        setRefus(error instanceof Error ? error.message : String(error)),
      )
      .finally(() => {
        busy.current = false;
      });
    return true;
  };
  // J and K (or the arrows) move through the list while it has the focus; nothing is bound page-wide,
  // so the Ask field's Ctrl+K and "/" keep theirs.
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.ctrlKey || event.metaKey || event.altKey || shown.length === 0)
      return;
    if (event.key === "a" && selected) {
      if (approve(selected)) event.preventDefault();
      return;
    }
    // R goes to the decision's first field: the reason for sending back, the answer, the task's form.
    if (event.key === "r" && audience === "mine") {
      const field = detail.current?.querySelector<HTMLElement>(
        "input:not([type=hidden]), textarea, select",
      );
      if (field) {
        event.preventDefault();
        field.focus();
      }
      return;
    }
    const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = Math.max(
      0,
      Math.min(shown.length - 1, Math.max(at, 0) + step),
    );
    const target = shown[next];
    if (target) choose(target, next, true);
  };
  const refresh = (entry: InboxEntry) => {
    // The menu counts tickets from `GET /me/pending`, the page lists them from the project's work items.
    if (entry.kind === "ticket")
      void queryClient.invalidateQueries({ queryKey: ["me-pending"] });
    return queryClient.invalidateQueries({
      queryKey:
        entry.kind === "ticket"
          ? ["items", entry.waiting.item.project_slug]
          : [
              {
                egress: "egress",
                mcp: "mcp-requests",
                budget: "budget-alerts",
              }[entry.kind as "egress"] ?? "org-actions",
              org,
            ],
    });
  };
  const resetFilters = () => {
    setNeed("all");
    setSearch("");
  };

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <Eyebrow>{t("inbox.eyebrow")}</Eyebrow>
          <Heading as={heading} size="xl">
            {t("inbox.title")}
          </Heading>
          <p className="text-sm text-ink-muted" data-testid="inbox-summary">
            {t("inbox.waitingForYou", {
              // More waits on the server than is read: the count is a lower bound.
              count: `${mine.length}${inbox.moreActions || inbox.budgetsHaveMore ? "+" : ""}`,
            })}
            {overdue > 0 && (
              <>
                {" · "}
                <span className="font-medium text-danger-text">
                  {t("inbox.overdue", { count: overdue })}
                </span>
              </>
            )}
            {project && (
              <>
                {" · "}
                <Link href="/inbox">{t("inbox.wholeOrg")}</Link>
              </>
            )}
          </p>
        </div>
        {projectControl}
      </header>

      {inbox.erreur && <ErrorNote>{String(inbox.erreur)}</ErrorNote>}
      {inbox.projetsIllisibles.length > 0 && (
        <ErrorNote>
          The tickets of {inbox.projetsIllisibles.join(", ")} could not be read:
          what waits there is not listed.
        </ErrorNote>
      )}
      {inbox.mineError && (
        <ErrorNote>
          What is addressed to you could not be read, so no ticket is offered to
          decide here: {String(inbox.mineError)}
        </ErrorNote>
      )}
      {refus && <ErrorNote>{refus}</ErrorNote>}

      <div className="space-y-3">
        <div
          role="tablist"
          aria-label={t("inbox.tabsLabel")}
          className="flex gap-6 border-b border-line"
        >
          {(
            [
              ["mine", t("inbox.tabMine", { count: mine.length })],
              ["others", t("inbox.tabOthers", { count: others.length })],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`inbox-tab-${id}`}
              aria-selected={audience === id}
              aria-controls="inbox-entries"
              className={tabClasses(audience === id)}
              onClick={() => {
                setAudience(id);
                setChosen(null);
                setLimit(PAGE);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div
            role="group"
            aria-label={t("inbox.needsLabel")}
            className="flex flex-wrap gap-2"
          >
            {(["all", ...NEEDS] as const).map((id) => {
              const count = id === "all" ? pool.length : counts[id];
              // A need with nothing waiting is no filter, unless it is the one chosen.
              if (id !== "all" && count === 0 && need !== id) return null;
              const on = need === id;
              return (
                <button
                  key={id}
                  type="button"
                  aria-pressed={on}
                  data-testid={`need-${id}`}
                  onClick={() => {
                    setNeed(id);
                    setChosen(null);
                    setLimit(PAGE);
                  }}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-pill border px-3 py-1 text-[13px] transition-colors duration-200 pointer-coarse:min-h-11",
                    on
                      ? "border-inverse bg-inverse text-inverse-ink"
                      : "border-line-strong bg-surface text-ink hover:bg-surface-muted",
                  )}
                >
                  {t(`inbox.need.${id}`)}
                  <span className={on ? undefined : "text-ink-muted"}>
                    {count}
                  </span>
                </button>
              );
            })}
          </div>
          <label className="min-w-0 flex-1 basis-56 sm:ml-auto sm:max-w-xs">
            <span className="sr-only">{t("inbox.search")}</span>
            <Input
              type="search"
              value={search}
              placeholder={t("inbox.searchPlaceholder")}
              onChange={(event) => {
                setSearch(event.target.value);
                setChosen(null);
                setLimit(PAGE);
              }}
            />
          </label>
        </div>
      </div>

      <div
        id="inbox-entries"
        role="tabpanel"
        aria-labelledby={`inbox-tab-${audience}`}
      >
        {inbox.minePartial && audience === "mine" && (
          <p className="mb-3 text-xs text-ink-muted" data-testid="mine-partial">
            More waits for you than the inbox reads at once: a ticket of yours
            may be listed under “Addressed to others” until the newer ones are
            decided.
          </p>
        )}
        {inbox.pret && !ticketsRead && pool.length > 0 && (
          <p
            className="mb-3 text-xs text-ink-muted"
            data-testid="tickets-reading"
          >
            {t("inbox.readingTickets")}
          </p>
        )}
        {audience === "others" && (
          <p
            className="mb-3 max-w-3xl text-sm text-ink-muted"
            data-testid="others-note"
          >
            {t("inbox.othersNote")}
          </p>
        )}
        {!inbox.pret || (!ticketsRead && pool.length === 0) ? (
          <p className="text-sm text-ink-muted">{t("inbox.reading")}</p>
        ) : pool.length === 0 ? (
          audience === "mine" ? (
            <Empty title={t("inbox.emptyMineTitle")} icon={CircleCheck} hue={6}>
              {t("inbox.emptyMine")}
            </Empty>
          ) : (
            <Empty
              title={t("inbox.emptyOthersTitle")}
              icon={CircleCheck}
              hue={6}
            >
              {t("inbox.emptyOthers")}
            </Empty>
          )
        ) : (
          <div
            data-testid="inbox"
            className="flex flex-wrap overflow-hidden rounded-md border border-line bg-surface"
          >
            <div className="flex min-w-0 flex-[1_1_18rem] flex-col border-line max-md:border-b md:max-w-md md:border-r">
              {shown.length === 0 ? (
                <div className="space-y-3 p-6 text-center text-sm text-ink-muted">
                  <p className="font-medium text-ink">
                    {t("inbox.noMatchTitle")}
                  </p>
                  <p>{t("inbox.noMatch")}</p>
                  <Button size="sm" onClick={resetFilters}>
                    {t("inbox.showAll")}
                  </Button>
                </div>
              ) : (
                <ul
                  ref={list}
                  aria-label={t("inbox.listLabel")}
                  data-testid="inbox-list"
                  className="divide-y divide-line md:max-h-[70vh] md:overflow-y-auto"
                >
                  {visible.map((entry, index) => (
                    <EntryRow
                      key={entry.key}
                      entry={entry}
                      project={project}
                      current={entry === selected}
                      onChoose={() => choose(entry, index)}
                      onKeyDown={onKeyDown}
                    />
                  ))}
                </ul>
              )}
              {visible.length < shown.length && (
                <div className="border-t border-line p-3">
                  <Button
                    size="sm"
                    onClick={() => setLimit(visible.length + PAGE)}
                  >
                    {t("inbox.showMore", {
                      count: Math.min(PAGE, shown.length - visible.length),
                    })}
                  </Button>
                </div>
              )}
              {inbox.budgetsHaveMore &&
                audience === "mine" &&
                (need === "all" || need === "acknowledge") && (
                  <div className="border-t border-line p-3">
                    <Button
                      size="sm"
                      disabled={inbox.loadingMoreBudgets}
                      onClick={inbox.loadMoreBudgets}
                    >
                      {inbox.loadingMoreBudgets
                        ? t("inbox.reading")
                        : t("inbox.moreBudgets")}
                    </Button>
                  </div>
                )}
              {shown.length > 1 && (
                <p className="mt-auto border-t border-line px-4 py-2 text-xs text-ink-muted max-md:hidden">
                  {t(audience === "mine" ? "inbox.keysDecide" : "inbox.keys")}
                </p>
              )}
            </div>
            <section
              aria-label={t("inbox.detailLabel")}
              ref={detail}
              data-testid="inbox-detail"
              className="min-w-0 flex-[999_1_28rem] p-5 md:p-6"
            >
              {selected && (
                <EntryDetail
                  key={selected.key}
                  entry={selected}
                  project={project}
                  heading={heading === "h1" ? "h2" : "h3"}
                  decide={audience === "mine"}
                  canDecideEgress={inbox.canDecideEgress}
                  onDone={() => refresh(selected)}
                  onRefused={setRefus}
                />
              )}
            </section>
          </div>
        )}
      </div>

      <Disclosure title={t("inbox.about")}>
        <p className="max-w-3xl text-sm text-ink-muted">
          {project
            ? t("inbox.projectIntro", { project })
            : t("inbox.orgIntro", { org })}{" "}
          {t("inbox.addressedNote")}
        </p>
      </Disclosure>

      <MemoryFailuresCard failures={inbox.memoryFailures} />

      {!project && <WatchedAgentsCard org={org} />}
    </div>
  );
}

/** What an entry is, in a word or two, after what it expects. */
function kindLabel(entry: InboxEntry): string {
  if (entry.kind === "ticket") return requestLabel(entry.waiting.request.kind);
  if (entry.kind === "action") return "action";
  if (entry.kind === "egress") return "network access";
  if (entry.kind === "mcp") return entry.request.plugin ? "plugin" : "MCP server";
  return "budget";
}

/** An entry's row in the list: what it expects, its title, where it is, and when it is due. */
function EntryRow({
  entry,
  project,
  current,
  onChoose,
  onKeyDown,
}: {
  entry: InboxEntry;
  project?: string;
  current: boolean;
  onChoose: () => void;
  onKeyDown: (event: KeyboardEvent<HTMLButtonElement>) => void;
}) {
  const { t } = useMessages();
  const where = (slug?: string | null) =>
    !project && slug ? `${slug} · ` : "";
  let title: string;
  let meta: string;
  let when = "";
  switch (entry.kind) {
    case "ticket": {
      const { item, request } = entry.waiting;
      title = item.title;
      meta = `${where(item.project_slug)}${item.tracker_key}`;
      when = request.due_at
        ? `${entry.overdue ? "overdue" : "due"} ${relative(request.due_at)}`
        : `asked ${relative(request.requested_at)}`;
      break;
    }
    case "action":
      title = entry.action.title;
      meta = `${where(entry.action.project_slug)}proposed by ${propose(entry.action.proposed_by)}`;
      when = entry.action.created_at ? relative(entry.action.created_at) : "";
      break;
    case "egress":
      title = entry.rule.host;
      meta = `asked by ${entry.rule.requested_by ?? "someone"}`;
      when = entry.rule.requested_at ? relative(entry.rule.requested_at) : "";
      break;
    case "mcp":
      title = entry.request.title;
      meta = `asked by ${entry.request.requested_by}`;
      when = relative(entry.request.requested_at);
      break;
    case "budget":
      title = `${budgetOwner(entry.alert.scope)} ${entry.alert.subject}: ${entry.alert.threshold} % of its ${entry.alert.period === "month" ? "monthly" : "daily"} budget`;
      meta = `$${entry.alert.spent_usd.toFixed(2)} of $${entry.alert.budget_usd.toFixed(2)} ${entry.alert.period === "month" ? "this month" : "today"}`;
      break;
  }
  return (
    <li>
      <button
        type="button"
        data-entry
        data-testid={`entry-${entry.key}`}
        aria-current={current ? "true" : undefined}
        onClick={onChoose}
        onKeyDown={onKeyDown}
        className={cn(
          "flex w-full flex-col gap-1 px-4 py-3 text-left transition-colors duration-200 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus",
          current
            ? "bg-surface-muted shadow-[inset_3px_0_0_var(--g-foreground)]"
            : "hover:bg-surface-muted",
        )}
      >
        <span className="flex items-center gap-2 text-xs text-ink-muted">
          <Dot tone={NEED_TONE[entry.need]} />
          <span>
            {t(`inbox.need.${entry.need}`)} · {kindLabel(entry)}
          </span>
          {when && (
            <span
              className={cn(
                "ml-auto whitespace-nowrap",
                entry.overdue && "font-medium text-danger-text",
              )}
            >
              {when}
            </span>
          )}
        </span>
        <span className="line-clamp-2 text-sm text-ink">{title}</span>
        <span className="flex items-center gap-2 text-xs text-ink-muted">
          <span className="truncate" data-verbatim>
            {meta}
          </span>
          {entry.kind === "ticket" && entry.waiting.blocks ? (
            <span
              className="ml-auto whitespace-nowrap font-medium text-ink"
              data-testid={`blocks-${entry.waiting.item.id}`}
            >
              {t("inbox.blocks", { count: entry.waiting.blocks })}
            </span>
          ) : null}
        </span>
      </button>
    </li>
  );
}

/** A label and its value, in the detail's facts. */
function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 border-t border-line pt-2">
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="mt-0.5 text-sm break-words text-ink">{children}</dd>
    </div>
  );
}

/** Where a person decides: a tinted band under the facts. */
function DecisionZone({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-3 rounded-md bg-surface-muted p-4">{children}</div>
  );
}

/** The selected entry, whole: what is asked, why, of whom, until when, and the gesture that answers it. */
function EntryDetail({
  entry,
  project,
  heading,
  decide,
  canDecideEgress,
  onDone,
  onRefused,
}: {
  entry: InboxEntry;
  project?: string;
  heading: "h2" | "h3";
  /** False for what is addressed to someone else: no gesture is offered, the API would refuse it. */
  decide: boolean;
  canDecideEgress: boolean;
  onDone: () => void;
  onRefused: (message: string | null) => void;
}) {
  const { t } = useMessages();
  const { org } = useSession();
  const tags = (
    <div className="flex flex-wrap items-center gap-2">
      <Badge tone={NEED_TONE[entry.need]}>
        {t(`inbox.need.${entry.need}`)}
      </Badge>
      <Badge tone="neutral" dot={false}>
        {kindLabel(entry)}
      </Badge>
      {entry.kind === "ticket" &&
        entry.overdue &&
        entry.waiting.request.due_at && (
          <Badge tone="danger" dot={false}>
            overdue {relative(entry.waiting.request.due_at)}
          </Badge>
        )}
    </div>
  );

  if (entry.kind === "ticket") {
    const { item, request } = entry.waiting;
    const href = `/p/${item.project_slug}/items/${item.id}`;
    const brief = requestBriefOf(request);
    return (
      <article className="space-y-5" data-testid={`waiting-${item.id}`}>
        <div className="space-y-2">
          {tags}
          <Heading as={heading} size="lg">
            <Link href={href} className="no-underline hover:underline">
              {item.title}
            </Link>{" "}
            <ImportedBadge imported={item.imported} />
          </Heading>
        </div>
        {entry.need === "fix" ? (
          <Alert tone="warn" title={t("inbox.fixTitle")}>
            {requestSummary(request)}
          </Alert>
        ) : (
          <p className="text-sm text-ink">{requestSummary(request)}</p>
        )}
        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
          {!project && (
            <Fact label={t(isSpaceSlug(item.project_slug) ? "inbox.fact.where" : "inbox.fact.project")}>
              <PlaceName slug={item.project_slug} />
            </Fact>
          )}
          <Fact label={t("inbox.fact.ticket")}>
            <span data-verbatim>{item.tracker_key}</span> ·{" "}
            {item.state_display ?? item.state}
          </Fact>
          <Fact label={t("inbox.fact.asked")}>
            {relative(request.requested_at)}
          </Fact>
          <Fact label={t("inbox.fact.due")}>
            {request.due_at ? (
              <span
                className={
                  entry.overdue ? "font-medium text-danger-text" : undefined
                }
              >
                {entry.overdue ? "overdue" : "due"} {relative(request.due_at)}
              </span>
            ) : (
              "—"
            )}
          </Fact>
          <Fact label={t("inbox.fact.addressedTo")}>
            {addressedTo(request)}
          </Fact>
          {entry.waiting.blocks ? (
            <Fact label={t("inbox.fact.blocks")}>
              {t("inbox.blocksDetail", { count: entry.waiting.blocks })}
            </Fact>
          ) : null}
        </dl>
        {/* What the steps answered, for a pull request's approval, an approval or a task (S101-06, ADR 0331 §5). */}
        {brief && <ChangeBrief brief={brief} />}
        {decide && item.imported && (
          <p
            className="text-xs text-ink-muted"
            data-testid={`imported-decision-${item.id}`}
          >
            {t("inbox.imported")}
          </p>
        )}
        <DecisionZone>
          {decide ? (
            <DecisionBar
              itemId={item.id}
              kind={request.kind}
              request={request}
              onDone={onDone}
            />
          ) : (
            <p
              className="text-sm text-ink-muted"
              data-testid={`addressed-${item.id}`}
            >
              Addressed to {addressedTo(request)}.
            </p>
          )}
          <Link href={href} className="inline-flex items-center gap-1 text-sm">
            {t("inbox.openTicket")}{" "}
            <ExternalLink aria-hidden className="size-3.5" />
          </Link>
        </DecisionZone>
      </article>
    );
  }

  if (entry.kind === "action") {
    const { action } = entry;
    const href = `/p/${action.project_slug ?? ""}/actions/${action.id}`;
    return (
      <article className="space-y-5" data-testid={`action-${action.id}`}>
        <div className="space-y-2">
          {tags}
          <Heading as={heading} size="lg">
            <Link
              href={href}
              className="inline-flex items-center no-underline hover:underline pointer-coarse:min-h-11"
            >
              {action.title}
            </Link>{" "}
            <ImportedBadge imported={action.imported} />
          </Heading>
        </div>
        <p className="max-w-3xl text-sm text-ink-muted">
          A write into a system that is not ours — an account, a laptop order, a
          badge — runs only once a person approves it, with a recent sign-in.
          The platform runs it afterwards, effect by effect, and undoes what it
          did if a later effect is refused.
        </p>
        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
          {!project && (
            <Fact label={t(isSpaceSlug(action.project_slug) ? "inbox.fact.where" : "inbox.fact.project")}>
              <PlaceName slug={action.project_slug} />
            </Fact>
          )}
          <Fact label="Status">
            <Status statut={action.status} />
          </Fact>
          <Fact label="Proposed by">{propose(action.proposed_by)}</Fact>
          <Fact label="Proposed">{relative(action.created_at)}</Fact>
        </dl>
        <DecisionZone>
          <Link
            href={href}
            className={buttonClasses("primary", "md", "no-underline")}
          >
            Review and decide
          </Link>
        </DecisionZone>
      </article>
    );
  }

  if (entry.kind === "egress") {
    const { rule } = entry;
    const decideEgress = async (verdict: "approve" | "refuse") => {
      onRefused(null);
      try {
        await (verdict === "approve"
          ? api.approveOrgEgressRequest(org, rule.id, seenIn(rule))
          : api.refuseOrgEgressRequest(org, rule.id));
      } catch (error) {
        onRefused(error instanceof Error ? error.message : String(error));
      }
      // Refused too: a request widened since is shown as it is now.
      onDone();
    };
    return (
      <article className="space-y-5" data-testid={`egress-${rule.id}`}>
        <div className="space-y-2">
          {tags}
          <Heading as={heading} size="lg">
            <span data-verbatim>{rule.host}</span>
          </Heading>
        </div>
        <p className="max-w-3xl text-sm text-ink-muted">
          A host somebody needs Tranibor to call for the organisation — an MCP
          server, a git repository, a web site. An administrator allows it, or
          refuses it; the person who asked retries once it is approved.
        </p>
        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
          <Fact label="Called by">
            <Badge tone="neutral">
              {rule.used_by.map((f) => familyLabel(f)).join(", ")}
            </Badge>
          </Fact>
          <Fact label={t("admin.egress.portsField")}>
            {rule.ports.join(", ")}
          </Fact>
          <Fact label="Why">{rule.reason ?? "—"}</Fact>
          <Fact label="Origin">
            {rule.origin ? <OriginLink origin={rule.origin} /> : "—"}
          </Fact>
          <Fact label={t("inbox.fact.asked")}>
            asked by {rule.requested_by ?? "someone"}
            {rule.requested_at ? ` ${relative(rule.requested_at)}` : ""}
          </Fact>
        </dl>
        <DecisionZone>
          {canDecideEgress ? (
            <div className="flex flex-wrap gap-2">
              <Button tone="primary" onClick={() => decideEgress("approve")}>
                Approve
              </Button>
              <Button onClick={() => decideEgress("refuse")}>Refuse</Button>
            </div>
          ) : (
            <p className="text-sm text-ink-muted">An administrator decides.</p>
          )}
        </DecisionZone>
      </article>
    );
  }

  if (entry.kind === "mcp") {
    const { request } = entry;
    const refuse = async () => {
      onRefused(null);
      try {
        await api.refuseMcpRequest(org, request.id);
      } catch (error) {
        onRefused(error instanceof Error ? error.message : String(error));
        return;
      }
      onDone();
    };
    return (
      <article className="space-y-5" data-testid={`mcp-request-${request.id}`}>
        <div className="space-y-2">
          {tags}
          <Heading as={heading} size="lg">
            <span data-verbatim>{request.title}</span>
          </Heading>
        </div>
        <p className="max-w-3xl text-sm text-ink-muted">
          {request.plugin
            ? t("assistants.plugins.request.inboxIntro")
            : t("assistants.mcp.request.inboxIntro")}
        </p>
        <dl className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
          <Fact label="Why">
            {request.reason ? <span data-verbatim>{request.reason}</span> : "—"}
          </Fact>
          <Fact label={t("inbox.fact.asked")}>
            {t("assistants.mcp.request.askedBy", {
              who: request.requested_by,
              when: relative(request.requested_at),
            })}
          </Fact>
        </dl>
        <DecisionZone>
          <div className="flex flex-wrap gap-2">
            <Link
              href={
                request.plugin
                  ? `/library/plugins/${encodeURIComponent(request.plugin)}`
                  : `/connectors/mcp-servers?request=${encodeURIComponent(request.id)}`
              }
              className={buttonClasses("primary", "md", "no-underline")}
            >
              {t("assistants.mcp.request.approve")}
            </Link>
            <Button onClick={refuse}>
              {t("assistants.mcp.request.refuse")}
            </Button>
          </div>
        </DecisionZone>
      </article>
    );
  }

  const { alert } = entry;
  const acknowledge = async () => {
    onRefused(null);
    try {
      await api.acknowledgeBudgetAlert(org, alert.id);
    } catch (error) {
      onRefused(error instanceof Error ? error.message : String(error));
      return;
    }
    onDone();
  };
  return (
    <article className="space-y-5" data-testid={`budget-${alert.id}`}>
      <div className="space-y-2">
        {tags}
        <Heading as={heading} size="lg">
          <Badge tone={alert.threshold >= 100 ? "danger" : "warn"}>
            {alert.threshold} %
          </Badge>{" "}
          {budgetOwner(alert.scope)}{" "}
          <span data-verbatim>{alert.subject}</span>
        </Heading>
      </div>
      <p className="text-sm text-ink">{phraseDeBudget(alert)}</p>
      <p className="max-w-3xl text-sm text-ink-muted">
        {alert.scope === "installation" ? (
          <>
            An assistant&apos;s budget for the month of the whole organisation,
            at 50, 80 and 100 %. At 100 % its discussions and scheduled tasks
            are refused. Those who manage the assistant see this item;
            acknowledging it takes it out of their inbox.
          </>
        ) : (
          <>
            A project&apos;s or an agent&apos;s budget that reached an alert
            share or the whole of it. One item per budget, threshold and period.
            Acknowledging one takes it out of everyone&apos;s inbox, so it needs
            the project owner role or above.
          </>
        )}
      </p>
      <DecisionZone>
        <div className="flex flex-wrap items-center gap-3">
          {alert.can_acknowledge ? (
            <Button tone="primary" onClick={acknowledge}>
              Acknowledge
            </Button>
          ) : (
            <span
              className="text-sm text-ink-muted"
              data-testid={`budget-owner-${alert.id}`}
            >
              {alert.scope === "project"
                ? "A project owner acknowledges it."
                : "An organisation owner or administrator acknowledges it."}
            </span>
          )}
          <Link
            href={
              alert.scope === "agent"
                ? `/agents/${alert.subject}`
                : alert.scope === "installation"
                  ? `/assistants/manage/${alert.subject}`
                  : `/costs?project=${alert.subject}`
            }
            className="text-sm"
          >
            {alert.scope === "agent" ? "The agent" : alert.scope === "installation" ? "The assistant" : "Its spend"}
          </Link>
        </div>
      </DecisionZone>
    </article>
  );
}

/** Where a request came from, so the inbox links back to the thing waiting for it. */
function OriginLink({ origin }: { origin: string }) {
  if (origin.startsWith("org-connector:"))
    return (
      <Link href={orgConnectorHref(origin.slice(14))}>
        connector {origin.slice(14)}
      </Link>
    );
  if (origin.startsWith("skill-import:"))
    return <Link href="/skills">skills from {origin.slice(13)}</Link>;
  if (origin.startsWith("knowledge-source:"))
    return <Link href="/knowledge">source {origin.slice(17)}</Link>;
  return <span>{origin}</span>;
}
