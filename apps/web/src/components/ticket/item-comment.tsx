// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useMayControlItems } from "@/components/ticket/may-control";

/** The API's `COMMENT_MAX`. */
const COMMENT_MAX = 10_000;

/** `randomUUID` exists in a secure context only; the console is also served over plain HTTP. */
const newKey = () =>
  globalThis.crypto?.randomUUID?.() ??
  `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

/**
 * A person's comment on a work item, open or ended (S63-83b), posted through its tracker. Offered to
 * whoever may control the project's work items; the API stays the judge, and its refusal is shown.
 */
export function ItemComment({
  slug,
  itemId,
  external,
}: {
  slug: string;
  itemId: string;
  /** The tracker is outside the platform: the comment is public there. */
  external: boolean;
}) {
  const { t } = useMessages();
  const queryClient = useQueryClient();
  const mayControl = useMayControlItems(slug);
  // Set once a comment was taken: the tracker's page when it was posted there, else empty.
  const [posted, setPosted] = useState<string | null>(null);
  // Kept while the same text is sent again after a failure: an answer lost on the way posts once (S63-83c).
  const sending = useRef<{ markdown: string; key: string } | null>(null);

  if (!mayControl) return null;
  const comment = t("ask.feedbackComment");

  return (
    <div className="mt-3 space-y-2 text-sm">
      {posted !== null && (
        <p role="status">
          {t("project.item.commentPosted")}{" "}
          {posted && (
            <a href={posted} target="_blank" rel="noreferrer">
              {t("partsB.whoWrites.openInTracker")}
            </a>
          )}
        </p>
      )}
      <ConfirmedGesture
        ton="primary"
        question={external ? t("ask.phrase.warning.comment_public") : comment}
        confirmer={t("ask.send")}
        reason={{
          label: comment,
          required: true,
          multiline: true,
          maxLength: COMMENT_MAX,
        }}
        action={async (markdown) => {
          setPosted(null);
          if (sending.current?.markdown !== markdown)
            sending.current = { markdown, key: newKey() };
          const taken = await api.createWorkItemComment(
            itemId,
            markdown,
            sending.current.key,
          );
          sending.current = null;
          setPosted((taken.posted_to_tracker && taken.url) || "");
          await queryClient.invalidateQueries({
            queryKey: ["timeline", itemId],
          });
        }}
      >
        {comment}
      </ConfirmedGesture>
    </div>
  );
}
