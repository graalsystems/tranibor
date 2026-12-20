// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ToolOffer, ToolOfferReview } from "@tranibor/contracts/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { OfferState, OfferTools } from "@/components/person-artifacts/tool-offers";
import { Button, Code, Empty, ErrorNote, Input, LEGENDE } from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

const offersKey = (org: string) => ["tool-offers", org];

/** The fields of an offer's form, by name. */
function fieldsOf(offer: ToolOffer): string {
  const properties = offer.parameters?.properties;
  const names = properties && typeof properties === "object" ? Object.keys(properties) : [];
  return names.length > 0 ? names.join(", ") : "—";
}

/**
 * The tools members offered to groups (S102-11, ADR 0338 §1), pending first: an administrator reads each offer's
 * script, the operations it calls and its form, then approves it, for the digest of that script, or refuses it with a
 * reason. An approved offer is revoked here: every copy's schedule stops and its member is told why. Nothing in an
 * offer is a member's output: the script is its owner's, the values are the offer's defaults.
 */
export function ToolOffersAdmin({ org }: { org: string }) {
  const { t } = useMessages();
  const read = useQuery({ queryKey: offersKey(org), queryFn: () => api.toolOffers(org), retry: false });
  if (read.error) return <ErrorNote>{read.error instanceof Error ? read.error.message : String(read.error)}</ErrorNote>;
  if (!read.data) return null;
  return (
    <div className="space-y-3 text-sm" data-testid="tool-offers-admin">
      <p className="text-xs text-ink-muted">{t("admin.toolOffers.intro")}</p>
      {read.data.items.length === 0 ? (
        <Empty>{t("admin.toolOffers.none")}</Empty>
      ) : (
        <ul className="space-y-3">
          {read.data.items.map((offer) => (
            <OfferToDecide key={offer.id} org={org} offer={offer} />
          ))}
        </ul>
      )}
    </div>
  );
}

function OfferToDecide({ org, offer }: { org: string; offer: ToolOffer }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const decide = useMutation({
    mutationFn: (gesture: "approve" | "refuse" | "revoke") => {
      const body = { script_digest: offer.script_digest, reason: reason.trim() || null };
      if (gesture === "approve") return api.approveToolOffer(org, offer.id, body);
      if (gesture === "refuse") return api.refuseToolOffer(org, offer.id, body);
      return api.revokeToolOffer(org, offer.id, body);
    },
    onSuccess: async () => {
      setReason("");
      await client.invalidateQueries({ queryKey: offersKey(org) });
    },
  });
  const pending = offer.state === "pending";
  const revocable = offer.state === "approved" || offer.state === "withdrawn";
  return (
    <li className="space-y-2 rounded border border-line p-3" data-testid={`tool-offer-admin-${offer.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium" data-verbatim>
          {offer.title}
        </span>
        <OfferState offer={offer} />
        <span className="text-xs text-ink-muted">
          {t("admin.toolOffers.by", { owner: offer.owner, n: offer.version, date: shortDate(offer.created_at) })}
        </span>
      </div>
      <p className="text-xs text-ink-muted">{t("admin.toolOffers.groups", { names: offer.groups.join(", ") })}</p>
      <p className="whitespace-pre-line text-xs" data-verbatim>
        {offer.description}
      </p>
      <OfferTools offer={offer} />
      {offer.review && <OfferReview review={offer.review} />}
      <details>
        <summary className={LEGENDE}>{t("admin.toolOffers.script", { digest: offer.script_digest.slice(0, 19) })}</summary>
        <pre className="mt-1 max-h-80 overflow-auto rounded bg-surface-sunken p-2 text-xs" data-testid="tool-offer-script">
          <Code>{offer.script}</Code>
        </pre>
        {offer.parameters && <p className="mt-1 text-xs text-ink-muted">{t("admin.toolOffers.form", { names: fieldsOf(offer) })}</p>}
      </details>
      {(pending || revocable) && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="block grow space-y-1">
            <span className={LEGENDE}>{t("admin.toolOffers.reason")}</span>
            <Input value={reason} maxLength={500} onChange={(event) => setReason(event.target.value)} />
          </label>
          {pending && (
            <>
              <Button tone="primary" size="sm" disabled={decide.isPending} onClick={() => decide.mutate("approve")}>
                {t("admin.toolOffers.approve")}
              </Button>
              <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate("refuse")}>
                {t("admin.toolOffers.refuse")}
              </Button>
            </>
          )}
          {revocable && (
            <Button tone="danger" size="sm" disabled={decide.isPending} onClick={() => decide.mutate("revoke")}>
              {t("admin.toolOffers.revoke")}
            </Button>
          )}
        </div>
      )}
      {decide.error && (
        <p role="alert" className="text-xs text-danger-text">
          {decide.error instanceof Error ? decide.error.message : String(decide.error)}
        </p>
      )}
    </li>
  );
}

/** A figure of a replay, as it reads: a number as the console writes numbers, a text as it is, nothing as a dash. */
function figure(value: number | string | null | undefined): string {
  if (value == null) return "—";
  return typeof value === "number" ? value.toLocaleString() : value;
}

/**
 * What changed since the last approved revision of the same tool (S102-19, ADR 0341 §5), read before its script: each
 * revision's sentence (the assistant's, else what was asked for), the diff against the approved script as the server
 * computed it, and the figures of its last replay on the same data, when there is one. The server sends it to the
 * organisation's administrators only, on a pending offer.
 */
function OfferReview({ review }: { review: ToolOfferReview }) {
  const { t } = useMessages();
  const revisions = review.revisions ?? [];
  return (
    <section className="space-y-2 rounded bg-surface-sunken p-2 text-xs" data-testid="tool-offer-review" aria-label={t("admin.toolOffers.review")}>
      <h3 className={LEGENDE}>{t("admin.toolOffers.review")}</h3>
      <p className="text-ink-muted">
        {review.approved_version != null ? t("admin.toolOffers.sinceApproved", { n: review.approved_version }) : t("admin.toolOffers.firstOffer")}
      </p>
      {revisions.length > 0 && (
        <ul className="space-y-1" data-testid="tool-offer-revisions">
          {revisions.map((revision) => (
            <li key={revision.version}>
              <span className="font-medium">{t("admin.toolOffers.revisionNote", { n: revision.version })}</span>{" "}
              <span data-verbatim>{revision.summary ?? t("admin.toolOffers.asked", { question: revision.question })}</span>
            </li>
          ))}
        </ul>
      )}
      {review.diff != null && (
        <div className="space-y-1">
          <p className={LEGENDE}>{t("admin.toolOffers.diff")}</p>
          {review.diff === "" ? (
            <p className="text-ink-muted">{t("admin.toolOffers.noChange")}</p>
          ) : (
            <pre className="max-h-80 overflow-auto rounded bg-surface p-2" data-testid="tool-offer-diff">
              {review.diff.split("\n").map((line, index) => (
                <span
                  key={index}
                  className={line.startsWith("+") && !line.startsWith("+++") ? "block text-ok" : line.startsWith("-") && !line.startsWith("---") ? "block text-danger-text" : "block"}
                >
                  <Code>{line}</Code>
                </span>
              ))}
            </pre>
          )}
          {review.diff_truncated && <p className="text-ink-muted">{t("admin.toolOffers.diffTruncated")}</p>}
        </div>
      )}
      {review.replay ? (
        <div className="space-y-1">
          <p className={LEGENDE}>{t("admin.toolOffers.replay")}</p>
          <table className="w-full text-left" data-testid="tool-offer-replay">
            <thead>
              <tr>
                <th>{t("admin.toolOffers.figure")}</th>
                <th>{t("admin.toolOffers.before")}</th>
                <th>{t("admin.toolOffers.after")}</th>
                <th>{t("admin.toolOffers.difference")}</th>
              </tr>
            </thead>
            <tbody>
              {(review.replay.figures ?? []).map((one) => (
                <tr key={one.name}>
                  <td data-verbatim>{one.name}</td>
                  <td>{figure(one.before)}</td>
                  <td>{figure(one.after)}</td>
                  <td>{figure(one.difference)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-ink-muted">{t("admin.toolOffers.noReplay")}</p>
      )}
    </section>
  );
}
