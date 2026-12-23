// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState, type FormEvent } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  EgressRuleFields,
  type RuleValues,
} from "@/components/egress/egress-rule-fields";
import {
  Alert,
  Badge,
  Button,
  buttonClasses,
  Card,
  Empty,
  ErrorNote,
  ReadState,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  boundsLine,
  egressNewHref,
  familyLabel,
  parsePorts,
  seenIn,
} from "@/lib/egress";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { EgressRule } from "@/lib/types";
import {
  LastCall,
  RuleOrigin,
  RuleUses,
  statusTone,
  stopsWith,
  useStatusLabel,
} from "@/components/egress/egress-rules-table";

/**
 * One host of the organisation's list (OR-1204-16): who asked, who decided, and, for an allowed host,
 * its ports, families and reason changed in place (`updateOrgEgressRule`) or the host revoked. A
 * request is approved or refused here too; a closed rule says so and links to opening the host again.
 */
export default function EgressRulePage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const { org } = useSession();
  const { t } = useMessages();
  const overview = useQuery({
    queryKey: ["egress", org],
    queryFn: () => api.orgEgress(org),
    enabled: !!org,
  });
  const data = overview.data;
  const rule = data
    ? [...data.rules, ...data.requests].find(
        (r) => r.id === decodeURIComponent(id),
      )
    : undefined;
  return (
    <div className="space-y-4">
      <Link href="/admin/egress" className="text-sm">
        ← {t("admin.egress.backToList")}
      </Link>
      <ReadState lecture={overview} quoi={t("admin.egress.readingRule")} />
      {data && !rule && <Empty>{t("admin.egress.notFound", { org })}</Empty>}
      {data && rule && (
        <RuleView
          key={`${rule.id}:${rule.decided_at ?? ""}`}
          org={org}
          rule={rule}
          canDecide={!!data.can_decide}
        />
      )}
    </div>
  );
}

function RuleView({
  org,
  rule,
  canDecide,
}: {
  org: string;
  rule: EgressRule;
  canDecide: boolean;
}) {
  const { t } = useMessages();
  const statusLabel = useStatusLabel();
  const router = useRouter();
  const client = useQueryClient();
  const [values, setValues] = useState<RuleValues>({
    ports: rule.ports.join(", "),
    usedBy: rule.used_by,
    reason: rule.reason ?? "",
  });
  const [problems, setProblems] = useState<string[]>([]);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const refresh = () => client.invalidateQueries({ queryKey: ["egress", org] });
  const bounds = boundsLine(rule);
  const editable = rule.status === "allowed" && canDecide;

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaved(false);
    const parsed = parsePorts(values.ports);
    const found = [...parsed.problems];
    if (parsed.ports.length === 0 && found.length === 0)
      found.push(t("admin.egress.noPort"));
    if (values.usedBy.length === 0) found.push(t("admin.egress.noFamily"));
    setProblems(found);
    if (found.length > 0) return;
    setBusy(true);
    try {
      await api.updateOrgEgressRule(org, rule.id, {
        ports: parsed.ports,
        used_by: values.usedBy,
        reason: values.reason.trim(),
      });
      setSaved(true);
      await refresh();
    } catch (cause) {
      setProblems([cause instanceof Error ? cause.message : String(cause)]);
    } finally {
      setBusy(false);
    }
  }

  async function decide(approve: boolean) {
    setProblems([]);
    try {
      await (approve
        ? api.approveOrgEgressRequest(org, rule.id, seenIn(rule))
        : api.refuseOrgEgressRequest(org, rule.id));
    } catch (cause) {
      setProblems([cause instanceof Error ? cause.message : String(cause)]);
    }
    await refresh();
  }

  return (
    <Card
      title={<span data-verbatim>{rule.host}</span>}
      action={<Badge tone={statusTone(rule.status)}>{statusLabel(rule.status)}</Badge>}
    >
      <div className="space-y-4" data-testid="egress-rule">
        {bounds && (
          <Alert tone="warn">
            {bounds}{" "}
            <Link href="/admin/egress/settings">
              {t("admin.egress.tabSettings")}
            </Link>
          </Alert>
        )}
        <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="text-ink-muted">{t("admin.egress.origin")}</dt>
          <dd>
            <RuleOrigin origin={rule.origin} />
          </dd>
          {(rule.last_called_at || rule.calls_recorded_since) && (
            <>
              <dt className="text-ink-muted">{t("admin.egress.lastCall")}</dt>
              <dd>
                <LastCall rule={rule} />
              </dd>
            </>
          )}
          {(rule.unused || !!rule.uses?.length) && (
            <>
              <dt className="text-ink-muted">{t("admin.egress.usedBy")}</dt>
              <dd>
                {rule.unused ? (
                  <span className="text-warn">{t("admin.egress.unusedWhy")}</span>
                ) : (
                  <RuleUses uses={rule.uses ?? []} max={20} />
                )}
              </dd>
            </>
          )}
          {rule.requested_by && (
            <>
              <dt className="text-ink-muted">{t("admin.egress.requestedBy")}</dt>
              <dd>
                {rule.requested_by}{" "}
                {rule.requested_at ? relative(rule.requested_at) : ""}
              </dd>
            </>
          )}
          {rule.decided_by && (
            <>
              <dt className="text-ink-muted">{t("admin.egress.decided")}</dt>
              <dd>
                {rule.decided_by}{" "}
                {rule.decided_at ? relative(rule.decided_at) : ""}
                {rule.decision_note ? ` — ${rule.decision_note}` : ""}
              </dd>
            </>
          )}
          {!editable && (
            <>
              <dt className="text-ink-muted">{t("admin.egress.portsField")}</dt>
              <dd>{rule.ports.join(", ")}</dd>
              <dt className="text-ink-muted">{t("admin.egress.calledBy")}</dt>
              <dd>{rule.used_by.map((f) => familyLabel(f)).join(", ")}</dd>
              <dt className="text-ink-muted">{t("admin.egress.reasonField")}</dt>
              <dd>{rule.reason}</dd>
            </>
          )}
        </dl>

        {editable && (
          <form
            className="max-w-2xl space-y-4"
            onSubmit={(event) => void save(event)}
          >
            <p className="text-xs text-ink-muted">{t("admin.egress.hostFixed")}</p>
            <EgressRuleFields
              values={values}
              onChange={(next) => {
                setSaved(false);
                setValues(next);
              }}
            />
            <div className="flex flex-wrap items-center gap-2">
              <Button type="submit" tone="primary" disabled={busy}>
                {t("admin.egress.save")}
              </Button>
              {saved && (
                <span className="text-xs text-ink-muted" aria-live="polite">
                  {t("admin.egress.saved")}
                </span>
              )}
            </div>
          </form>
        )}

        {problems.length > 0 && (
          <ErrorNote>
            <ul className="space-y-1">
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          </ErrorNote>
        )}

        {editable && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t("admin.egress.revokeConfirmOne", { host: rule.host }) + stopsWith([rule], t)}
            confirmer={t("admin.egress.revoke")}
            action={async () => {
              await api.revokeOrgEgressRule(org, rule.id);
              await refresh();
              router.push("/admin/egress");
            }}
          >
            {t("admin.egress.revokeOne")}
          </ConfirmedGesture>
        )}

        {rule.status === "allowed" && !canDecide && (
          <p className="text-sm text-ink-muted">
            {t("admin.egress.onlyAdmin", { org })}
          </p>
        )}

        {rule.status === "requested" && (
          <div className="space-y-2">
            <Alert tone="warn">{t("admin.egress.waitsDecision")}</Alert>
            {canDecide ? (
              <span className="flex gap-2">
                <Button tone="primary" onClick={() => void decide(true)}>
                  {t("admin.egress.approve")}
                </Button>
                <Button onClick={() => void decide(false)}>
                  {t("admin.egress.refuse")}
                </Button>
              </span>
            ) : (
              <p className="text-xs text-ink-muted">
                {t("admin.egress.adminDecides")}
              </p>
            )}
          </div>
        )}

        {(rule.status === "refused" || rule.status === "revoked") && (
          <div className="space-y-2">
            <p className="text-sm text-ink-muted">
              {t("admin.egress.closed", { status: statusLabel(rule.status) })}
            </p>
            <Link
              href={egressNewHref({
                hosts: [rule.host],
                reason: rule.reason ?? "",
                usedBy: rule.used_by,
                ports: rule.ports,
              })}
              className={buttonClasses("secondary", "md")}
            >
              {t("admin.egress.openAgain")}
            </Link>
          </div>
        )}
      </div>
    </Card>
  );
}
