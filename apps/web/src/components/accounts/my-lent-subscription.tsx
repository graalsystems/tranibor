// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { InfoTip } from "@/components/info-tip";
import { Alert, Badge, Button, Card, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  lentSubscriptionsKey,
  useMyLentSubscriptions,
  type LentInOrganisation,
} from "@/lib/lent-subscriptions-query";
import type { LentSubscriptionChoice, MyLentSubscription } from "@/lib/types";
import { AiAccountCheck } from "./ai-account-check";
import { AiAccountUsage } from "./ai-account-usage";
import { AiAccountChoice, complete, firstChoice, sameChoice } from "./ai-account-choice";

/** The name a person knows a provider's subscription by. */
const SUBSCRIPTIONS: Record<string, string> = { anthropic: "Claude" };

/**
 * My account of one provider in one organisation (ADR 0297, ADR 0303): whether it is connected and since when,
 * how full its plan is and what my runs used (ADR 0304), a box to paste the token the provider's own sign-in
 * printed, where it serves, what follows when it stops
 * answering, and a way to withdraw it. The token goes to the API once: nothing here holds it beyond the box, no
 * route returns it, and the box is empty again after it left.
 */
function Subscription({
  org,
  named,
  open,
  inProjects,
  projects,
  state,
}: {
  org: string;
  named: boolean;
  /** Whether one can be lent here now; false leaves only Withdraw. */
  open: boolean;
  inProjects: LentInOrganisation["inProjects"];
  projects: LentInOrganisation["projects"];
  state: MyLentSubscription;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sealed, setSealed] = useState(false);
  const subscription = SUBSCRIPTIONS[state.provider] ?? state.provider;
  const token = value.trim();
  const stored = firstChoice(state.choice, inProjects);
  const [picked, setPicked] = useState<LentSubscriptionChoice | null>(null);
  const choice = picked ?? stored;
  const changed = picked !== null && !sameChoice(picked, stored);
  const [chosen, setChosen] = useState(false);
  const tokenId = useId();
  const tokenFor = t("shell.lentSubscription.tokenFor", {
    subscription: named ? `${subscription} (${org})` : subscription,
  });

  /** One gesture on this account, then the list read again. */
  async function send(gesture: () => Promise<unknown>, done: () => void) {
    setBusy(true);
    setError(null);
    setSealed(false);
    setChosen(false);
    try {
      await gesture();
      done();
      await client.invalidateQueries({ queryKey: lentSubscriptionsKey(org) });
      setPicked(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  const check = () => api.checkMyLentSubscription(state.provider, org);
  /** Connected, it is checked once, so that a token that does not work is known now and not at the first run. */
  const lend = () =>
    send(
      async () => {
        await api.lendMySubscription(state.provider, org, token, choice);
        await check().catch(() => undefined); // it is connected all the same, and Check is there
      },
      () => {
        setValue("");
        setSealed(true);
      },
    );
  const choose = () =>
    send(
      () => api.chooseMyLentSubscription(state.provider, org, choice),
      () => setChosen(true),
    );

  return (
    <li
      className="space-y-3 border-t border-line pt-3 first:border-t-0 first:pt-0"
      data-testid={`lent-subscription-${org}-${state.provider}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-ink" data-verbatim>
          {subscription}
          {named ? ` (${org})` : ""}
        </span>
        {state.lent ? (
          <Badge tone="ok">
            {t("shell.lentSubscription.lentSince", {
              when: shortDate(state.updated_at),
            })}
          </Badge>
        ) : (
          <Badge tone="neutral">{t("shell.lentSubscription.notLent")}</Badge>
        )}
      </div>
      {!open && <p className="text-xs text-ink-muted">{t("shell.lentSubscription.closed")}</p>}
      {state.stopped && (
        <Alert tone="warn">
          {t(
            state.stopped.reason === "subscription_limit"
              ? "shell.aiAccounts.stopped.limit"
              : "shell.aiAccounts.stopped.signedOut",
            { when: shortDate(state.stopped.at) },
          )}
        </Alert>
      )}
      {state.usage && (
        <AiAccountUsage
          subscription={subscription}
          usage={state.usage}
          reserve={state.choice?.reserve_percent ?? 0}
        />
      )}
      {open && state.lent && (
        <AiAccountCheck
          subscription={subscription}
          check={state.check ?? null}
          busy={busy}
          onCheck={() => void send(check, () => undefined)}
        />
      )}
      {open && (
        <AiAccountChoice
          org={org}
          subscription={subscription}
          choice={choice}
          inProjects={inProjects}
          projects={projects}
          onChange={(next) => {
            setPicked(next);
            setChosen(false);
          }}
        />
      )}
      {open && state.lent && (
        <Button size="sm" disabled={busy || !changed || !complete(choice)} onClick={() => void choose()}>
          {t("shell.aiAccounts.save")}
        </Button>
      )}
      {chosen && <Alert tone="ok">{t("shell.aiAccounts.saved")}</Alert>}
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (open && token && complete(choice)) void lend();
        }}
      >
        {open && (
          <>
            <div className="flex w-full max-w-sm flex-col gap-1">
              <span className="flex items-center gap-1">
                <label htmlFor={tokenId} className="text-xs text-ink-muted">
                  {tokenFor}
                </label>
                <InfoTip label={t("shell.infoTip.about", { title: tokenFor })}>
                  {t("shell.lentSubscription.tokenHelp")}
                </InfoTip>
              </span>
              <Input
                id={tokenId}
                type="password"
                autoComplete="off"
                spellCheck={false}
                value={value}
                onChange={(event) => setValue(event.target.value)}
              />
            </div>
            <Button type="submit" size="sm" tone="primary" disabled={busy || !token || !complete(choice)}>
              {state.lent ? t("shell.lentSubscription.replace") : t("shell.lentSubscription.lend")}
            </Button>
          </>
        )}
        {state.lent && (
          <ConfirmedGesture
            question={t("shell.lentSubscription.withdrawQuestion", {
              subscription,
            })}
            confirmer={t("shell.lentSubscription.withdraw")}
            action={async () => {
              await api.withdrawMySubscription(state.provider, org);
              setSealed(false);
              await client.invalidateQueries({
                queryKey: lentSubscriptionsKey(org),
              });
            }}
          >
            {t("shell.lentSubscription.withdraw")}
          </ConfirmedGesture>
        )}
      </form>
      {sealed && <Alert tone="ok">{t("shell.lentSubscription.sealed")}</Alert>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

/**
 * My AI accounts (ADR 0303): where I say that the runs I am responsible for may run on the platform's own
 * runners with my own model subscription, which of them, whether Ask answers me on it, and take it back. There only where the deployment serves it, or
 * where I still have one sealed from a time it did, which I can then only withdraw: a 404 of the route, or no
 * answer yet, shows nothing, and no error.
 */
export function MyLentSubscriptionCard({
  organisations,
  className,
}: {
  organisations: readonly string[];
  className?: string;
}) {
  const { t } = useMessages();
  const answered = useMyLentSubscriptions(organisations);
  if (answered.length === 0) return null;
  return (
    <Card
      title={t("shell.lentSubscription.title")}
      info={t("shell.lentSubscription.intro")}
      id="lent-subscription"
      className={className}
    >
      <ul className="space-y-3">
        {answered.flatMap(({ org, open, items, inProjects, projects }) =>
          items.map((state) => (
            <Subscription
              key={`${org}/${state.provider}`}
              org={org}
              named={answered.length > 1}
              open={open}
              inProjects={inProjects}
              projects={projects}
              state={state}
            />
          )),
        )}
      </ul>
    </Card>
  );
}
