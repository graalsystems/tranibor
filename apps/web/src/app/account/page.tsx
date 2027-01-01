// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { UserRound } from "lucide-react";
import { MyConnectorSecretsCard } from "@/components/accounts/my-connector-secrets";
import { MyLentSubscriptionCard } from "@/components/accounts/my-lent-subscription";
import { MyLinkedAccountsCard } from "@/components/accounts/my-linked-accounts";
import { AccessTokensCard } from "@/components/account/access-tokens";
import { AvatarEditor } from "@/components/account/avatar-editor";
import { LanguagePicker, personName } from "@/components/account/account-menu";
import { NoticeChannelsCard } from "@/components/account/notice-channels";
import { NotificationsCard } from "@/components/account/notifications";
import { SessionsCard } from "@/components/account/sessions";
import {
  shown,
  StandingAcceptanceCard,
  useMyStandingAcceptances,
} from "@/components/account/standing-acceptance";
import { roleLabel } from "@/components/members";
import { PageHeader } from "@/components/page-header";
import { ThemePicker } from "@/components/theme-picker";
import { Card } from "@/components/ui";
import { api, IS_MOCK } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useMyLentSubscriptions } from "@/lib/lent-subscriptions-query";
import { isMultiOrg, membershipGroups } from "@/lib/memberships";
import { useSession } from "@/lib/session";

/** My AI accounts (ADR 0297, ADR 0303): a section only where the deployment lets a person lend one. */
const LENT_SUBSCRIPTION = "lent-subscription";
/** Accept in advance (ADR 0404): a section only for a maintainer of a project. */
const STANDING_ACCEPTANCE = "standing-acceptance";

/** The page's sections, in order: the side index and the cards share these anchors. */
const SECTIONS: readonly { id: string; label: MessageKey }[] = [
  { id: "profile", label: "shell.accountPage.profile" },
  { id: "sessions", label: "shell.common.sessions" },
  { id: "notifications", label: "shell.notifications.title" },
  { id: "notice-channels", label: "shell.noticeChannels.title" },
  { id: "tokens", label: "shell.accountPage.tokens" },
  { id: "linked-accounts", label: "shell.accountPage.linkedAccounts" },
  { id: "connector-secrets", label: "shell.accountPage.connectorSecrets" },
  { id: LENT_SUBSCRIPTION, label: "shell.lentSubscription.title" },
  { id: STANDING_ACCEPTANCE, label: "shell.standingAcceptance.title" },
  { id: "roles", label: "shell.accountPage.roles" },
  { id: "preferences", label: "shell.accountPage.preferences" },
];

/**
 * My account: what belongs to the signed-in person rather than to the organisation — who they are,
 * where they are signed in, their access tokens, their accounts on code forges, their roles and their
 * preferences. The account menu
 * under their name, in the header, leads here; the administration keeps what one administers for
 * everyone.
 */
export default function AccountPage() {
  const { me, org } = useSession();
  const { t } = useMessages();
  const edition = useQuery({
    queryKey: ["edition"],
    queryFn: () => api.edition(),
    staleTime: Infinity,
    retry: false,
  });
  // On a personal installation's computer (its loopback door), a phone is paired from here (ADR 0242 §4).
  const methods = useQuery({
    queryKey: ["auth-methods"],
    queryFn: () => api.authMethods(),
    staleTime: Infinity,
    retry: false,
    enabled: !IS_MOCK,
  });
  const pairsPhones =
    methods.data?.posture === "personal" && methods.data.door === "loopback";
  const personal = methods.data?.posture === "personal";
  const groups = membershipGroups(me?.memberships ?? [], {
    multiOrg: isMultiOrg(edition.data),
    currentOrg: org,
  });
  const name = me ? personName(me) : "";
  const fullName = [me?.given_name, me?.family_name].filter(Boolean).join(" ");
  const job = [me?.job_title, me?.department].filter(Boolean).join(" · ");
  const organisations = [
    ...new Set((me?.memberships ?? []).map((m) => m.org)),
  ].sort();
  // The card renders itself on the same read; the index names it once an organisation answered a list.
  const lends = useMyLentSubscriptions(organisations).length > 0;
  const accepts = shown(useMyStandingAcceptances(org).data);
  const sections = SECTIONS.filter(
    (section) =>
      (section.id !== LENT_SUBSCRIPTION || lends) &&
      (section.id !== STANDING_ACCEPTANCE || accepts),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        icon={UserRound}
        title={t("shell.accountPage.title")}
        description={t("shell.accountPage.description")}
      />
      <div className="lg:grid lg:grid-cols-[11rem_minmax(0,1fr)] lg:gap-8">
        <nav
          aria-label={t("shell.accountPage.sectionsLabel")}
          className="hidden lg:block"
        >
          <ul className="sticky top-6 space-y-0.5 text-sm">
            {sections.map((section) => (
              <li key={section.id}>
                <a
                  href={`#${section.id}`}
                  className="block rounded px-2 py-1.5 text-ink-muted no-underline hover:bg-surface-muted hover:text-ink"
                >
                  {t(section.label)}
                </a>
              </li>
            ))}
          </ul>
        </nav>

        <div className="min-w-0 space-y-4">
          <Card
            title={t("shell.accountPage.profile")}
            info={t("shell.accountPage.fromIdp")}
            id="profile"
            className="scroll-mt-6"
          >
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p
                  className="truncate text-base font-medium text-ink"
                  data-verbatim
                >
                  {name || "—"}
                </p>
                {job && (
                  <p
                    className="truncate text-sm text-ink"
                    data-verbatim
                    data-testid="account-job"
                  >
                    {job}
                  </p>
                )}
                <p className="truncate text-sm text-ink-muted" data-verbatim>
                  {me?.email ?? "—"}
                </p>
                {me?.id && org && (
                  <p className="mt-1 text-xs">
                    <Link href={`/admin/members/${encodeURIComponent(me.id)}`}>
                      {t("shell.accountPage.viewProfile")}
                    </Link>
                  </p>
                )}
              </div>
            </div>
            <div className="mt-3">
              <AvatarEditor name={name} url={me?.avatar_url} />
            </div>
            <dl className="mt-3 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-2 text-sm">
              {fullName && fullName !== name && (
                <>
                  <dt className="text-ink-muted">
                    {t("shell.accountPage.fullName")}
                  </dt>
                  <dd data-verbatim>{fullName}</dd>
                </>
              )}
              <dt className="text-ink-muted">
                {t("shell.accountPage.organisations")}
              </dt>
              <dd data-verbatim>
                {organisations.length > 0 ? organisations.join(", ") : "—"}
              </dd>
              <dt className="text-ink-muted">
                {t("shell.accountPage.lastSignIn")}
              </dt>
              <dd>
                {me?.last_login_at ? (
                  <>
                    {shortDate(me.last_login_at)}{" "}
                    <span className="text-ink-muted">
                      ({relative(me.last_login_at)})
                    </span>
                  </>
                ) : (
                  "—"
                )}
              </dd>
            </dl>
          </Card>

          <SessionsCard className="scroll-mt-6" />
          <NotificationsCard className="scroll-mt-6" />
          <NoticeChannelsCard className="scroll-mt-6" />

          {pairsPhones && (
            <p className="text-sm" data-testid="pair-a-phone">
              <Link href="/account/devices">Pair a phone</Link>{" "}
              <span className="text-ink-muted">
                with this installation: it then reaches it through the relay,
                signed in as you.
              </span>
            </p>
          )}

          {personal && (
            <p className="text-sm" data-testid="passkeys-link">
              <Link href="/account/passkeys">Passkeys</Link>{" "}
              <span className="text-ink-muted">
                sign you in through the relay with your device&apos;s screen
                lock.
              </span>
            </p>
          )}

          <AccessTokensCard className="scroll-mt-6" />

          <MyLinkedAccountsCard className="scroll-mt-6" />

          <MyConnectorSecretsCard className="scroll-mt-6" />

          <MyLentSubscriptionCard
            organisations={organisations}
            className="scroll-mt-6"
          />

          <StandingAcceptanceCard
            org={org}
            id={STANDING_ACCEPTANCE}
            className="scroll-mt-6"
          />

          <div className="grid gap-4 lg:grid-cols-2">
            <Card
              title={t("shell.accountPage.roles")}
              id="roles"
              className="scroll-mt-6"
            >
              {groups.map((group) => (
                <div key={group.org ?? "platform"} className="mt-3 first:mt-0">
                  {group.org !== null && (
                    <p className="text-xs font-medium text-ink" data-verbatim>
                      {group.org}
                    </p>
                  )}
                  <ul
                    aria-label={
                      group.org
                        ? t("shell.accountPage.rolesIn", { org: group.org })
                        : t("shell.accountPage.yourRoles")
                    }
                    className="space-y-1 text-xs text-ink-muted"
                  >
                    {group.lines.map((line) => (
                      <li key={line.scope} data-testid="membership">
                        <span data-verbatim>{line.scope}</span> :{" "}
                        <span
                          className="font-mono"
                          title={roleLabel(line.role, t)}
                        >
                          {line.role}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </Card>

            <Card
              title={t("shell.accountPage.preferences")}
              info={t("shell.accountPage.keptHere")}
              id="preferences"
              className="scroll-mt-6"
            >
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <span className="text-ink-muted">
                  {t("shell.accountPage.theme")}
                </span>
                <ThemePicker />
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
                <span className="text-ink-muted">
                  {t("shell.language.label")}
                </span>
                <LanguagePicker />
              </div>
            </Card>
          </div>
        </div>
      </div>
    </div>
  );
}
