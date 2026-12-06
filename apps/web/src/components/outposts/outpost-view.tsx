// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Extrait } from "@/components/integrations/panel";
import { Alert, Badge, Button, Card, Code, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { richMessage } from "@/components/admin/rich-message";
import {
  deploymentReadiness,
  OUTPOST_TONE,
  POLICY_FILE,
  policyLines,
  presence,
  refusalOf,
  stateLabel,
  type OutpostRefusal,
} from "@/lib/outposts";
import type { Outpost } from "@/lib/types";
import { OutpostCalls } from "./calls";
import { EnrolInstance } from "./enrol-instance";
import { InstallOutpost, usePlatformRelease } from "./install-outpost";
import { OutpostInstances } from "./instances";
import { OpenTokens } from "./open-tokens";
import { RefusalNote } from "./refusal";

/** While a person waits for the instance they are enrolling, its row is looked for every few seconds. */
const WAITING_MS = 5_000;

/**
 * One outpost: where it stands, its instances (a pending one is approved here, against its
 * fingerprint), how to install its daemon and enrol an instance (OR-1204-19), the door's keys its
 * policy file pins, and the recent calls routed to it.
 */
export function OutpostView({ org, slug }: { org: string; slug: string }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [waiting, setWaiting] = useState(false);
  const outpost = useQuery({
    queryKey: ["outpost", org, slug],
    queryFn: () => api.outpost(org, slug),
    refetchInterval: waiting ? WAITING_MS : false,
  });
  const instances = useQuery({
    queryKey: ["outpost-instances", org, slug],
    queryFn: () => api.outpostInstances(org, slug),
    refetchInterval: waiting ? WAITING_MS : false,
    // A person's own runner answers 403 `personal_outpost` here: its owner's machines are not read from this page.
    enabled: outpost.data?.personal === false,
  });
  // The list says what the deployment would refuse (S65-24): read once, and shared with the list's page.
  const deployment = useQuery({
    queryKey: ["outposts", org],
    queryFn: () => api.outposts(org),
  });
  const readiness = deploymentReadiness(deployment.data);
  const release = usePlatformRelease();
  const refresh = async () => {
    await client.invalidateQueries({ queryKey: ["outpost", org, slug] });
    await client.invalidateQueries({
      queryKey: ["outpost-instances", org, slug],
    });
    await client.invalidateQueries({
      queryKey: ["outpost-enrolments", org, slug],
    });
    await client.invalidateQueries({ queryKey: ["outposts", org] });
  };
  const current = outpost.data;
  return (
    <div className="space-y-4">
      <ReadState lecture={outpost} quoi={t("admin.outpost.reading")} />
      {current && (
        <>
          <Standing outpost={current} />
          <Summary org={org} outpost={current} onChange={refresh} />
          {current.personal && (
            <div data-testid="outpost-personal">
              <Alert tone="neutral" title={t("admin.outpost.personalTitle")}>
                {t("admin.outpost.personal")}
              </Alert>
            </div>
          )}
          {!current.personal && (
          <>
          <ReadState
            lecture={instances}
            quoi={t("admin.outpost.readingInstances")}
          />
          {instances.data && (
            <OutpostInstances
              org={org}
              slug={slug}
              revoked={current.status === "revoked"}
              instances={instances.data.items}
              onChange={refresh}
            />
          )}
          {current.status !== "revoked" && (
            <InstallOutpost outpost={current} release={release} />
          )}
          {current.status !== "revoked" && (
            <EnrolInstance
              org={org}
              slug={slug}
              release={release}
              unavailable={readiness.enrol}
              onIssued={() => {
                setWaiting(true);
                void client.invalidateQueries({
                  queryKey: ["outpost-enrolments", org, slug],
                });
              }}
              onDone={() => setWaiting(false)}
            />
          )}
          <OpenTokens org={org} slug={slug} />
          <KeysToPin outpost={current} />
          <OutpostCalls org={org} slug={slug} />
          </>
          )}
        </>
      )}
    </div>
  );
}

/** A paused or a revoked outpost says so before anything else: nothing is handed to it. */
function Standing({ outpost }: { outpost: Outpost }) {
  const { t } = useMessages();
  if (outpost.status === "paused") {
    return (
      <div data-testid="outpost-paused">
        <Alert tone="warn" title={t("admin.outpost.pausedTitle")}>
          {t("admin.outpost.paused")}
        </Alert>
      </div>
    );
  }
  if (outpost.status === "revoked") {
    return (
      <div data-testid="outpost-revoked">
        <Alert tone="danger" title={t("admin.outpost.revokedTitle")}>
          {t("admin.outpost.revoked")}
        </Alert>
      </div>
    );
  }
  return null;
}

function Summary({
  org,
  outpost,
  onChange,
}: {
  org: string;
  outpost: Outpost;
  onChange: () => Promise<void>;
}) {
  const client = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  const [refusal, setRefusal] = useState<OutpostRefusal | null>(null);
  const [busy, setBusy] = useState(false);
  const seen = presence(outpost);
  const { pending, active, revoked } = outpost.instances;

  async function resume() {
    setBusy(true);
    setRefusal(null);
    try {
      await api.resumeOutpost(org, outpost.slug);
      await onChange();
    } catch (cause) {
      setRefusal(refusalOf(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card
      title={outpost.display_name}
      verbatimTitle
      action={
        <Badge tone={OUTPOST_TONE[outpost.status]}>
          {stateLabel(outpost.status)}
        </Badge>
      }
      data-testid="outpost-summary"
    >
      <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
        <dt className="text-ink-muted">{t("admin.groups.slug")}</dt>
        <dd className="font-mono text-xs" data-verbatim>
          {outpost.slug}
        </dd>
        <dt className="text-ink-muted">{t("admin.outposts.presence")}</dt>
        <dd data-testid="outpost-presence">
          <Badge tone={seen.online ? "ok" : "neutral"} variant="plain">
            {seen.label}
          </Badge>
        </dd>
        <dt className="text-ink-muted">{t("admin.outposts.instances")}</dt>
        <dd>{t("admin.outpost.counts", { active, pending, revoked })}</dd>
        <dt className="text-ink-muted">{t("admin.outpost.endpoints")}</dt>
        <dd data-verbatim>{outpost.endpoints.join(", ") || "—"}</dd>
        <dt className="text-ink-muted">{t("admin.outpost.connectors")}</dt>
        <dd data-verbatim>{outpost.connectors.join(", ") || "—"}</dd>
        <dt className="text-ink-muted">{t("admin.outpost.epoch")}</dt>
        <dd>
          {outpost.epoch}{" "}
          <span className="text-xs text-ink-muted">
            {t("admin.outpost.epochNote")}
          </span>
        </dd>
        <dt className="text-ink-muted">{t("admin.outpost.created")}</dt>
        <dd>
          {shortDate(outpost.created_at)}
          {outpost.created_by && (
            <>
              {" "}
              {t("admin.openTokens.by")}{" "}
              <span data-verbatim>{outpost.created_by}</span>
            </>
          )}
        </dd>
      </dl>
      <div className="mt-4 flex flex-wrap items-start gap-2">
        {outpost.status === "active" && (
          <ConfirmedGesture
            ton="primary"
            question={t("admin.outpost.pauseQuestion", { slug: outpost.slug })}
            confirmer={t("admin.outpost.pauseConfirm")}
            action={async () => {
              await api.pauseOutpost(org, outpost.slug);
              await onChange();
            }}
          >
            {t("admin.outpost.pause")}
          </ConfirmedGesture>
        )}
        {outpost.status === "paused" && (
          <Button
            size="sm"
            tone="primary"
            onClick={() => void resume()}
            disabled={busy}
          >
            {t("admin.outpost.resume")}
          </Button>
        )}
        {outpost.status !== "revoked" && (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t("admin.outpost.revokeQuestion", { slug: outpost.slug })}
            confirmer={t("admin.outpost.revokeConfirm")}
            action={async () => {
              await api.revokeOutpost(org, outpost.slug);
              await onChange();
            }}
          >
            {t("admin.egress.revoke")}
          </ConfirmedGesture>
        )}
        <ConfirmedGesture
          tonDuBouton="danger"
          question={t("admin.outpost.deleteQuestion", { slug: outpost.slug })}
          confirmer={t("admin.outpost.deleteConfirm")}
          action={async () => {
            try {
              await api.deleteOutpost(org, outpost.slug);
            } catch (cause) {
              // The API's own sentence, with the connectors it names when the outpost is still in use.
              const said = refusalOf(cause);
              throw new Error(
                said.connectors.length > 0
                  ? `${said.detail} (${said.connectors.join(", ")})`
                  : said.detail,
              );
            }
            await client.invalidateQueries({ queryKey: ["outposts", org] });
            router.push("/admin/outposts");
          }}
        >
          {t("admin.group.delete")}
        </ConfirmedGesture>
      </div>
      {refusal && (
        <div className="mt-3">
          <RefusalNote refusal={refusal} />
        </div>
      )}
    </Card>
  );
}

/**
 * The door's origin and public keys, as the lines of the policy file that name and pin them: an outpost
 * dials no other origin and obeys no other key.
 */
function KeysToPin({ outpost }: { outpost: Outpost }) {
  const { t } = useMessages();
  return (
    <Card title={t("admin.enrol.keys")} data-testid="outpost-door-keys">
      {outpost.door_keys.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("admin.outpost.noKey")}</p>
      ) : (
        <div className="space-y-2 text-sm">
          <p className="text-ink-muted">
            {richMessage(t("admin.outpost.keysIntro"), {
              file: <Code>{POLICY_FILE}</Code>,
            })}
          </p>
          <Extrait
            code={policyLines(outpost.control_plane, outpost.door_keys)}
            testId="outpost-door-keys-line"
          />
        </div>
      )}
    </Card>
  );
}
