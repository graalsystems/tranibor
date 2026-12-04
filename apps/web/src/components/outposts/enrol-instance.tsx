// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Extrait } from "@/components/integrations/panel";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Alert, Button, Card, Code } from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { richMessage } from "@/components/admin/rich-message";
import {
  enrolCommand,
  POLICY_FILE,
  policyLines,
  refusalOf,
  type OutpostRefusal,
} from "@/lib/outposts";
import { dockerEnrol, helmEnrol } from "@/lib/outpost-install";
import type { OutpostEnrolmentCreated } from "@/lib/types";
import { RefusalNote } from "./refusal";

/**
 * Enrolling an instance: a single-use token, shown once, with what the operator of the outpost puts
 * in the policy file (the door's origin and the keys to pin) and the command to run there. The token
 * lives in this card's state only: closing it, or leaving the page, loses it for good, and the
 * platform keeps its digest.
 */
export function EnrolInstance({
  org,
  slug,
  release = null,
  unavailable = null,
  onIssued,
  onDone,
}: {
  org: string;
  slug: string;
  /** The release the platform runs (`0.30.4`): the image the Docker command names. */
  release?: string | null;
  /** Why the deployment would refuse a token (switched off, no signing key), said in place of the button. */
  unavailable?: string | null;
  /** A token is on screen: an instance is about to appear. */
  onIssued?: () => void;
  onDone?: () => void;
}) {
  const { t } = useMessages();
  const [issued, setIssued] = useState<OutpostEnrolmentCreated | null>(null);
  const [refusal, setRefusal] = useState<OutpostRefusal | null>(null);
  const [busy, setBusy] = useState(false);

  async function issue() {
    setBusy(true);
    setRefusal(null);
    try {
      setIssued(await api.createOutpostEnrolment(org, slug));
      onIssued?.();
    } catch (cause) {
      setRefusal(refusalOf(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={t("admin.enrol.title")} data-testid="outpost-enrol">
      <div className="space-y-3 text-sm">
        <p className="text-ink-muted">
          {richMessage(t("admin.enrol.intro"), {
            program: <Code>tranibor-outpost</Code>,
          })}
        </p>
        {!issued && unavailable && (
          <div data-testid="outpost-enrol-unavailable">
            <Alert tone="warn" title={t("admin.enrol.unavailable")}>
              {unavailable}
            </Alert>
          </div>
        )}
        {!issued && (
          <Button
            tone="primary"
            onClick={() => void issue()}
            disabled={busy || unavailable !== null}
          >
            {busy ? t("admin.enrol.creating") : t("admin.enrol.create")}
          </Button>
        )}
        {refusal && <RefusalNote refusal={refusal} />}
        {issued && (
          <div
            className="space-y-3 rounded border border-line border-l-2 border-l-accent bg-surface p-3"
            data-testid="outpost-enrolment"
          >
            <p className="text-xs text-ink-muted">{t("admin.enrol.copyNow")}</p>
            <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
              <dt className="text-ink-muted">{t("admin.openTokens.token")}</dt>
              <dd>
                <code
                  className="block break-all font-mono text-xs"
                  data-testid="outpost-enrolment-token"
                >
                  {issued.token}
                </code>
              </dd>
              <dt className="text-ink-muted">
                {t("admin.openTokens.expires")}
              </dt>
              <dd data-testid="outpost-enrolment-expiry">
                {shortDate(issued.expires_at)}{" "}
                <span className="text-xs text-ink-muted">
                  {t("admin.enrol.expiresIn", {
                    relative: relative(issued.expires_at),
                  })}
                </span>
              </dd>
              <dt className="text-ink-muted">{t("admin.enrol.origin")}</dt>
              <dd data-testid="outpost-enrolment-origin">
                {issued.control_plane ? (
                  <code className="break-all font-mono text-xs">
                    {issued.control_plane}
                  </code>
                ) : (
                  <span className="text-ink-muted">
                    {t("admin.enrol.noOrigin")}
                  </span>
                )}
              </dd>
              <dt className="text-ink-muted">{t("admin.enrol.keys")}</dt>
              <dd>
                <ul data-testid="outpost-enrolment-keys">
                  {issued.door_keys.map((key, index) => (
                    <li key={key}>
                      <code className="break-all font-mono text-xs">{key}</code>{" "}
                      <span className="text-xs text-ink-muted">
                        {index === 0
                          ? t("admin.enrol.signsNow")
                          : t("admin.enrol.announced")}
                      </span>
                    </li>
                  ))}
                </ul>
              </dd>
            </dl>
            <div className="space-y-1">
              <p>
                {richMessage(t("admin.enrol.step1"), {
                  file: <Code>{POLICY_FILE}</Code>,
                })}
              </p>
              <Extrait
                code={policyLines(issued.control_plane, issued.door_keys)}
                testId="outpost-policy-lines"
              />
            </div>
            <div className="space-y-1">
              <p>{t("admin.enrol.step2")}</p>
              <p className="text-xs text-ink-muted">
                {t("admin.enrol.withHelm")}
              </p>
              <Extrait
                code={helmEnrol(slug, issued.token)}
                testId="outpost-enrol-helm"
              />
              <p className="text-xs text-ink-muted">
                {t("admin.enrol.withDocker")}
              </p>
              <Extrait
                code={dockerEnrol(slug, release, issued.token)}
                testId="outpost-enrol-docker"
              />
              <p className="text-xs text-ink-muted">
                {t("admin.enrol.installed")}
              </p>
              <Extrait
                code={enrolCommand(issued.token)}
                testId="outpost-enrol-command"
              />
            </div>
            <p>{t("admin.enrol.step3")}</p>
            <div className="flex flex-wrap items-start gap-2">
              <Button
                size="sm"
                onClick={() => {
                  setIssued(null);
                  onDone?.();
                }}
              >
                {t("admin.enrol.done")}
              </Button>
              <ConfirmedGesture
                tonDuBouton="danger"
                question={t("admin.enrol.cancelQuestion")}
                confirmer={t("admin.openTokens.cancelConfirm")}
                action={async () => {
                  try {
                    await api.cancelOutpostEnrolment(org, slug, issued.id);
                  } catch (cause) {
                    throw new Error(refusalOf(cause).detail);
                  }
                  setIssued(null);
                  onDone?.();
                }}
              >
                {t("admin.enrol.cancel")}
              </ConfirmedGesture>
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
