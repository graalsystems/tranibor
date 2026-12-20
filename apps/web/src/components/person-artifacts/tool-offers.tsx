// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ArtifactOffers, TakenFrom, ToolOffer } from "@tranibor/contracts/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { GroupsPicker } from "@/components/pickers/directory";
import { Badge, Button, Field, LEGENDE, Textarea, type Tone } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";

const offersKey = (artifact: string) => ["artifact-offers", artifact];

/** What a refusal says, in the server's sentence when it gave one. */
function said(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
}

const TONES: Record<ToolOffer["state"], Tone> = {
  pending: "warn",
  approved: "ok",
  refused: "danger",
  withdrawn: "neutral",
  revoked: "danger",
};

/** An offer's state, in words. */
export function OfferState({ offer }: { offer: ToolOffer }) {
  const { t } = useMessages();
  return (
    <Badge tone={TONES[offer.state]} dot={false}>
      {t(`shell.toolOffers.state.${offer.state}` as MessageKey)}
    </Badge>
  );
}

/** The connectors and operations an offered revision calls, one line each. */
export function OfferTools({ offer }: { offer: ToolOffer }) {
  if (offer.tools.length === 0) return null;
  return (
    <ul className="list-disc pl-5 text-xs text-ink-muted">
      {offer.tools.map((tool) => (
        <li key={tool.connector}>
          <span className="font-medium text-ink">{tool.connector}</span>: {tool.operations.join(", ")}
        </li>
      ))}
    </ul>
  );
}

/**
 * The offers of an automation (S102-11, ADR 0338 §1), beside its page and apart from it. Its owner offers its current
 * revision to groups with a description; an administrator approves it, for the script they read, before anyone takes
 * it. The owner sees each offer's state, who took it and on which revision (never their runs or outputs), and withdraws
 * it. On a copy a member took, the page says which tool it follows and, when one is approved, that a newer revision is
 * offered: the member moves to it here, their values kept when they fit its form. An artifact without a recipe draws
 * nothing.
 */
export function ToolOffers({ artifact }: { artifact: string }) {
  const read = useQuery({ queryKey: offersKey(artifact), queryFn: () => assistantsApi.artifactOffers(artifact), retry: false });
  if (!read.data) return null;
  return read.data.taken ? <TakenTool artifact={artifact} taken={read.data.taken} /> : <OwnOffers artifact={artifact} offers={read.data} />;
}

function OwnOffers({ artifact, offers }: { artifact: string; offers: ArtifactOffers }) {
  const { t } = useMessages();
  return (
    <section aria-label={t("shell.toolOffers.title")} data-testid="tool-offers" className="space-y-4 rounded-md border border-line bg-surface p-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold text-ink">{t("shell.toolOffers.title")}</h2>
        <p className="text-xs text-ink-muted">{t("shell.toolOffers.lead")}</p>
      </div>
      {offers.items.length > 0 && (
        <ul className="space-y-3">
          {offers.items.map((offer) => (
            <OwnOffer key={offer.id} artifact={artifact} offer={offer} />
          ))}
        </ul>
      )}
      <OfferForm artifact={artifact} />
    </section>
  );
}

function OwnOffer({ artifact, offer }: { artifact: string; offer: ToolOffer }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const withdraw = useMutation({
    mutationFn: () => assistantsApi.withdrawToolOffer(artifact, offer.id),
    onSuccess: () => client.invalidateQueries({ queryKey: offersKey(artifact) }),
  });
  const open = offer.state === "pending" || offer.state === "approved";
  const takers = offer.takers ?? [];
  return (
    <li className="space-y-1 rounded border border-line p-3 text-sm" data-testid={`tool-offer-${offer.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{t("shell.toolOffers.revision", { n: offer.version })}</span>
        <OfferState offer={offer} />
        <span className="text-xs text-ink-muted">{t("shell.toolOffers.groups", { names: offer.groups.join(", ") })}</span>
      </div>
      {offer.reason && <p className="text-xs text-ink-muted">{t("shell.toolOffers.reason", { reason: offer.reason })}</p>}
      <p className="text-xs text-ink-muted" data-testid="tool-offer-takers">
        {takers.length === 0
          ? t("shell.toolOffers.takenByNobody")
          : t("shell.toolOffers.takenBy", {
              names: takers.map((taker) => t("shell.toolOffers.taker", { member: taker.member, n: taker.version })).join(", "),
            })}
      </p>
      {open && (
        <Button size="sm" disabled={withdraw.isPending} onClick={() => withdraw.mutate()}>
          {t("shell.toolOffers.withdraw")}
        </Button>
      )}
      {withdraw.error && (
        <p role="alert" className="text-xs text-danger-text">
          {said(withdraw.error)}
        </p>
      )}
    </li>
  );
}

/** The groups picked, blanks and repeats dropped. */
export function groupsOf(picked: string[]): string[] {
  return [...new Set(picked.map((g) => g.trim()).filter(Boolean))];
}

function OfferForm({ artifact }: { artifact: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const { org } = useSession();
  const [groups, setGroups] = useState<string[]>([]);
  const [description, setDescription] = useState("");
  const offer = useMutation({
    mutationFn: () => assistantsApi.offerArtifactTool(artifact, { groups: groupsOf(groups), description: description.trim() }),
    onSuccess: async () => {
      setGroups([]);
      setDescription("");
      await client.invalidateQueries({ queryKey: offersKey(artifact) });
    },
  });
  const ready = groupsOf(groups).length > 0 && description.trim().length > 0;
  return (
    <form
      className="space-y-2 text-sm"
      data-testid="tool-offer-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready) offer.mutate();
      }}
    >
      <Field label={t("shell.toolOffers.groupsLabel")}>
        {(props) => <GroupsPicker {...props} org={org} value={groups} onChange={setGroups} />}
      </Field>
      <label className="block space-y-1">
        <span className={LEGENDE}>{t("shell.toolOffers.descriptionLabel")}</span>
        <Textarea value={description} maxLength={2000} rows={3} onChange={(event) => setDescription(event.target.value)} />
      </label>
      <Button type="submit" tone="accent" size="sm" disabled={!ready || offer.isPending}>
        {t("shell.toolOffers.offer")}
      </Button>
      {offer.data && <p className="text-xs text-ink-muted">{t("shell.toolOffers.offered")}</p>}
      {offer.error && (
        <p role="alert" className="text-xs text-danger-text">
          {said(offer.error)}
        </p>
      )}
    </form>
  );
}

function TakenTool({ artifact, taken }: { artifact: string; taken: TakenFrom }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const follow = useMutation({
    mutationFn: (offer: string) => assistantsApi.followToolOffer(artifact, offer),
    onSuccess: () => client.invalidateQueries(),
  });
  const newer = taken.newer;
  return (
    <section aria-label={t("shell.toolOffers.takenTitle")} data-testid="taken-tool" className="space-y-3 rounded-md border border-line bg-surface p-4 text-sm">
      <h2 className="text-sm font-semibold text-ink">{t("shell.toolOffers.takenTitle")}</h2>
      <p className="text-xs text-ink-muted">
        {t("shell.toolOffers.takenLead", { owner: taken.offer.owner, title: taken.offer.title, n: taken.offer.version })}
      </p>
      {taken.revoked && (
        <p role="status" className="text-xs text-danger-text" data-testid="taken-tool-revoked">
          {t("shell.toolOffers.takenRevoked")}
        </p>
      )}
      {newer && !taken.revoked && (
        <div className="space-y-1" data-testid="taken-tool-newer">
          <p>{t("shell.toolOffers.newer", { n: newer.version, date: shortDate(newer.decided_at ?? newer.created_at) })}</p>
          <Button tone="accent" size="sm" disabled={follow.isPending} onClick={() => follow.mutate(newer.id)}>
            {t("shell.toolOffers.follow", { n: newer.version })}
          </Button>
        </div>
      )}
      {follow.data && (
        <p role="status" className="text-xs text-ink-muted" data-testid="taken-tool-followed">
          {follow.data.params_problem
            ? t("shell.toolOffers.followedFix", { n: follow.data.version, problem: follow.data.params_problem })
            : t("shell.toolOffers.followed", { n: follow.data.version })}
        </p>
      )}
      {follow.error && (
        <p role="alert" className="text-xs text-danger-text">
          {said(follow.error)}
        </p>
      )}
    </section>
  );
}
