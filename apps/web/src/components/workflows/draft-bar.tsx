// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Button, ErrorNote } from "@/components/ui";
import { useDraft } from "@/components/workflows/draft";
import { useMessages } from "@/lib/i18n";

/**
 * What waits to be published, whichever view it was done in (S21-06): the number of gestures, the
 * validation state, the last diff, undo, discard, publish: one single button for the three views.
 * If another version went by during the editing, the bar says so and lets one choose.
 */
export function DraftBar() {
  const { t } = useMessages();
  const draft = useDraft();
  const [message, setMessage] = useState<string | null>(null);
  if (draft.pending === 0 && !draft.error && !message) return null;
  const { conflict, validation } = draft;
  return (
    <div
      className="space-y-2 rounded border border-line border-l-2 border-l-primary bg-surface p-3"
      data-testid="draft"
    >
      {draft.pending > 0 && (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm">
            {draft.pending > 1
              ? t("workflow.draftBar.pendingMany", { count: draft.pending })
              : t("workflow.draftBar.pendingOne", { count: draft.pending })}
            {draft.resumed && (
              <span className="text-ink-muted">
                {t("workflow.draftBar.resumed")}
              </span>
            )}
            {validation.state === "running" && (
              <span className="text-ink-muted">
                {t("workflow.draftBar.validating")}
              </span>
            )}
            {validation.state === "current" && !draft.valid && (
              <span className="text-danger-text">
                {t("workflow.draftBar.invalid")}
              </span>
            )}
          </p>
          <span className="ml-auto inline-flex gap-2">
            <Button
              size="sm"
              onClick={() => void draft.undo()}
              disabled={draft.busy}
            >
              {t("workflow.draftBar.undo")}
            </Button>
            <ConfirmedGesture
              tonDuBouton="default"
              question={t(
                draft.pending > 1
                  ? "workflow.draftBar.discardQuestionMany"
                  : "workflow.draftBar.discardQuestionOne",
                {
                  count: draft.pending,
                  version: draft.definition.data?.version ?? "?",
                },
              )}
              confirmer={t("workflow.draftBar.discardConfirm")}
              action={draft.reload}
              disabled={draft.busy}
            >
              {t("workflow.draftBar.discard")}
            </ConfirmedGesture>
            <Button
              size="sm"
              tone="primary"
              onClick={() => void draft.publish().then(setMessage)}
              disabled={!draft.publishable || Boolean(conflict)}
            >
              {t("workflow.draftBar.publish", {
                version: (draft.definition.data?.version ?? 0) + 1,
              })}
            </Button>
          </span>
        </div>
      )}
      {validation.state === "unreachable" && (
        <ErrorNote>
          {t("workflow.draftBar.unreachable", { message: validation.message })}{" "}
          <button
            type="button"
            className="underline"
            onClick={draft.revalidate}
          >
            {t("workflow.draftBar.retry")}
          </button>
        </ErrorNote>
      )}
      {conflict && (
        <div
          className="space-y-2 rounded border border-warn p-2 text-sm"
          role="alert"
          data-testid="conflict"
        >
          <p>
            {t("workflow.draftBar.conflict", {
              read: conflict.readVersion,
              published: conflict.publishedVersion,
            })}
          </p>
          <span className="inline-flex gap-2">
            <Button
              size="sm"
              onClick={() => void draft.reload()}
              disabled={draft.busy}
            >
              {t("workflow.draftBar.reload", {
                version: conflict.publishedVersion,
              })}
            </Button>
            <Button
              size="sm"
              tone="danger"
              onClick={() => void draft.overwrite().then(setMessage)}
              disabled={draft.busy || !draft.valid}
            >
              {t("workflow.draftBar.overwrite", {
                version: conflict.publishedVersion,
              })}
            </Button>
          </span>
        </div>
      )}
      {draft.notices.map((notices) => (
        <p key={notices} className="text-sm text-warn">
          {notices}
        </p>
      ))}
      {draft.errors.map((issue, index) => (
        <ErrorNote key={index}>{issue.message}</ErrorNote>
      ))}
      {draft.lastDiff && (
        <details>
          <summary className="cursor-pointer text-xs text-ink-muted">
            {t("workflow.draftBar.lastChange")}
          </summary>
          <pre
            className="mt-1 whitespace-pre-wrap break-all text-xs"
            data-testid="last-diff"
          >
            {draft.lastDiff}
          </pre>
        </details>
      )}
      {draft.error && <ErrorNote>{draft.error}</ErrorNote>}
      {message && (
        <p className="text-sm" role="status">
          {message}
        </p>
      )}
    </div>
  );
}
