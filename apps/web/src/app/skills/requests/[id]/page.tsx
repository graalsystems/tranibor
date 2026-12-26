// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { OrgPageHeader } from "@/components/org-page-header";
import { Refusal } from "@/components/skills/refusal";
import { SHARE_STATUS, useWhere } from "@/components/skills/share-requests";
import { SkillPreview, SkillRaw } from "@/components/skills/skill-contents";
import { Badge, Breadcrumbs, Button, Card, Empty, ErrorNote } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { decideSkillShareRequest, getSkillShareRequest } from "@/lib/scoped-skills-api";
import { useSession } from "@/lib/session";

/**
 * One request to share a skill: the whole text asked for, then the answer. Whoever may decide accepts or refuses
 * with a reason (`may_decide`, the server's); whoever asked withdraws.
 */
export default function ShareRequestPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t } = useMessages();
  const { org } = useSession();
  const client = useQueryClient();
  const where = useWhere();
  const request = useQuery({
    queryKey: ["skill-share", org, id],
    queryFn: () => getSkillShareRequest(org, id),
    enabled: !!org,
  });
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (!request.data)
    return request.error ? (
      <ErrorNote>{String(request.error)}</ErrorNote>
    ) : (
      <Empty>{t("agents.own.readingRequest")}</Empty>
    );
  const data = request.data;
  const files = data.files ?? {};
  const pending = data.status === "pending";

  async function decide(status: "accepted" | "refused" | "withdrawn", reason?: string) {
    const answer = await decideSkillShareRequest(org, id, { status, ...(reason ? { reason } : {}) });
    // Not read again: once decided, the request is no longer the decider's to read.
    client.setQueryData(["skill-share", org, id], { ...answer, files: data.files });
    for (const key of ["skill-shares", "own-skills", "own-skill", "skills"])
      await client.invalidateQueries({ queryKey: [key, org] });
  }

  async function accept() {
    setError(null);
    setBusy(true);
    try {
      await decide("accepted");
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/skills", label: t("agents.composition.skills") },
          { label: <span data-verbatim>{data.skill_name}</span> },
        ]}
      />
      <OrgPageHeader
        title={t("agents.own.requestTitle", { name: data.skill_name, where: where(data) })}
        eyebrow={`${t("agents.definition.version")} ${data.version}`}
        description={t("agents.own.askedBy", { who: data.asked_by ?? t("agents.own.someone") })}
      />
      <p className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={SHARE_STATUS[data.status].tone} dot={false}>
          {t(SHARE_STATUS[data.status].word)}
        </Badge>
        {data.reason && <span className="break-words text-ink-muted">{data.reason}</span>}
      </p>
      {data.message && (
        <blockquote className="whitespace-pre-wrap break-words border-l-2 border-line pl-3 text-sm" data-verbatim>
          {data.message}
        </blockquote>
      )}
      <Card title={t("agents.own.files")}>
        <div className="space-y-4">
          <SkillPreview files={files} onOpen={setPicked} />
          <SkillRaw files={files} selected={picked} onSelect={setPicked} />
        </div>
      </Card>
      {error !== null && <Refusal error={error} title="agents.own.notShared" />}
      {pending && (
        <div className="flex flex-wrap items-start gap-2">
          {data.may_decide ? (
            <>
              <Button tone="primary" disabled={busy} onClick={() => void accept()}>
                {t("agents.own.accept")}
              </Button>
              <ConfirmedGesture
                question={t("agents.own.refuseQuestion", { name: data.skill_name })}
                confirmer={t("agents.own.refuse")}
                reason={{ label: t("agents.own.reason"), required: true, maxLength: 2000 }}
                action={(reason) => decide("refused", reason)}
              >
                {t("agents.own.refuse")}
              </ConfirmedGesture>
            </>
          ) : (
            <ConfirmedGesture
              question={t("agents.own.withdrawQuestion", { name: data.skill_name })}
              confirmer={t("agents.own.withdraw")}
              action={() => decide("withdrawn")}
            >
              {t("agents.own.withdraw")}
            </ConfirmedGesture>
          )}
        </div>
      )}
    </div>
  );
}
