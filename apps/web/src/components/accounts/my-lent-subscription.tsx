// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorNote,
  Input,
} from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import {
  lentSubscriptionsKey,
  useMyLentSubscriptions,
} from "@/lib/lent-subscriptions-query";
import type { MyLentSubscription } from "@/lib/types";

/** The name a person knows a provider's subscription by. */
const SUBSCRIPTIONS: Record<string, string> = { anthropic: "Claude" };

/**
 * My subscription of one provider in one organisation (ADR 0297): whether I lent it and since when, a box to
 * paste the token the provider's own sign-in printed, and a way to withdraw it. The token goes to the API
 * once: nothing here holds it beyond the box, no route returns it, and the box is empty again after it left.
 */
function Subscription({
  org,
  named,
  open,
  state,
}: {
  org: string;
  named: boolean;
  /** Whether one can be lent here now; false leaves only Withdraw. */
  open: boolean;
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

  async function lend() {
    setBusy(true);
    setError(null);
    setSealed(false);
    try {
      await api.lendMySubscription(state.provider, org, token);
      setValue("");
      setSealed(true);
      await client.invalidateQueries({ queryKey: lentSubscriptionsKey(org) });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      className="space-y-2 border-t border-line pt-3 first:border-t-0 first:pt-0"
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
      {!open && (
        <p className="text-xs text-ink-muted">
          {t("shell.lentSubscription.closed")}
        </p>
      )}
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (open && token) void lend();
        }}
      >
        {open && (
          <>
            <Input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={value}
              onChange={(event) => setValue(event.target.value)}
              aria-label={t("shell.lentSubscription.tokenFor", {
                subscription: named ? `${subscription} (${org})` : subscription,
              })}
              className="max-w-sm"
            />
            <Button
              type="submit"
              size="sm"
              tone="primary"
              disabled={busy || !token}
            >
              {state.lent
                ? t("shell.lentSubscription.replace")
                : t("shell.lentSubscription.lend")}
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
 * My subscription (ADR 0297): where I say that the runs I am responsible for may run on the platform's own
 * runners with my own model subscription, and take it back. There only where the deployment serves it, or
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
      id="lent-subscription"
      className={className}
    >
      <p className="mb-3 text-xs text-ink-muted">
        {t("shell.lentSubscription.intro")}
      </p>
      <ul className="space-y-3">
        {answered.flatMap(({ org, open, items }) =>
          items.map((state) => (
            <Subscription
              key={`${org}/${state.provider}`}
              org={org}
              named={answered.length > 1}
              open={open}
              state={state}
            />
          )),
        )}
      </ul>
    </Card>
  );
}
