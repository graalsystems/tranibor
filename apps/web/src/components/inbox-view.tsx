// SPDX-License-Identifier: Apache-2.0
"use client";

import { ImportedBadge } from "@/components/imported-badge";
import { CircleCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Status, propose } from "@/components/actions/status";
import { orgConnectorHref } from "@/lib/connector-link";
import { WatchedAgentsCard } from "@/components/agents/social";
import { DecisionBar } from "@/components/decision-bar";
import {
  Badge,
  Button,
  buttonClasses,
  Card,
  Empty,
  ErrorNote,
  Eyebrow,
  Heading,
  tabClasses,
} from "@/components/ui";
import {
  requestLabel,
  phraseDeBudget,
  requestSummary,
  useADecider,
  addressedTo,
  type Waiting,
} from "@/lib/a-decider";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { familyLabel } from "@/lib/egress";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * The inbox of what waits for a person (S23-02): the tickets stopped on a human request,
 * decided here as on the board, then the governed actions awaiting their approval
 * (ADR 0035). The tickets are those addressed to the person — their groups, or them by
 * name — as `GET /me/pending` lists them, which is the decision route's own rule (#2399); what
 * waits for someone else is behind an explicit "Addressed to others" filter that offers no
 * decision, since the API would refuse it.
 */
export function InboxView({
  project,
  heading = "h1",
}: {
  project?: string;
  heading?: "h1" | "h2";
}) {
  const { org } = useSession();
  const queryClient = useQueryClient();
  const inbox = useADecider(org, project);
  // A developer sees the alert but is not offered the gesture (`can_acknowledge`); should the role
  // change between the read and the click, the API's refusal is shown, not swallowed.
  const [refus, setRefus] = useState<string | null>(null);
  const [audience, setAudience] = useState<"mine" | "others">("mine");
  const { t } = useMessages();
  const ticketsReady = inbox.pret && inbox.ticketsReady;
  const shown = audience === "mine" ? inbox.tickets : inbox.othersTickets;
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <Eyebrow>{t("inbox.eyebrow")}</Eyebrow>
        <Heading as={heading} size="xl">
          {t("inbox.title")}
        </Heading>
        <p className="max-w-3xl text-sm text-ink-muted">
          {project ? (
            <>
              {t("inbox.projectIntro", { project })} {t("inbox.addressedNote")}{" "}
              <Link href="/inbox">{t("inbox.wholeOrg")}</Link>
            </>
          ) : (
            <>
              {t("inbox.orgIntro", { org })} {t("inbox.addressedNote")}
            </>
          )}
        </p>
      </div>
      {inbox.erreur && <ErrorNote>{String(inbox.erreur)}</ErrorNote>}
      {inbox.projetsIllisibles.length > 0 && (
        <ErrorNote>
          The tickets of {inbox.projetsIllisibles.join(", ")} could not be read:
          what waits there is not listed.
        </ErrorNote>
      )}

      <Card
        title={t("inbox.tickets")}
        action={
          <span className="text-xs text-ink-muted">
            {t("inbox.waitingForYou", { count: inbox.tickets.length })}
          </span>
        }
      >
        <div
          role="tablist"
          aria-label={t("inbox.tabsLabel")}
          className="mb-3 flex gap-6 border-b border-line"
        >
          {(
            [
              ["mine", t("inbox.tabMine", { count: inbox.tickets.length })],
              [
                "others",
                t("inbox.tabOthers", { count: inbox.othersTickets.length }),
              ],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              id={`inbox-tab-${id}`}
              aria-selected={audience === id}
              aria-controls="inbox-tickets"
              className={tabClasses(audience === id)}
              onClick={() => setAudience(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <div
          role="tabpanel"
          id="inbox-tickets"
          aria-labelledby={`inbox-tab-${audience}`}
          className="space-y-3"
        >
          {inbox.mineError && (
            <ErrorNote>
              What is addressed to you could not be read, so no ticket is
              offered to decide here: {String(inbox.mineError)}
            </ErrorNote>
          )}
          {inbox.minePartial && (
            <p className="text-xs text-ink-muted" data-testid="mine-partial">
              More waits for you than the inbox reads at once: a ticket of yours
              may be listed under “Addressed to others” until the newer ones are
              decided.
            </p>
          )}
          {audience === "others" && (
            <p
              className="max-w-3xl text-sm text-ink-muted"
              data-testid="others-note"
            >
              {t("inbox.othersNote")}
            </p>
          )}
          {!ticketsReady ? (
            <p className="text-sm text-ink-muted">{t("inbox.reading")}</p>
          ) : shown.length === 0 ? (
            audience === "mine" ? (
              <Empty
                title={t("inbox.emptyMineTitle")}
                icon={CircleCheck}
                hue={6}
              >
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
            <ul
              className="divide-y divide-line"
              data-testid={
                audience === "mine" ? "waiting-tickets" : "others-tickets"
              }
            >
              {shown.map((entry) => (
                <TicketRow
                  key={entry.item.id}
                  entry={entry}
                  project={project}
                  decide={audience === "mine"}
                  onDone={() =>
                    queryClient.invalidateQueries({
                      queryKey: ["items", entry.item.project_slug],
                    })
                  }
                />
              ))}
            </ul>
          )}
        </div>
      </Card>

      <Card
        title="Actions to approve"
        action={
          <span className="text-xs text-ink-muted">
            {inbox.actions.length}
            {inbox.moreActions ? "+" : ""} waiting
          </span>
        }
      >
        <p className="mb-3 max-w-3xl text-sm text-ink-muted">
          Writes into systems that are not ours — an account, a laptop order, a
          badge — run only once a person approves them, with a recent sign-in.
          The platform runs them afterwards, effect by effect, and undoes what
          it did if a later effect is refused.
        </p>
        {!inbox.pret ? (
          <p className="text-sm text-ink-muted">Reading…</p>
        ) : inbox.actions.length === 0 ? (
          <Empty title="Nothing waits" icon={CircleCheck} hue={6}>
            No action needs a decision.
          </Empty>
        ) : (
          <ul className="space-y-2" data-testid="inbox">
            {inbox.actions.map((action) => (
              <li
                key={action.id}
                className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm"
              >
                <Link
                  href={`/p/${action.project_slug ?? ""}/actions/${action.id}`}
                  className="inline-flex items-center font-medium hover:underline pointer-coarse:min-h-11"
                >
                  {action.title}
                </Link>
                <Status statut={action.status} />
                <ImportedBadge imported={action.imported} />
                <span className="text-xs text-ink-muted">
                  {!project && (
                    <>
                      <span data-verbatim>{action.project_slug}</span> ·{" "}
                    </>
                  )}
                  proposed by {propose(action.proposed_by)}
                  {action.created_at ? ` · ${relative(action.created_at)}` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {!project && (
        <Card
          title="Network access"
          action={
            <span className="text-xs text-ink-muted">
              {inbox.egressRequests.length} waiting
            </span>
          }
        >
          <p className="mb-3 max-w-3xl text-sm text-ink-muted">
            A host somebody needs Tranibor to call for the organisation — an MCP
            server, a git repository, a web site. An administrator allows it, or
            refuses it; the person asked retries once it is approved.
          </p>
          {!inbox.pret ? (
            <p className="text-sm text-ink-muted">Reading…</p>
          ) : inbox.egressRequests.length === 0 ? (
            <Empty title="No request waits" icon={CircleCheck} hue={6}>
              Nobody is waiting for a host to be opened.
            </Empty>
          ) : (
            <ul className="space-y-2" data-testid="egress-requests">
              {inbox.egressRequests.map((rule) => (
                <li
                  key={rule.id}
                  className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm"
                  data-testid={`egress-${rule.id}`}
                >
                  <span className="font-medium" data-verbatim>
                    {rule.host}
                  </span>
                  <Badge tone="neutral">
                    {rule.used_by.map((f) => familyLabel(f)).join(", ")}
                  </Badge>
                  <span className="text-xs text-ink-muted">
                    {rule.reason ? `${rule.reason} · ` : ""}
                    {rule.origin ? <OriginLink origin={rule.origin} /> : null} ·
                    asked by {rule.requested_by ?? "someone"}
                    {rule.requested_at ? ` ${relative(rule.requested_at)}` : ""}
                  </span>
                  {inbox.canDecideEgress ? (
                    <span className="flex gap-2">
                      <Button
                        size="sm"
                        tone="primary"
                        onClick={async () => {
                          await api.approveOrgEgressRequest(org, rule.id);
                          await queryClient.invalidateQueries({
                            queryKey: ["egress", org],
                          });
                        }}
                      >
                        Approve
                      </Button>
                      <Button
                        size="sm"
                        onClick={async () => {
                          await api.refuseOrgEgressRequest(org, rule.id);
                          await queryClient.invalidateQueries({
                            queryKey: ["egress", org],
                          });
                        }}
                      >
                        Refuse
                      </Button>
                    </span>
                  ) : (
                    <span className="text-xs text-ink-muted">
                      an administrator decides
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {!project && inbox.canDecideMcp && (
        <Card
          title={t("assistants.mcp.request.inboxTitle")}
          action={
            <span className="text-xs text-ink-muted">
              {t("assistants.mcp.request.inboxWaiting", {
                count: inbox.mcpRequests.length,
              })}
            </span>
          }
        >
          <p className="mb-3 max-w-3xl text-sm text-ink-muted">
            {t("assistants.mcp.request.inboxIntro")}
          </p>
          {inbox.mcpRequests.length === 0 ? (
            <Empty title={t("assistants.mcp.request.none")} icon={CircleCheck} hue={6}>
              {t("assistants.mcp.request.inboxEmpty")}
            </Empty>
          ) : (
            <ul className="space-y-2" data-testid="mcp-requests">
              {inbox.mcpRequests.map((request) => (
                <li
                  key={request.id}
                  className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm"
                  data-testid={`mcp-request-${request.id}`}
                >
                  <span className="font-medium" data-verbatim>
                    {request.title}
                  </span>
                  <span className="text-xs text-ink-muted">
                    {request.reason ? (
                      <span data-verbatim>{request.reason} · </span>
                    ) : null}
                    {t("assistants.mcp.request.askedBy", {
                      who: request.requested_by,
                      when: relative(request.requested_at),
                    })}
                  </span>
                  <span className="flex gap-2">
                    <Link
                      href={`/connectors/mcp-servers?request=${encodeURIComponent(request.id)}`}
                      className={buttonClasses("primary", "sm")}
                    >
                      {t("assistants.mcp.request.approve")}
                    </Link>
                    <Button
                      size="sm"
                      onClick={async () => {
                        await api.refuseMcpRequest(org, request.id);
                        await queryClient.invalidateQueries({
                          queryKey: ["mcp-requests", org],
                        });
                      }}
                    >
                      {t("assistants.mcp.request.refuse")}
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {!project && <WatchedAgentsCard org={org} />}

      <Card
        title="Budgets crossed"
        action={
          <span className="text-xs text-ink-muted">
            {inbox.budgets.length}
            {inbox.budgetsHaveMore ? "+" : ""} open
          </span>
        }
      >
        <p className="mb-3 max-w-3xl text-sm text-ink-muted">
          A project&apos;s or an agent&apos;s daily budget that reached the
          policy&apos;s alert share (80 % by default) or the whole budget. One
          item per budget, threshold and day. Acknowledging one takes it out of
          everyone&apos;s inbox, so it needs the project owner role or above.
        </p>
        {refus && <ErrorNote>{refus}</ErrorNote>}
        {!inbox.pret ? (
          <p className="text-sm text-ink-muted">Reading…</p>
        ) : inbox.budgets.length === 0 ? (
          <Empty title="No budget crossed">
            Nothing has reached its alert threshold today.
          </Empty>
        ) : (
          <ul className="space-y-2" data-testid="budgets-exceeded">
            {inbox.budgets.map((alerte) => (
              <li
                key={alerte.id}
                className="flex flex-wrap items-center gap-3 border-t border-line pt-2 text-sm"
              >
                <Badge tone={alerte.threshold >= 100 ? "danger" : "warn"}>
                  {alerte.threshold} %
                </Badge>
                <span>{phraseDeBudget(alerte)}</span>
                <Link
                  href={
                    alerte.scope === "agent"
                      ? `/agents/${alerte.subject}`
                      : `/costs?project=${alerte.subject}`
                  }
                  className="text-xs"
                >
                  {alerte.scope === "agent" ? "The agent" : "Its spend"}
                </Link>
                {alerte.can_acknowledge ? (
                  <Button
                    size="sm"
                    onClick={async () => {
                      setRefus(null);
                      try {
                        await api.acknowledgeBudgetAlert(org, alerte.id);
                      } catch (erreur) {
                        setRefus(
                          erreur instanceof Error
                            ? erreur.message
                            : String(erreur),
                        );
                        return;
                      }
                      await queryClient.invalidateQueries({
                        queryKey: ["budget-alerts", org],
                      });
                    }}
                  >
                    Acknowledge
                  </Button>
                ) : (
                  <span
                    className="text-xs text-ink-muted"
                    data-testid={`budget-owner-${alerte.id}`}
                  >
                    {alerte.scope === "agent"
                      ? "An organisation owner or administrator acknowledges it."
                      : "A project owner acknowledges it."}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        {inbox.budgetsHaveMore && (
          <div className="mt-3">
            <Button
              size="sm"
              disabled={inbox.loadingMoreBudgets}
              onClick={inbox.loadMoreBudgets}
            >
              {inbox.loadingMoreBudgets ? "Reading…" : "More"}
            </Button>
          </div>
        )}
      </Card>
    </div>
  );
}

/** What the inbox's description says of whom it lists (#2399). */

/** One waiting ticket; `decide` is false for one addressed to someone else, which offers no gesture. */
function TicketRow({
  entry: { item, request, overdue },
  project,
  decide,
  onDone,
}: {
  entry: Waiting;
  project?: string;
  decide: boolean;
  onDone: () => void;
}) {
  const { t } = useMessages();
  return (
    <li
      className="space-y-2 py-4 first:pt-0"
      data-testid={`waiting-${item.id}`}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Badge tone={request.kind === "approval" ? "ink" : "neutral"}>
          {requestLabel(request.kind)}
        </Badge>
        <Link
          href={`/p/${item.project_slug}/items/${item.id}`}
          className="font-medium hover:underline"
        >
          {item.title}
        </Link>
        <ImportedBadge imported={item.imported} />
      </div>
      {decide && item.imported && (
        <p
          className="text-xs text-ink-muted"
          data-testid={`imported-decision-${item.id}`}
        >
          {t("inbox.imported")}
        </p>
      )}
      <p className="text-sm">{requestSummary(request)}</p>
      <p className="text-xs text-ink-muted">
        {!project && (
          <>
            <span data-verbatim>{item.project_slug}</span> ·{" "}
          </>
        )}
        {item.tracker_key} · {item.state_display ?? item.state} · asked{" "}
        {relative(request.requested_at)}
        {request.due_at && (
          <span className={overdue ? "font-medium text-danger" : undefined}>
            {" "}
            · {overdue ? "overdue" : "due"} {relative(request.due_at)}
          </span>
        )}
      </p>
      {!decide ? (
        <p
          className="text-xs text-ink-muted"
          data-testid={`addressed-${item.id}`}
        >
          Addressed to {addressedTo(request)}.
        </p>
      ) : request.kind === "task" ? (
        // A form and an attestation do not fit in a row: the ticket's page.
        <Link
          href={`/p/${item.project_slug}/items/${item.id}`}
          className="text-sm"
        >
          Do the task
        </Link>
      ) : (
        <DecisionBar
          itemId={item.id}
          kind={request.kind}
          request={request}
          onDone={onDone}
        />
      )}
    </li>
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
