// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { StopWithReason } from "@/components/activity/stop";
import { TokensAndCostPanel } from "@/components/spend/tokens-panel";
import { Button, Card, Empty, ErrorNote } from "@/components/ui";
import { installationId } from "@/lib/assistants";
import {
  assistantsApi,
  type Assistant,
  type AssistantStopResult,
} from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { rich } from "./rich";

/**
 * Stop the assistant, or resume it (S64-09d, ADR 0142 §4 bis). The stop asks why; the installation then
 * reads `suspended` whatever its readiness says, no new turn starts, and every turn in flight of its
 * conversations is cancelled, the conversations staying open to their people. The answer's count is
 * shown, with what could not be stopped now. While it is stopped, the page says who stopped it, when and
 * why, and offers Resume, which restarts nothing on its own. Both need `assistant:manage`, the right
 * this page is read with (`getAssistant`): a refusal is shown where the gesture was made.
 */
export function InstallationStop({
  org,
  assistant,
}: {
  org: string;
  assistant: Assistant;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [result, setResult] = useState<AssistantStopResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [resuming, setResuming] = useState(false);
  const refresh = () =>
    Promise.all([
      client.invalidateQueries({
        queryKey: ["installation", org, assistant.slug],
      }),
      client.invalidateQueries({ queryKey: ["installations", org] }),
    ]);
  const stopped = assistant.stopped ?? null;

  async function resume() {
    setError(null);
    setResuming(true);
    try {
      const answer = await assistantsApi.resume(org, assistant.slug);
      setResult(null);
      client.setQueryData(["installation", org, assistant.slug], answer);
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.stop.resumeRefused"),
      );
    } finally {
      setResuming(false);
    }
  }

  return (
    <Card
      title={
        stopped ? t("assistants.stop.stopped") : t("assistants.stop.title")
      }
      data-testid="assistant-stop"
    >
      <div className="space-y-3 text-sm">
        {stopped ? (
          <>
            <p role="status" data-testid="assistant-stopped">
              {rich(
                t("assistants.stop.stoppedBy", { at: shortDate(stopped.at) }),
                {
                  by: <span data-verbatim>{stopped.by}</span>,
                  reason: <span data-verbatim>{stopped.reason}</span>,
                },
              )}
            </p>
            <p className="text-ink-muted">
              {t("assistants.stop.whileStopped")}
            </p>
            {error && <ErrorNote>{error}</ErrorNote>}
            <Button
              tone="primary"
              size="sm"
              disabled={resuming}
              onClick={() => void resume()}
            >
              {t("assistants.common.resume")}
            </Button>
          </>
        ) : (
          <>
            <p className="text-ink-muted">{t("assistants.stop.intro")}</p>
            <StopWithReason
              question={
                <>
                  {rich(t("assistants.stop.question"), {
                    suspended: (
                      <strong>{t("assistants.stop.suspended")}</strong>
                    ),
                  })}
                </>
              }
              confirm={t("assistants.stop.title")}
              action={async (reason) => {
                const answer = await assistantsApi.stop(
                  org,
                  assistant.slug,
                  reason,
                );
                setResult(answer);
                await refresh();
              }}
            >
              {t("assistants.stop.stopEllipsis")}
            </StopWithReason>
          </>
        )}
        {result && (
          <div role="status" data-testid="assistant-stop-result">
            <p>
              {t(
                result.turns_cancelled === 1
                  ? "assistants.stop.cancelledOne"
                  : "assistants.stop.cancelledMany",
                {
                  count: result.turns_cancelled,
                },
              )}
            </p>
            {(result.not_stopped ?? []).length > 0 && (
              <>
                <p className="text-warn">{t("assistants.stop.notStopped")}</p>
                <ul className="list-disc pl-5 text-xs text-ink-muted">
                  {(result.not_stopped ?? []).map((item) => (
                    <li key={`${item.kind}-${item.id}`}>
                      <span data-verbatim>
                        {item.kind} {item.id}
                      </span>
                      : {item.detail}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

/**
 * What the assistant spent (S64-09d, ADR 0141 §1): the organisation's cost report narrowed to this
 * installation, its conversations' turns and its tasks, by model or by agent, in money or in tokens;
 * and its turns on the Activity screen. Narrowing needs the installation's id: an answer that does not
 * carry it is said, never replaced by the organisation's whole spend.
 */
export function InstallationSpend({ assistant }: { assistant: Assistant }) {
  const { t } = useMessages();
  const id = installationId(assistant);
  if (!id) {
    return (
      <Card
        title={t("assistants.stop.spendTitle")}
        data-testid="tokens-and-cost-unavailable"
      >
        <Empty>{t("assistants.stop.spendUnavailable")}</Empty>
      </Card>
    );
  }
  return (
    <div className="space-y-2">
      <TokensAndCostPanel
        filter={{ assistant: id }}
        groups={["model", "agent"]}
      />
      <p className="text-sm">
        <Link
          href={`/activity?assistant=${encodeURIComponent(id)}`}
          className="text-ink-muted hover:text-ink hover:underline"
        >
          {t("assistants.stop.activity")}
        </Link>
      </p>
    </div>
  );
}
