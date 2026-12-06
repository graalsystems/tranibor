// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Badge,
  Button,
  Card,
  Code,
  Empty,
  Label,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { richMessage } from "@/components/admin/rich-message";
import {
  INSTANCE_TONE,
  instanceLabel,
  presence,
  refusalOf,
  type OutpostRefusal,
} from "@/lib/outposts";
import type { OutpostInstance } from "@/lib/types";
import { RefusalNote } from "./refusal";

/** An instance's id starts with its outpost's: the end is what tells two instances apart. */
function shortId(id: string): string {
  return id.length > 12 ? `…${id.slice(-12)}` : id;
}

/** What the instance said of itself at enrolment: kept as data, never interpreted. */
function facts(instance: OutpostInstance): string {
  return Object.entries(instance.facts)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, value]) => `${name} ${value}`)
    .join(", ");
}

/**
 * The outpost's instances, as the API lists them: pending ones first, because they are what waits
 * for a person. A pending instance is approved here, and only after the person has confirmed that
 * its fingerprint is the one the daemon printed on its own machine.
 */
export function OutpostInstances({
  org,
  slug,
  revoked,
  instances,
  onChange,
}: {
  org: string;
  slug: string;
  /** The outpost is revoked: nothing is approved any more. */
  revoked: boolean;
  instances: OutpostInstance[];
  onChange: () => Promise<void>;
}) {
  const { t } = useMessages();
  const pending = instances.filter((instance) => instance.status === "pending");
  const others = instances.filter((instance) => instance.status !== "pending");
  return (
    <Card title={t("admin.outposts.instances")} data-testid="outpost-instances">
      {instances.length === 0 && (
        <Empty title={t("admin.instances.emptyTitle")}>
          {t("admin.instances.empty")}
        </Empty>
      )}
      {pending.length > 0 && (
        <ul
          className="mb-4 space-y-3"
          aria-label={t("admin.instances.waiting")}
        >
          {pending.map((instance) => (
            <PendingInstance
              key={instance.id}
              org={org}
              slug={slug}
              instance={instance}
              blocked={revoked}
              onChange={onChange}
            />
          ))}
        </ul>
      )}
      {others.length > 0 && (
        <Table>
          <THead>
            <TR>
              <TH>{t("admin.accounts.instance")}</TH>
              <TH>{t("admin.outposts.status")}</TH>
              <TH>{t("admin.instances.fingerprint")}</TH>
              <TH>{t("admin.instances.program")}</TH>
              <TH>{t("admin.outposts.endpoints")}</TH>
              <TH>{t("admin.outposts.presence")}</TH>
              <TH align="right">{t("admin.instances.inFlight")}</TH>
              <TH>{t("admin.egress.decided")}</TH>
              <TH>
                <span className="sr-only">{t("admin.openTokens.actions")}</span>
              </TH>
            </TR>
          </THead>
          <TBody>
            {others.map((instance) => (
              <InstanceRow
                key={instance.id}
                org={org}
                slug={slug}
                instance={instance}
                onChange={onChange}
              />
            ))}
          </TBody>
        </Table>
      )}
    </Card>
  );
}

function PendingInstance({
  org,
  slug,
  instance,
  blocked,
  onChange,
}: {
  org: string;
  slug: string;
  instance: OutpostInstance;
  blocked: boolean;
  onChange: () => Promise<void>;
}) {
  const { t } = useMessages();
  const id = useId();
  // The fingerprint the person confirmed, not a tick: what is sent is what was on screen when they said so.
  const [confirmed, setConfirmed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<OutpostRefusal | null>(null);
  const compared = confirmed !== null && confirmed === instance.fingerprint;
  const said = facts(instance);

  async function approve() {
    if (!compared || confirmed === null) return;
    setBusy(true);
    setRefusal(null);
    try {
      await api.approveOutpostInstance(org, slug, instance.id, {
        fingerprint: confirmed,
      });
      await onChange();
    } catch (cause) {
      // A session that is too old is sent through the sign-in again by the API client, and comes back
      // to this page; anything else is the API's refusal, said here.
      setRefusal(refusalOf(cause));
      setBusy(false);
    }
  }

  return (
    <li
      className="space-y-3 rounded border border-line border-l-2 border-l-warn p-3 text-sm"
      data-testid={`pending-instance-${instance.id}`}
    >
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge tone={INSTANCE_TONE.pending}>{instanceLabel("pending")}</Badge>
        <span>
          {t("admin.instances.enrolled", {
            when: relative(instance.enrolled_at),
            version: instance.daemon_version,
          })}
        </span>
        <span className="font-mono text-xs text-ink-muted" title={instance.id}>
          {shortId(instance.id)}
        </span>
      </p>
      {said && (
        <p className="text-xs text-ink-muted">
          {t("admin.instances.saysOfItself")} <span data-verbatim>{said}</span>
        </p>
      )}
      <EnrolledWith instance={instance} />
      <div>
        <Label>{t("admin.instances.fingerprintLabel")}</Label>
        <code
          className="block break-all font-mono text-sm"
          data-testid="instance-fingerprint"
        >
          {instance.fingerprint}
        </code>
      </div>
      {blocked ? (
        <p className="text-xs text-ink-muted">
          {t("admin.instances.outpostRevoked")}
        </p>
      ) : (
        <>
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={compared}
              onChange={(event) =>
                setConfirmed(event.target.checked ? instance.fingerprint : null)
              }
            />
            <span>
              {richMessage(t("admin.instances.compared"), {
                command: <Code>tranibor-outpost enrol</Code>,
              })}
            </span>
          </label>
          <div className="flex flex-wrap items-start gap-2">
            <Button
              tone="primary"
              size="sm"
              onClick={() => void approve()}
              disabled={!compared || busy}
              aria-describedby={`${id}-rule`}
            >
              {busy
                ? t("admin.instances.approving")
                : t("admin.instances.approve")}
            </Button>
            <ConfirmedGesture
              tonDuBouton="danger"
              question={`${t("admin.instances.revokePending")} ${t("admin.instances.revokeFinal")}`}
              confirmer={t("admin.instances.revokeConfirm")}
              action={async () => {
                await api.revokeOutpostInstance(org, slug, instance.id);
                await onChange();
              }}
            >
              {t("admin.egress.revoke")}
            </ConfirmedGesture>
          </div>
          <p id={`${id}-rule`} className="text-xs text-ink-muted">
            {t("admin.instances.rule", {
              minutes: instance.approval_step_up_minutes,
            })}
          </p>
        </>
      )}
      {refusal && <RefusalNote refusal={refusal} />}
    </li>
  );
}

/** The token an instance enrolled with, and who issued it: what tells two pending instances apart besides what they say. */
function EnrolledWith({ instance }: { instance: OutpostInstance }) {
  const { t } = useMessages();
  if (!instance.enrolment_id) return null;
  return (
    <p className="text-xs text-ink-muted" data-testid="instance-enrolled-with">
      {t("admin.instances.enrolledWith")}{" "}
      <span className="font-mono" data-verbatim>
        {instance.enrolment_id}
      </span>
      {instance.enrolled_by && (
        <>
          {t("admin.instances.issuedBy")}{" "}
          <span data-verbatim>{instance.enrolled_by}</span>
        </>
      )}
    </p>
  );
}

function InstanceRow({
  org,
  slug,
  instance,
  onChange,
}: {
  org: string;
  slug: string;
  instance: OutpostInstance;
  onChange: () => Promise<void>;
}) {
  const { t } = useMessages();
  const seen = presence(instance);
  const said = facts(instance);
  const isRevoked = instance.status === "revoked";
  return (
    <TR data-testid={`instance-${instance.id}`}>
      <TD>
        <span className="font-mono text-xs" title={instance.id}>
          {shortId(instance.id)}
        </span>
        {said && (
          <span className="block text-xs text-ink-muted" data-verbatim>
            {said}
          </span>
        )}
      </TD>
      <TD>
        <Badge tone={INSTANCE_TONE[instance.status]}>
          {instanceLabel(instance.status)}
        </Badge>
      </TD>
      <TD className="font-mono text-xs whitespace-nowrap">
        {instance.fingerprint}
      </TD>
      <TD className="text-xs">
        {t("admin.instances.versionProtocol", {
          version: instance.daemon_version,
          protocol: instance.protocol,
        })}
      </TD>
      <TD className="text-xs" data-verbatim>
        {instance.endpoints.join(", ") || "—"}
      </TD>
      <TD>
        {isRevoked ? (
          <span className="text-xs text-ink-muted">—</span>
        ) : (
          <Badge tone={seen.online ? "ok" : "neutral"} variant="plain">
            {seen.label}
          </Badge>
        )}
      </TD>
      <TD align="right">{instance.in_flight}</TD>
      <TD className="text-xs">
        {isRevoked ? (
          <>
            {t("admin.instances.revokedOn", {
              date: shortDate(instance.revoked_at),
            })}
            {instance.revoked_by && (
              <>
                {" "}
                {t("admin.openTokens.by")}{" "}
                <span data-verbatim>{instance.revoked_by}</span>
              </>
            )}
          </>
        ) : (
          <>
            {t("admin.instances.approvedOn", {
              date: shortDate(instance.approved_at),
            })}
            {instance.approved_by && (
              <>
                {" "}
                {t("admin.openTokens.by")}{" "}
                <span data-verbatim>{instance.approved_by}</span>
              </>
            )}
          </>
        )}
      </TD>
      <TD>
        {!isRevoked && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={`${t("admin.instances.revokeThis")} ${t("admin.instances.revokeFinal")}`}
            confirmer={t("admin.instances.revokeConfirm")}
            action={async () => {
              await api.revokeOutpostInstance(org, slug, instance.id);
              await onChange();
            }}
          >
            {t("admin.egress.revoke")}
          </ConfirmedGesture>
        )}
      </TD>
    </TR>
  );
}
