// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ChevronRight, Ellipsis } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Avatar } from "@/components/accounts/avatar";
import { MemberLinkedAccounts } from "@/components/accounts/member-linked-accounts";
import { Confirmation } from "@/components/confirmed-gesture";
import { SourceBadge } from "@/components/groups/source-badge";
import { MemberRoleEditor } from "@/components/member-role-editor";
import { neutralRole, roleLabel } from "@/components/members";
import { LearnMore } from "@/components/docs-link";
import { Menu } from "@/components/menu";
import {
  Badge,
  Button,
  Card,
  Disclosure,
  Empty,
  ErrorNote,
  Heading,
  ReadState,
  StateBadge,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { actionLabel } from "@/lib/audit";
import { cn } from "@/lib/cn";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { isPast, relative, shortDate, usd } from "@/lib/format";
import type { MemberProfile } from "@/lib/types";

/** How the account came (ADR 0162). */
const ORIGIN_LABELS: Record<
  NonNullable<MemberProfile["origin"]>,
  MessageKey
> = {
  identity_provider: "partsB.memberProfile.origin.identityProvider",
  provisioned: "partsB.memberProfile.origin.provisioned",
  manual: "partsB.memberProfile.origin.manual",
};

/** The person's name: given and family name when the identity provider sent them, else the display name. */
export function fullName(
  profile: Pick<
    MemberProfile,
    "given_name" | "family_name" | "display_name" | "email"
  >,
): string {
  const parts = [profile.given_name, profile.family_name]
    .map((p) => p?.trim())
    .filter(Boolean);
  return parts.length > 0
    ? parts.join(" ")
    : profile.display_name.trim() || profile.email;
}

/** Up to this many, the sign-in's groups are listed; past it they are counted, and listed on demand. */
const SIGN_IN_GROUPS_SHOWN = 3;

/** Up to this many waiting requests are listed, the oldest first; the others on demand. */
const WAITING_SHOWN = 10;

/**
 * One member's profile (S66-42, ADR 0162), from one read. Every member of the organisation sees the card:
 * who the person is, their roles and their groups. An administrator, and the person themself, also see the
 * account, the sessions and the work; an administrator alone sees the audit log.
 *
 * One column, read top to bottom (OR-1222-member-page): who the person is, what they may do, what they are
 * doing. What is long or seldom used is folded or opened on demand: a long list of sign-in groups, the form
 * that declares an account, the audit log; ending their sessions and removing them are in the header's menu.
 */
export function MemberProfileView({
  org,
  userId,
  canManage,
  isSelf,
}: {
  org: string;
  userId: string;
  /** An organisation administrator: declares and removes the member's linked accounts. */
  canManage: boolean;
  isSelf: boolean;
}) {
  const { t } = useMessages();
  const profile = useQuery({
    queryKey: ["member-profile", org, userId],
    queryFn: () => api.memberProfile(org, userId),
  });

  if (!profile.data) {
    const status =
      profile.error instanceof ApiError ? profile.error.status : null;
    return (
      <div className="space-y-4">
        {/* The administration leaves this page its title: the person's name, once read. */}
        <Heading as="h1" size="xl">
          {t("shell.nav.profile")}
        </Heading>
        {status === 404 ? (
          <Empty title={t("partsB.memberProfile.noSuchMember")}>
            {t("partsB.memberProfile.notAMember", { org })}
          </Empty>
        ) : status === 403 ? (
          <ErrorNote>{t("partsB.memberProfile.forbidden", { org })}</ErrorNote>
        ) : (
          <ReadState
            lecture={profile}
            quoi={t("partsB.memberProfile.readWhat")}
          />
        )}
      </div>
    );
  }
  const p = profile.data;

  const manages = canManage && p.status === "active";

  return (
    <div className="space-y-4" data-testid="member-profile">
      <ProfileHeader
        profile={p}
        canManage={manages}
        isSelf={isSelf}
      />
      <AccessCard profile={p} canManage={manages} isSelf={isSelf} />
      {p.work && <ActivityCard work={p.work} isSelf={isSelf} />}
      {p.administration && (
        <AuditLog administration={p.administration} userId={p.user_id} />
      )}
    </div>
  );
}

function ProfileHeader({
  profile: p,
  canManage,
  isSelf,
}: {
  profile: MemberProfile;
  /** An administrator, on an active member: the menu ends their sessions and removes them. */
  canManage: boolean;
  isSelf: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const name = fullName(p);
  const role = [p.job_title, p.department].filter(Boolean).join(" · ");
  const menu = useRef<HTMLDivElement>(null);
  const [asking, setAsking] = useState<"sessions" | "remove" | null>(null);
  const [ended, setEnded] = useState<number | null>(null);
  // Cancelling gives the focus back to the menu's button.
  const restoreFocus = useRef(false);
  useEffect(() => {
    if (asking || !restoreFocus.current) return;
    restoreFocus.current = false;
    menu.current?.querySelector("button")?.focus();
  }, [asking]);
  const close = () => {
    restoreFocus.current = true;
    setAsking(null);
  };
  const ask = (what: "sessions" | "remove") => {
    setEnded(null);
    setAsking(what);
  };

  return (
    <header className="space-y-3" data-testid="profile-header">
      <div className="flex items-start gap-4 sm:items-center">
        <Avatar name={name} url={p.avatar_url} size="lg" />
        <div className="min-w-0 flex-1 space-y-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <Heading
              as="h1"
              size="xl"
              className="min-w-0 break-words"
              data-verbatim
            >
              {name}
            </Heading>
            <StatusBadge profile={p} />
          </div>
          {name !== p.display_name && p.display_name && (
            <p className="text-sm text-ink-muted">
              {t("partsB.memberProfile.displayName")}{" "}
              <span data-verbatim className="text-ink">
                {p.display_name}
              </span>
            </p>
          )}
          <p className="flex flex-wrap gap-x-3 text-sm">
            {role && (
              <span
                className="text-ink"
                data-verbatim
                data-testid="profile-job"
              >
                {role}
              </span>
            )}
            <a
              href={`mailto:${p.email}`}
              className="min-w-0 break-words"
              data-verbatim
            >
              {p.email}
            </a>
          </p>
          {p.view === "full" && <AccountFacts profile={p} />}
        </div>
        {/* On a phone the name needs the width. */}
        <div className="hidden shrink-0 sm:block">
          <LearnMore />
        </div>
        {canManage && (
          <div ref={menu} className="shrink-0">
            <Menu
              label={t("partsB.memberProfile.moreActions", { name })}
              icon={Ellipsis}
              items={[
                // One's own sessions are ended from My account, which keeps the current one.
                ...(!isSelf && p.sessions?.open
                  ? [
                      {
                        key: "sessions",
                        label: t("partsB.memberProfile.endSessions"),
                        onSelect: () => ask("sessions"),
                      },
                    ]
                  : []),
                {
                  key: "remove",
                  label: t("partsB.memberProfile.remove"),
                  danger: true,
                  onSelect: () => ask("remove"),
                },
              ]}
            />
          </div>
        )}
      </div>
      {ended !== null && (
        <p role="status" className="text-sm text-ink-muted">
          {t("partsB.memberProfile.sessionsEnded", { n: ended })}
        </p>
      )}
      {asking === "sessions" && (
        <Confirmation
          question={t("partsB.memberProfile.endSessionsQuestion", {
            email: p.email,
            n: p.sessions?.open ?? 0,
          })}
          reason={{
            label: t("partsB.memberProfile.endSessionsReason"),
            required: true,
            maxLength: 500,
            accepts: (text) => text.length >= 3,
          }}
          confirmer={t("partsB.memberProfile.endSessions")}
          action={async (reason) => {
            const done = await api.revokeMemberSessions(p.org, p.email, reason);
            await client.invalidateQueries({
              queryKey: ["member-profile", p.org, p.user_id],
            });
            setEnded(done.ended);
          }}
          onDone={close}
          onAnnuler={close}
        />
      )}
      {asking === "remove" && (
        <Confirmation
          question={<WhatLeaves profile={p} isSelf={isSelf} />}
          confirmer={t("partsB.memberProfile.remove")}
          action={async () => {
            await api.removeMemberEverywhere(p.org, p.user_id);
            await client.invalidateQueries({ queryKey: ["members", p.org] });
            router.push("/admin/members");
          }}
          onAnnuler={close}
        />
      )}
    </header>
  );
}

/** What removing the person takes away, named before it happens: their roles, their sessions, what they hold. */
function WhatLeaves({
  profile: p,
  isSelf,
}: {
  profile: MemberProfile;
  isSelf: boolean;
}) {
  const { t } = useMessages();
  return (
    <div className="space-y-1.5">
      <p>
        {isSelf
          ? t("partsB.memberProfile.removeSelfQuestion", { org: p.org })
          : t("partsB.memberProfile.removeQuestion", {
              email: p.email,
              org: p.org,
            })}
      </p>
      <ul className="list-disc space-y-0.5 pl-5" data-testid="profile-leaves">
        {p.org_role && (
          <li>
            {t("partsB.memberProfile.orgRole")} — {roleLabel(p.org_role, t)}
          </li>
        )}
        {p.project_roles.length > 0 && (
          <li>
            {t("partsB.memberProfile.projectRoles")} —{" "}
            <span data-verbatim>
              {p.project_roles
                .map((r) => r.project_name || r.project_slug)
                .join(", ")}
            </span>
          </li>
        )}
        {p.sessions && p.sessions.open > 0 && (
          <li>
            {t("partsB.memberProfile.openSessionsCount", {
              n: p.sessions.open,
            })}
          </li>
        )}
        {p.administration && p.administration.api_tokens > 0 && (
          <li>
            {t("partsB.memberProfile.apiTokensGo", {
              n: p.administration.api_tokens,
            })}
          </li>
        )}
      </ul>
      <p className="text-ink-muted">{t("partsB.memberProfile.removeAlso")}</p>
      {p.provider_role && (
        <p className="font-medium text-warn">
          {t("partsB.memberProfile.providerBringsBack", {
            org: p.org,
            role: roleLabel(p.provider_role, t),
          })}
        </p>
      )}
    </div>
  );
}

function StatusBadge({ profile: p }: { profile: MemberProfile }) {
  const { t } = useMessages();
  if (p.status !== "active")
    return (
      <Badge tone="neutral" data-testid="profile-status">
        {t("partsB.memberProfile.gone")}
      </Badge>
    );
  if (p.view === "full" && !p.last_login_at)
    // Never signed in: the invitation is not used yet (OR-1204-14, as on the members' list).
    return (
      <Badge
        tone="neutral"
        data-testid="profile-status"
        title={t("partsB.membersList.invitedTitle")}
      >
        {t("partsB.membersList.invited")}
      </Badge>
    );
  return (
    <Badge tone="ok" data-testid="profile-status">
      {t("partsB.memberProfile.active")}
    </Badge>
  );
}

/** How the account came, the last sign-in and the open sessions, on one line. */
function AccountFacts({ profile: p }: { profile: MemberProfile }) {
  const { t } = useMessages();
  return (
    <ul
      aria-label={t("partsB.memberProfile.account")}
      className="flex flex-wrap gap-x-3 text-xs text-ink-muted"
      data-testid="profile-account"
    >
      {p.origin && <li>{t(ORIGIN_LABELS[p.origin])}</li>}
      <li title={p.last_login_at ? shortDate(p.last_login_at) : undefined}>
        {p.last_login_at
          ? t("partsB.memberProfile.lastSignInWhen", {
              when: relative(p.last_login_at),
            })
          : t("partsB.memberProfile.neverSignedIn")}
      </li>
      {p.sessions && (
        <li data-testid="profile-sessions">
          {t("partsB.memberProfile.openSessionsCount", {
            n: p.sessions.open,
          })}
          {p.sessions.last_activity_at && (
            <>
              {" "}
              (
              {t("partsB.memberProfile.lastActivity", {
                when: relative(p.sessions.last_activity_at),
              })}
              )
            </>
          )}
        </li>
      )}
    </ul>
  );
}

/** One thing the person has, on one line: its name, then its value. */
function Row({
  label,
  children,
  ...props
}: {
  label: string;
  children: ReactNode;
  "data-testid"?: string;
}) {
  return (
    <div
      className="grid gap-x-6 gap-y-1 py-3 first:pt-0 last:pb-0 sm:grid-cols-[11rem_minmax(0,1fr)] sm:items-baseline"
      {...props}
    >
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </div>
  );
}

function AccessCard({
  profile: p,
  canManage,
  isSelf,
}: {
  profile: MemberProfile;
  /** An administrator, on an active member: the role changes and the accounts are declared here (OR-1204-15). */
  canManage: boolean;
  isSelf: boolean;
}) {
  const { t } = useMessages();
  const none = (
    <span className="text-ink-muted">{t("partsB.memberProfile.none")}</span>
  );
  return (
    <Card title={t("partsB.memberProfile.access")} data-testid="profile-access">
      <dl className="divide-y divide-line text-sm">
        <Row label={t("partsB.memberProfile.orgRole")}>
          {canManage ? (
            <MemberRoleEditor
              org={p.org}
              userId={p.user_id}
              email={p.email}
              role={p.org_role ? neutralRole(p.org_role) : null}
              isSelf={isSelf}
              providerRole={p.provider_role ? neutralRole(p.provider_role) : null}
            />
          ) : p.org_role ? (
            <span title={p.org_role}>{roleLabel(p.org_role, t)}</span>
          ) : (
            none
          )}
          {p.provider_role && (
            <p
              className="mt-1 text-xs text-ink-muted"
              data-testid="profile-provider-role"
            >
              {t("partsB.memberProfile.providerRole", {
                role: roleLabel(p.provider_role, t),
              })}
            </p>
          )}
        </Row>
        <Row label={t("partsB.memberProfile.projects")}>
          {p.project_roles.length === 0 ? (
            none
          ) : (
            <ul
              aria-label={t("partsB.memberProfile.projectRoles")}
              className="space-y-1"
            >
              {p.project_roles.map((r) => (
                <li key={r.project_slug}>
                  <Link href={`/p/${r.project_slug}`} data-verbatim>
                    {r.project_name || r.project_slug}
                  </Link>{" "}
                  <span className="text-ink-muted">
                    · {roleLabel(r.role, t)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Row>
        <Row label={t("partsB.memberProfile.groups")}>
          {p.groups.length === 0 ? none : <Groups groups={p.groups} />}
        </Row>
        {(canManage || isSelf) && p.status === "active" && (
          <Row
            label={t("partsB.memberProfile.linkedAccounts")}
            data-testid="profile-linked-accounts"
          >
            <MemberLinkedAccounts
              org={p.org}
              userId={p.user_id}
              readOnly={!canManage}
            />
            {!canManage && (
              <p className="mt-2 text-xs text-ink-muted">
                {t("partsB.memberProfile.linkFromBefore")}{" "}
                <Link href="/account#linked-accounts">
                  {t("partsB.memberProfile.linkFromLink")}
                </Link>
                .
              </p>
            )}
          </Row>
        )}
      </dl>
    </Card>
  );
}

/**
 * The person's groups, by where they come from, each source named once. Those the sign-in carried have no
 * page of their own and can be many: past a few, they are counted, and listed on demand.
 */
function Groups({ groups }: { groups: MemberProfile["groups"] }) {
  const { t } = useMessages();
  const id = useId();
  const [open, setOpen] = useState(false);
  const signIn = groups.filter((g) => g.source === "identity_provider");
  return (
    <div className="space-y-1.5">
      {(["internal", "scim"] as const).map((source) => {
        const held = groups.filter((g) => g.source === source);
        if (held.length === 0) return null;
        return (
          <div
            key={source}
            className="flex flex-wrap items-baseline gap-x-3 gap-y-1"
            data-testid="profile-groups"
          >
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {held.map((g) => (
                <li key={g.slug} data-testid="profile-group">
                  <Link
                    href={`/admin/groups/${encodeURIComponent(g.slug)}`}
                    data-verbatim
                  >
                    {g.name}
                  </Link>
                </li>
              ))}
            </ul>
            <SourceBadge source={source} />
          </div>
        );
      })}
      {signIn.length > 0 && signIn.length <= SIGN_IN_GROUPS_SHOWN && (
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <SignInGroups groups={signIn} />
          <SourceBadge source="identity_provider" />
        </div>
      )}
      {signIn.length > SIGN_IN_GROUPS_SHOWN && (
        <div>
          <button
            type="button"
            aria-expanded={open}
            aria-controls={id}
            onClick={() => setOpen(!open)}
            className="inline-flex cursor-pointer items-center gap-1 text-ink-muted hover:text-ink pointer-coarse:min-h-11"
          >
            <ChevronRight
              aria-hidden
              className={cn(
                "size-4 transition-transform duration-200",
                open && "rotate-90",
              )}
              strokeWidth={1.75}
            />
            {t("partsB.memberProfile.signInGroups", { n: signIn.length })}
          </button>
          <div
            id={id}
            hidden={!open}
            className="mt-1.5 rounded-md bg-surface-muted px-3 py-2"
          >
            <SignInGroups groups={signIn} />
          </div>
        </div>
      )}
    </div>
  );
}

function SignInGroups({ groups }: { groups: MemberProfile["groups"] }) {
  const { t } = useMessages();
  return (
    <ul
      aria-label={t("admin.groupSource.identityProvider")}
      className="flex flex-wrap gap-x-4 gap-y-1"
    >
      {groups.map((g) => (
        <li
          key={g.slug}
          className="font-mono text-xs break-all"
          data-testid="profile-group"
          data-verbatim
        >
          {g.name}
        </li>
      ))}
    </ul>
  );
}

/** What the person is doing: one sentence when there is nothing, else what waits, was decided and was run. */
function ActivityCard({ work, isSelf }: { work: NonNullable<MemberProfile["work"]>; isSelf: boolean }) {
  const { t } = useMessages();
  const idle =
    work.pending_requests.length === 0 &&
    work.decisions.length === 0 &&
    work.runs.length === 0;
  return (
    <Card
      title={t("partsB.memberProfile.activity")}
      data-testid="profile-work"
      action={
        work.spend_month_usd != null ? (
          <span className="text-xs text-ink-muted" data-testid="profile-spend">
            {t(isSelf ? "partsB.memberProfile.spendThisMonth" : "partsB.memberProfile.spendInTeams")}{" "}
            <span className="font-medium text-ink">
              {usd(work.spend_month_usd)}
            </span>
          </span>
        ) : undefined
      }
    >
      {idle ? (
        <p className="text-sm text-ink-muted">
          {t("partsB.memberProfile.noActivity")}
        </p>
      ) : (
        <WorkSections work={work} />
      )}
    </Card>
  );
}

/** When a waiting request is due, and that it is late; when it was asked if it has no due date. */
function AskedOrDue({
  request: r,
}: {
  request: NonNullable<MemberProfile["work"]>["pending_requests"][number];
}) {
  const { t } = useMessages();
  if (!r.due_at)
    return (
      <span title={shortDate(r.requested_at)}>{relative(r.requested_at)}</span>
    );
  const late = isPast(r.due_at);
  return (
    <span
      title={shortDate(r.due_at)}
      className={cn(late && "font-medium text-danger-text")}
    >
      {t(late ? "partsB.memberProfile.late" : "partsB.memberProfile.due", {
        when: relative(r.due_at),
      })}
    </span>
  );
}

/** One list of the activity: its title, one line per entry, or a sentence when there is none. */
function WorkList({
  title,
  label = title,
  empty,
  className,
  lines,
  children,
}: {
  title: string;
  label?: string;
  empty: string;
  className?: string;
  lines: ReactNode[];
  children?: ReactNode;
}) {
  return (
    <section className={cn("min-w-0 space-y-2", className)}>
      {/* The text font: a theme's title font is drawn for large sizes, and is not legible at this one. */}
      <h3 className="font-sans text-xs font-medium text-ink-muted">{title}</h3>
      {lines.length === 0 ? (
        <p className="text-sm text-ink-muted">{empty}</p>
      ) : (
        <ul aria-label={label} className="divide-y divide-line text-sm">
          {lines}
        </ul>
      )}
      {children}
    </section>
  );
}

/** One line of the activity: the work item and what is said of it, then where it stands. */
function WorkLine({
  entry,
  what,
  children,
  ...props
}: {
  entry: { project_slug: string; work_item_id: string; work_item_key: string };
  what: ReactNode;
  children: ReactNode;
  "data-testid": string;
}) {
  return (
    <li
      className="flex flex-wrap items-center justify-between gap-2 py-2"
      {...props}
    >
      <span className="min-w-0">
        <Link
          href={`/p/${entry.project_slug}/items/${entry.work_item_id}`}
          className="font-medium"
          data-verbatim
        >
          {entry.work_item_key}
        </Link>{" "}
        {what}
      </span>
      <span className="flex items-center gap-2 text-xs text-ink-muted">
        {children}
      </span>
    </li>
  );
}

function WorkSections({ work }: { work: NonNullable<MemberProfile["work"]> }) {
  const { t } = useMessages();
  const [allWaiting, setAllWaiting] = useState(false);
  const waiting = allWaiting
    ? work.pending_requests
    : work.pending_requests.slice(0, WAITING_SHOWN);
  const titled = (title: string) => (
    <span className="text-ink-muted" data-verbatim>
      {title}
    </span>
  );
  return (
    <div className="grid gap-x-8 gap-y-6 lg:grid-cols-2">
      <WorkList
        title={t("partsB.memberProfile.waitingOnThem")}
        label={t("partsB.memberProfile.requestsWaiting")}
        empty={t("partsB.memberProfile.nothingWaits")}
        lines={waiting.map((r) => (
          <WorkLine
            key={r.id}
            entry={r}
            what={titled(r.work_item_title)}
            data-testid="profile-pending"
          >
            {r.via === "person" ? (
              <Badge tone="accent">{t("partsB.memberProfile.toThem")}</Badge>
            ) : (
              <Badge tone="info">
                {t("partsB.memberProfile.via")}{" "}
                <span data-verbatim>{r.group}</span>
              </Badge>
            )}
            <AskedOrDue request={r} />
          </WorkLine>
        ))}
      >
        {waiting.length < work.pending_requests.length && (
          <Button size="sm" onClick={() => setAllWaiting(true)}>
            {t("partsB.memberProfile.showAllWaiting", {
              n: work.pending_requests.length,
            })}
          </Button>
        )}
      </WorkList>
      <WorkList
        title={t("partsB.memberProfile.recentDecisions")}
        empty={t("partsB.memberProfile.noDecision")}
        lines={work.decisions.map((d) => (
          <WorkLine
            key={d.request_id}
            entry={d}
            what={titled(d.work_item_title)}
            data-testid="profile-decision"
          >
            {d.approved === true ? (
              <Badge tone="ok">{t("partsB.memberProfile.approved")}</Badge>
            ) : d.approved === false ? (
              <Badge tone="danger">{t("partsB.memberProfile.rejected")}</Badge>
            ) : (
              <Badge tone="neutral">{t("partsB.memberProfile.answered")}</Badge>
            )}
            <span title={shortDate(d.decided_at)}>
              {relative(d.decided_at)}
            </span>
          </WorkLine>
        ))}
      />
      <WorkList
        title={t("partsB.memberProfile.runsStarted")}
        empty={t("partsB.memberProfile.noRun")}
        className="lg:col-span-2"
        lines={work.runs.map((run) => (
          <WorkLine
            key={run.id}
            entry={run}
            what={
              <>
                <Link href={`/p/${run.project_slug}/runs/${run.id}`}>
                  {t("partsB.memberProfile.col.run")}{" "}
                  <span className="font-mono text-xs" data-verbatim>
                    {run.id.slice(0, 8)}
                  </span>
                </Link>{" "}
                <span
                  className="font-mono text-xs text-ink-muted"
                  data-verbatim
                >
                  {run.stage_role}
                </span>
              </>
            }
            data-testid="profile-run"
          >
            <StateBadge state={run.status} />
            <span title={shortDate(run.started_at)}>
              {relative(run.started_at)}
            </span>
            <span>{usd(run.cost_usd)}</span>
          </WorkLine>
        ))}
      />
    </div>
  );
}

/** The audit events that name the person, folded: its summary says how many there are. */
function AuditLog({
  administration,
  userId,
}: {
  administration: NonNullable<MemberProfile["administration"]>;
  userId: string;
}) {
  const { t } = useMessages();
  return (
    <div data-testid="profile-administration">
      <Disclosure
        className="raised"
        title={
          <h2 className="font-sans font-semibold">
            {t("partsB.memberProfile.auditLog")}
          </h2>
        }
        summary={
          <>
            {t("partsB.memberProfile.auditCount", {
              n: administration.audit.length,
            })}{" "}
            ·{" "}
            <span data-testid="profile-tokens">
              {t("partsB.memberProfile.apiTokensCount", {
                n: administration.api_tokens,
              })}
            </span>
          </>
        }
      >
        {administration.audit.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {t("partsB.memberProfile.noAudit")}
          </p>
        ) : (
          <Table aria-label={t("partsB.memberProfile.recentAudit")}>
            <THead>
              <TR>
                <TH>{t("partsB.memberProfile.col.action")}</TH>
                <TH>{t("partsB.memberProfile.col.part")}</TH>
                <TH>{t("partsB.memberProfile.col.when")}</TH>
              </TR>
            </THead>
            <TBody>
              {administration.audit.map((entry) => (
                <TR key={entry.id} data-testid="profile-audit">
                  <TD>
                    <Link
                      href={`/admin/audit/${encodeURIComponent(entry.id)}`}
                      title={entry.action}
                    >
                      {actionLabel(t, entry.action)}
                    </Link>
                  </TD>
                  <TD className="text-ink-muted">
                    {entry.actor_id === userId
                      ? t("partsB.memberProfile.actor")
                      : t("partsB.memberProfile.target")}
                  </TD>
                  <TD className="text-ink-muted" title={shortDate(entry.ts)}>
                    {relative(entry.ts)}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
        <p className="mt-3 text-sm">
          <Link href={`/admin/audit?person=${encodeURIComponent(userId)}`}>
            {t("partsB.memberProfile.fullAudit")}
          </Link>
        </p>
      </Disclosure>
    </div>
  );
}
