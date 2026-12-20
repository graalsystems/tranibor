// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ToolOffer } from "@tranibor/contracts/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { buttonClasses, Button } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { artifactHref } from "./shared-with-me";
import { OfferTools } from "./tool-offers";

const OFFERED_KEY = ["tools-offered-to-me"];

/**
 * The tools offered to the person (S102-11, ADR 0338 §1): approved offers that name one of their groups, each with its
 * owner, description and the connectors it calls. Taking one makes an automation of the person's own, in their
 * personal space, from the offered revision with its values and no schedule; it opens at once. The person edits its
 * values and schedule and runs it, as themself, never its script. A take the person's connectors cannot carry is
 * refused with the server's sentence, naming them. Nothing is drawn when nothing is offered.
 */
export function OfferedTools() {
  const { t } = useMessages();
  const read = useQuery({ queryKey: OFFERED_KEY, queryFn: () => assistantsApi.toolsOfferedToMe(), retry: false });
  const items = read.data?.items ?? [];
  if (items.length === 0) return null;
  return (
    <section aria-label={t("shell.offeredTools.title")} data-testid="offered-tools" className="space-y-3 rounded-md border border-line bg-surface p-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold text-ink">{t("shell.offeredTools.title")}</h2>
        <p className="text-xs text-ink-muted">{t("shell.offeredTools.lead")}</p>
      </div>
      <ul className="space-y-3">
        {items.map((offer) => (
          <OfferedTool key={offer.id} offer={offer} />
        ))}
      </ul>
    </section>
  );
}

function OfferedTool({ offer }: { offer: ToolOffer }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const take = useMutation({
    mutationFn: () => assistantsApi.takeToolOffer(offer.id),
    onSuccess: async (taken) => {
      await client.invalidateQueries({ queryKey: OFFERED_KEY });
      router.push(artifactHref(taken.artifact_id));
    },
  });
  return (
    <li className="space-y-1 rounded border border-line p-3 text-sm" data-testid={`offered-tool-${offer.id}`}>
      <div className="font-medium">
        <span data-verbatim>{offer.title}</span>
        <span className="text-xs font-normal text-ink-muted"> · {t("shell.offeredTools.by", { owner: offer.owner, n: offer.version })}</span>
      </div>
      <p className="whitespace-pre-line text-xs" data-verbatim>
        {offer.description}
      </p>
      <OfferTools offer={offer} />
      {offer.taken_artifact_id ? (
        <Link href={artifactHref(offer.taken_artifact_id)} className={buttonClasses("secondary", "sm")}>
          {t("shell.offeredTools.open")}
        </Link>
      ) : (
        <Button tone="accent" size="sm" disabled={take.isPending} onClick={() => take.mutate()}>
          {t("shell.offeredTools.take")}
        </Button>
      )}
      {take.error && (
        <p role="alert" className="text-xs text-danger-text">
          {take.error instanceof ApiError || take.error instanceof Error ? take.error.message : String(take.error)}
        </p>
      )}
    </li>
  );
}
