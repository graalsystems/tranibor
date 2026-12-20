// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ToolOffer } from "@tranibor/contracts/api";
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
