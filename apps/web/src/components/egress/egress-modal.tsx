// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { richMessage } from "@/components/admin/rich-message";
import { Alert, Badge, Button, Code, Drawer } from "@/components/ui";
import {
  approversOf,
  ceilingLine,
  familyLabel,
  hostLabel,
  needsPlatformChange,
  orgLine,
} from "@/lib/egress";
import { translate, useMessages } from "@/lib/i18n";
import type { EgressVerdict } from "@/lib/types";

/** What Tranibor can and cannot do about the cluster's network, said plainly (ADR 0066 §7). */
export const HONEST_SENTENCE = translate("en", "admin.egressModal.honest");

export interface EgressModalProps {
  open: boolean;
  verdicts: EgressVerdict[];
  /** What the person was doing: "Install the Notion MCP server". Names the primary action. */
  gesture?: string;
  busy?: boolean;
  error?: string | null;
  /** An administrator: open the hosts and carry on, in one call. */
  onAllow: () => void;
  /** Anyone else: file the request. */
  onRequest: () => void;
  onClose: () => void;
}

/**
 * The network access modal: each host the add needs with its two states (this organisation, the
 * platform's network), who can allow it, the change the platform team must make when the cluster's
 * network also needs one, and the one gesture that fits the person looking.
 */
export function EgressModal({
  open,
  verdicts,
  gesture,
  busy,
  error,
  onAllow,
  onRequest,
  onClose,
}: EgressModalProps) {
  const { t } = useMessages();
  const honest = t("admin.egressModal.honest");
  const canAllow = verdicts.length > 0 && verdicts.every((v) => v.can_allow);
  const approvers = approversOf(verdicts);
  const changes = verdicts.filter(
    (v) => v.platform_change.needed && v.platform_change.snippet,
  );
  const platform = needsPlatformChange(verdicts);
  const hosts = verdicts.map(hostLabel).join(", ");
  return (
    <Drawer open={open} onClose={onClose} title={t("admin.egressModal.title")}>
      <div className="space-y-4 text-sm" data-testid="egress-modal">
        <p className="text-ink-muted">
          {gesture
            ? t(
                verdicts.length === 1
                  ? "admin.egressModal.introGestureOne"
                  : "admin.egressModal.introGestureMany",
                {
                  gesture: gesture.charAt(0).toLowerCase() + gesture.slice(1),
                },
              )
            : t(
                verdicts.length === 1
                  ? "admin.egressModal.introOne"
                  : "admin.egressModal.introMany",
              )}
        </p>
        <ul className="space-y-3" data-testid="egress-hosts">
          {verdicts.map((v) => (
            <li
              key={`${v.host}:${v.port}:${v.used_by}`}
              className="space-y-1 rounded-md border border-line p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Code>{hostLabel(v)}</Code>
                <Badge tone="neutral">
                  {t("admin.egressModal.calledBy", {
                    family: familyLabel(v.used_by),
                  })}
                </Badge>
              </div>
              <dl className="grid gap-x-3 gap-y-1 text-xs sm:grid-cols-[auto_1fr]">
                <dt className="text-ink-muted">
                  {t("admin.egressModal.thisOrg")}
                </dt>
                <dd data-testid={`org-${v.host}`}>{orgLine(v)}</dd>
                <dt className="text-ink-muted">
                  {t("admin.egressModal.platformNetwork")}
                </dt>
                <dd data-testid={`ceiling-${v.host}`}>{ceilingLine(v)}</dd>
              </dl>
            </li>
          ))}
        </ul>

        {!canAllow && (
          <div className="space-y-1" data-testid="egress-approvers">
            <p className="font-medium">{t("admin.egressModal.onlyAdmin")}</p>
            {approvers.length > 0 ? (
              <ul className="list-disc pl-5 text-ink-muted">
                {approvers.map((a) => (
                  <li key={a.email}>
                    {a.display_name} · {a.email}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-ink-muted">{t("admin.egressModal.noAdmin")}</p>
            )}
            <p className="text-ink-muted">{t("admin.egressModal.askThem")}</p>
          </div>
        )}

        {platform && (
          <section className="space-y-2" data-testid="egress-platform">
            <h3 className="font-medium">
              {t("admin.egressModal.platformChange")}
            </h3>
            <Alert tone="warn">{`${honest} ${t("admin.egressModal.untilApplied", { hosts })}`}</Alert>
            {changes.map((v) => (
              <PlatformChangeBlock key={`${v.host}:${v.used_by}`} verdict={v} />
            ))}
            {changes.length === 0 && (
              <p className="text-ink-muted">
                {t("admin.egressModal.noTemplate", { hosts })}
              </p>
            )}
          </section>
        )}
        {!platform && <p className="text-xs text-ink-muted">{honest}</p>}

        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button type="button" onClick={onClose}>
            {t("admin.openTokens.cancel")}
          </Button>
          {canAllow ? (
            <Button
              type="button"
              tone="primary"
              disabled={busy}
              onClick={onAllow}
            >
              {t("admin.egressModal.allow")}
            </Button>
          ) : (
            <Button
              type="button"
              tone="primary"
              disabled={busy}
              onClick={onRequest}
            >
              {t("admin.egressModal.ask")}
            </Button>
          )}
        </div>
      </div>
    </Drawer>
  );
}

export function PlatformChangeBlock({ verdict }: { verdict: EgressVerdict }) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  const change = verdict.platform_change;
  return (
    <div className="space-y-1">
      {change.owner && (
        <p className="text-xs text-ink-muted">
          {richMessage(
            t("admin.egressModal.appliedBy", {
              owner: change.owner,
              family: familyLabel(verdict.used_by),
            }),
            {
              host: <Code>{hostLabel(verdict)}</Code>,
            },
          )}
        </p>
      )}
      <pre
        className="overflow-x-auto rounded-md border border-line bg-surface-sunken p-2 text-xs"
        data-testid="egress-snippet"
      >
        {change.snippet}
      </pre>
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          className="text-xs underline"
          onClick={() => {
            void navigator.clipboard
              ?.writeText(change.snippet ?? "")
              .then(() => setCopied(true));
          }}
        >
          {copied ? t("admin.egressModal.copied") : t("admin.egressModal.copy")}
        </button>
        {change.issue_url && (
          <a
            className="text-xs underline"
            href={change.issue_url}
            target="_blank"
            rel="noreferrer"
          >
            {t("admin.egressModal.openIssue")}
          </a>
        )}
      </div>
    </div>
  );
}
