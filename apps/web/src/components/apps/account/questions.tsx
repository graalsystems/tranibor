// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * What an extension of the platform asks this customer's people (S112-67): its words, as plain text, and two
 * buttons. Nothing is drawn when nothing is asked.
 */
import { useCallback, useEffect, useState } from "react";
import type { AppQuestion } from "@tranibor/contracts/api";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { useAppMessages } from "@/lib/apps/i18n";
import { useAppSession } from "@/lib/apps/session";
import { TOUCH_BUTTON, Words } from "../shell/parts";

export function Questions() {
  const { state, org, app, tick, report } = useAppSession();
  const { t, locale } = useAppMessages();
  const [asked, setAsked] = useState<AppQuestion[]>([]);
  const [busy, setBusy] = useState(false);
  // The sentence of the last refused answer, or of one that did not get through.
  const [said, setSaid] = useState<string | null>(null);

  const read = useCallback(
    () =>
      appApi.questions(org, app).then(
        (answer) => setAsked(answer.items),
        (error: unknown) => report(error),
      ),
    [org, app, report],
  );
  useEffect(() => void read(), [read, tick]);

  const answer = async (id: string, choice: "yes" | "no") => {
    setBusy(true);
    setSaid(null);
    try {
      await appApi.answerQuestion(org, app, id, { choice });
    } catch (error) {
      const refused = error instanceof ApiError && error.problem.code === "question_refused";
      if (!refused) report(error);
      setSaid(refused ? (error.problem.detail ?? t("appsShell.failed")) : t("appsShell.failed"));
    }
    await read();
    setBusy(false);
  };

  const zone = state.kind === "ready" ? state.me.time_zone : undefined;
  const day = (at: string) => new Date(at).toLocaleDateString(locale, { dateStyle: "medium", timeZone: zone });

  return (
    <>
      {asked.length > 0 && (
        <section className="raised flex min-w-0 flex-col gap-4 rounded-md border border-line p-4">
          <h2 className="text-lg text-ink">{t("appsShell.questions")}</h2>
          {asked.map((question) => (
            <div key={question.id} className="flex min-w-0 flex-col gap-2">
              <h3 className="text-ink">
                <Words>{question.title}</Words>
              </h3>
              <p className="whitespace-pre-line">
                <Words>{question.text}</Words>
              </p>
              {question.expires_at && (
                <p className="text-sm text-ink-muted">{t("appsShell.answerBefore", { date: day(question.expires_at) })}</p>
              )}
              <div className="flex flex-wrap gap-3">
                <button
                  type="button"
                  disabled={busy}
                  className={TOUCH_BUTTON("accent")}
                  onClick={() => void answer(question.id, "yes")}
                >
                  <Words>{question.yes}</Words>
                </button>
                <button
                  type="button"
                  disabled={busy}
                  className={TOUCH_BUTTON("secondary")}
                  onClick={() => void answer(question.id, "no")}
                >
                  <Words>{question.no}</Words>
                </button>
              </div>
            </div>
          ))}
        </section>
      )}
      {said && (
        <p role="alert" className="text-danger-text">
          <Words>{said}</Words>
        </p>
      )}
    </>
  );
}
