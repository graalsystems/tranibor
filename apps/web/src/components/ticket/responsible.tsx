// SPDX-License-Identifier: Apache-2.0
"use client";

import { MemberPicker } from "@/components/pickers/directory";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { canReassignRequests } from "@/lib/memberships";
import { holderName, isByDefault } from "@/lib/holder";
import type { WorkItemDto } from "@/lib/types";

/**
 * Who carries the work item, and what the caller may do about it (ADR 0247 §11): Take charge when nobody holds
 * it, or only the project's rule named someone who has not accepted (ADR 0403); Accept and Refuse to the person
 * offered it; Accept it myself to the person whose agreement accepted it (ADR 0404: their rights and their
 * machine are lent by hand only); Hand over and Release to the holder; Assign and Release to an organisation administrator. Which gestures are shown is a courtesy, never the rule: the API judges each
 * one (a holder who may not hold it, a closed item, a stale view are refused there and the refusal is shown).
 * Accepting is the person's own gesture from their own session: a 401 `step_up_required` goes back through the
 * identity provider like any decision (`request`).
 */
export function ResponsibleRow({ slug, item }: { slug: string; item: WorkItemDto }) {
  const { t } = useMessages();
  const queryClient = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api.me(), retry: false });
  const project = useQuery({ queryKey: ["project", slug], queryFn: () => api.project(slug) });
  const [refused, setRefused] = useState<string | null>(null);
  const [to, setTo] = useState("");
  const holder = item.responsible ?? null;
  const mine = Boolean(holder && me.data && holder.user_id === me.data.id);
  const admin =
    !!me.data && !!project.data?.org && canReassignRequests(me.data.memberships ?? [], project.data.org);
  const open = !item.closed_at && !item.redacted;
  const byDefault = isByDefault(holder);

  const done = async () => {
    setRefused(null);
    await Promise.all(
      [["item", item.id], ["timeline", item.id], ["items", slug]].map((queryKey) =>
        queryClient.invalidateQueries({ queryKey }),
      ),
    );
  };
  const run = (gesture: () => Promise<unknown>) => () =>
    gesture().then(done, (cause: unknown) =>
      setRefused(cause instanceof Error ? cause.message : t("project.item.refused")),
    );

  const who = !holder
    ? t("workflow.responsible.nobody")
    : holder.can_hold === false
      ? t("workflow.responsible.cannotHold", { name: holderName(holder) })
      : byDefault
        ? t("workflow.responsible.byDefault", { name: holderName(holder) })
      : holder.state === "offered"
        ? t("workflow.responsible.offeredTo", { name: holderName(holder) })
        : holder.agreed_in_advance_at
          ? t("workflow.responsible.inAdvance", {
              name: holderName(holder),
              when: shortDate(holder.agreed_in_advance_at),
            })
          : holder.accepted_by_token
            ? t("workflow.responsible.byToken", { name: holderName(holder) })
            : t("workflow.responsible.heldBy", { name: holderName(holder) });

  return (
    <>
      <dt className="text-ink-muted">{t("workflow.responsible.title")}</dt>
      <dd data-testid="responsible">
        <span data-verbatim>{who}</span>
        {open && (
          <span className="mt-1 flex flex-wrap items-start gap-2" data-testid="responsible-gestures">
            {(!holder || (byDefault && !mine)) && (
              <Button size="sm" onClick={run(() => api.claimWorkItem(item.id))}>
                {t("workflow.responsible.takeCharge")}
              </Button>
            )}
            {mine && holder?.state === "offered" && (
              <>
                <Button size="sm" tone="accent" onClick={run(() => api.acceptWorkItem(item.id))}>
                  {t("workflow.responsible.accept")}
                </Button>
                <ConfirmedGesture
                  question={t("workflow.responsible.refuseQuestion")}
                  confirmer={t("workflow.responsible.refuseConfirm")}
                  reason={{ label: t("workflow.responsible.reasonOptional"), maxLength: 2000 }}
                  action={(reason) => api.refuseWorkItem(item.id, reason || undefined)}
                  onDone={() => void done()}
                >
                  {t("workflow.responsible.refuse")}
                </ConfirmedGesture>
              </>
            )}
            {mine && (holder?.agreed_in_advance_at || holder?.accepted_by_token) && (
              <Button size="sm" onClick={run(() => api.acceptWorkItem(item.id))}>
                {t("workflow.responsible.acceptMyself")}
              </Button>
            )}
            {holder && (mine ? holder.state === "accepted" : admin) && (
              <ConfirmedGesture
                question={
                  <span className="flex flex-col gap-1">
                    <span>{t("workflow.responsible.handOverQuestion")}</span>
                    <MemberPicker
                      org={project.data?.org ?? ""}
                      by="email"
                      free
                      aria-label={t("workflow.responsible.handOverTo")}
                      placeholder={t("workflow.responsible.handOverTo")}
                      value={to}
                      onChange={setTo}
                    />
                  </span>
                }
                confirmer={t("workflow.responsible.handOverConfirm")}
                reason={{ label: t("workflow.responsible.handOverWhy"), required: true, maxLength: 2000 }}
                action={(reason) =>
                  to.trim()
                    ? api.offerWorkItem(item.id, { to: to.trim(), reason })
                    : Promise.reject(new Error(t("workflow.responsible.handOverTo")))
                }
                onDone={() => {
                  setTo("");
                  void done();
                }}
              >
                {mine ? t("workflow.responsible.handOver") : t("workflow.responsible.assign")}
              </ConfirmedGesture>
            )}
            {holder && !byDefault && (mine || admin) && (
              <ConfirmedGesture
                question={t("workflow.responsible.releaseQuestion")}
                confirmer={t("workflow.responsible.releaseConfirm")}
                reason={{
                  label: t("workflow.responsible.reasonOptional"),
                  required: !mine,
                  maxLength: 2000,
                }}
                action={(reason) => api.releaseWorkItem(item.id, reason || undefined)}
                onDone={() => void done()}
              >
                {t("workflow.responsible.release")}
              </ConfirmedGesture>
            )}
          </span>
        )}
        {refused && <ErrorNote>{refused}</ErrorNote>}
      </dd>
    </>
  );
}
