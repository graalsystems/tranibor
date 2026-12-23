// SPDX-License-Identifier: Apache-2.0
"use client";

import type { AutomationDelegation } from "@tranibor/contracts/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Badge, Button, LEGENDE, type Tone } from "@/components/ui";
import { automationConsentOutcome, assistantsApi, offlineConsentUrl, withoutDelegationConsentOutcome } from "@/lib/assistants-api";
import { fullDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { Refusal } from "./refusal";
import { RenewAgreement } from "./renew-agreement";
import { ScheduleRefused } from "./schedule-refused";

export const delegationKey = (artifact: string) => ["artifact-delegation", artifact];

const STATE_TONES: Record<AutomationDelegation["state"], Tone> = { not_needed: "neutral", none: "warn", active: "ok", expired: "warn", suspended: "danger" };

/**
 * As whom a scheduled run of the automation reads, and the owner's agreement to its reads in their name (S102-12, ADR
 * 0338 §2, §4): each connector's reads said in the person's name or as the connector's own account, the state of the
 * agreement (none, active until a date, expired, or not holding and why), and the gesture that fixes it. Agreeing may
 * go through the identity provider (`offline_consent_required`) and come back here, which is said once. Kept apart
 * from the schedule's form: it reads its own route and draws nothing when that route has nothing to say.
 */
export function ReadsInYourName({ artifact }: { artifact: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const read = useQuery({ queryKey: delegationKey(artifact), queryFn: () => assistantsApi.artifactDelegation(artifact), retry: false });
  // Back from the identity provider: what it answered, said once.
  const [arrived] = useState(() => (typeof window === "undefined" ? null : automationConsentOutcome(window.location.search, artifact)));
  useEffect(() => {
    if (!arrived) return;
    window.history.replaceState(window.history.state, "", withoutDelegationConsentOutcome(window.location.href));
  }, [arrived]);
  const refresh = () => Promise.all([client.invalidateQueries({ queryKey: delegationKey(artifact) }), client.invalidateQueries({ queryKey: ["artifact-recipe", artifact] })]);
  const agree = useMutation({
    mutationFn: (shown: AutomationDelegation) => assistantsApi.agreeArtifactDelegation(artifact, { version: shown.version, agree_to: shown.agree_to ?? [] }),
    onSuccess: refresh,
    onError: (cause) => {
      // The provider issues the offline token only to a person who agrees at the provider: go there.
      const consent = offlineConsentUrl(cause);
      if (consent) window.location.assign(consent);
    },
  });
  const revoke = useMutation({ mutationFn: () => assistantsApi.revokeArtifactDelegation(artifact), onSuccess: refresh });
  const shown = read.data;
  if (!shown || !Array.isArray(shown.reads) || shown.reads.length === 0) return null;
  const failed = (agree.error && !offlineConsentUrl(agree.error) ? agree.error : null) ?? revoke.error;
  const refused = arrived && !arrived.agreed ? arrived.reason || t("shell.automation.delegation.refused") : null;
  // S108-02: nothing is agreed to for a schedule that could not be set; the schedule's form says why.
  const blocked = (shown.refused_reads ?? []).length > 0;
  return (
    <div className="space-y-2" data-testid="automation-delegation" data-state={shown.state}>
      <h3 className={LEGENDE}>{t("shell.automation.delegation.title")}</h3>
      <ul className="space-y-1 text-sm">
        {shown.reads.map((one) => (
          <li key={`${one.connector}/${one.identity}`} data-testid={`reads-${one.connector}-${one.identity}`}>
            <span className="font-medium text-ink" data-verbatim>
              {one.connector}
            </span>{" "}
            <span className="text-ink-muted">
              {t(one.identity === "person" ? "shell.automation.delegation.inYourName" : "shell.automation.delegation.asTheConnector", { operations: one.operations.join(", ") })}
            </span>
          </li>
        ))}
      </ul>
      {shown.state !== "not_needed" && (
        <p className="flex flex-wrap items-baseline gap-2 text-sm" data-testid="automation-delegation-state">
          <Badge tone={STATE_TONES[shown.state]}>{t(`shell.automation.delegation.state.${shown.state}`)}</Badge>
          <span className="text-xs text-ink-muted">
            {shown.state === "active" && shown.expires_at
              ? t(shown.bounded_by === "identity_provider" ? "shell.automation.delegation.untilProvider" : "shell.automation.delegation.until", { when: fullDate(shown.expires_at) })
              : shown.state === "none"
                ? t("shell.automation.delegation.none")
                : shown.reason}
          </span>
        </p>
      )}
      {arrived?.agreed && (
        <p role="status" className="text-xs text-ink-muted">
          {t("shell.automation.delegation.agreed")}
        </p>
      )}
      {agree.isSuccess && agree.variables.state === "active" && (
        <p role="status" className="text-xs text-ink-muted">
          {t("shell.automation.delegation.renewed")}
        </p>
      )}
      {refused ? (
        <p role="alert" className="text-xs text-danger-text">
          {refused}
        </p>
      ) : (
        failed && <Refusal error={failed} />
      )}
      {blocked && <ScheduleRefused id="agreement-refused" reads={shown.refused_reads ?? []} />}
      <div className="flex flex-wrap gap-2">
        {shown.state !== "not_needed" && shown.state !== "active" && (shown.agree_to ?? []).length > 0 && (
          <Button size="sm" tone="accent" disabled={agree.isPending || blocked} onClick={() => agree.mutate(shown)}>
            {t("shell.automation.delegation.agree", { reads: (shown.agree_to ?? []).join(", ") })}
          </Button>
        )}
        {shown.state === "active" && (shown.agree_to ?? []).length > 0 && <RenewAgreement shown={shown} pending={agree.isPending || blocked} onRenew={() => agree.mutate(shown)} />}
        {shown.delegation && shown.state !== "not_needed" && shown.state !== "none" && (
          <Button size="sm" disabled={revoke.isPending} onClick={() => revoke.mutate()}>
            {t("shell.automation.delegation.revoke")}
          </Button>
        )}
      </div>
    </div>
  );
}
