// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button, buttonClasses } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi, type ArtifactHeadDetail } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/** The discussion a refusal names: `discussion_open` says which one is still the person's. */
function stillOpen(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const named = (error.problem as { discussion_id?: unknown }).discussion_id;
  return typeof named === "string" ? named : null;
}

/**
 * "Discuss this tool" on a tool's page (S102-19, ADR 0341 §4). Every make writes the next version of the artifact of
 * its name in its own discussion, so the discussion the artifact names (`origin`) is the one that wrote its current
 * revision; a copy taken from an offer names its own. While that is still a discussion of the person
 * (`origin_exists`), the page links to it. Otherwise it says so and offers a new discussion: the server moves the
 * tool to it, seeded with its recipe, and a revision made there is still the tool's next version. An artifact without
 * a recipe draws nothing.
 */
export function DiscussTool({ head }: { head: ArtifactHeadDetail }) {
  const { t } = useMessages();
  const router = useRouter();
  // The same query as the automation's page: the answer is shared, nothing is asked twice.
  const recipe = useQuery({ queryKey: ["artifact-recipe", head.id], queryFn: () => assistantsApi.artifactRecipe(head.id), retry: false });
  const offers = useQuery({ queryKey: ["artifact-offers", head.id], queryFn: () => assistantsApi.artifactOffers(head.id), retry: false });
  const start = useMutation({
    mutationFn: () => assistantsApi.startToolDiscussion(head.id),
    onSuccess: (started) => router.push(`/ask/${encodeURIComponent(started.discussion_id)}`),
    onError: (error) => {
      const open = stillOpen(error);
      if (open) router.push(`/ask/${encodeURIComponent(open)}`);
    },
  });
  if (!Array.isArray(recipe.data?.revisions) || recipe.data.revisions.length === 0) return null;
  const copy = Boolean(offers.data?.taken);
  return (
    <section aria-label={t("shell.discussTool.title")} data-testid="discuss-tool" className="space-y-2 rounded-md border border-line bg-surface p-4">
      <h2 className="text-sm font-semibold text-ink">{t("shell.discussTool.title")}</h2>
      {head.origin_exists ? (
        <>
          <p className="text-xs text-ink-muted">{t(copy ? "shell.discussTool.leadCopy" : "shell.discussTool.lead")}</p>
          <Link href={`/ask/${encodeURIComponent(head.origin)}`} className={buttonClasses("secondary", "sm")} data-testid="discuss-tool-open">
            {t("shell.discussTool.open")}
          </Link>
        </>
      ) : (
        <>
          <p role="status" className="text-xs text-ink-muted" data-testid="discuss-tool-gone">
            {t("shell.discussTool.gone")}
          </p>
          <Button size="sm" disabled={start.isPending} onClick={() => start.mutate()} data-testid="discuss-tool-start">
            {t("shell.discussTool.start")}
          </Button>
          {start.error && !stillOpen(start.error) && (
            <p role="alert" className="text-xs text-danger-text">
              {start.error instanceof Error ? start.error.message : String(start.error)}
            </p>
          )}
        </>
      )}
    </section>
  );
}
