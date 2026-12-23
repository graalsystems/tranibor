// SPDX-License-Identifier: Apache-2.0
"use client";

import { ApiError } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";

/**
 * The refusals of an automation's page said in the person's language (S102-24): the server writes its sentences in
 * English, and its `code` says which refusal it is. A code the console knows is said with its own sentence; any other
 * refusal keeps the server's words, which is never worse than before.
 */
const SAID: Record<string, MessageKey> = {
  not_on_schedule: "shell.automation.refusal.not_on_schedule",
  delegation_required: "shell.automation.refusal.delegation_required",
  agree_to_differs: "shell.automation.refusal.agree_to_differs",
  nothing_to_delegate: "shell.automation.refusal.nothing_to_delegate",
  account_not_connected: "shell.automation.refusal.account_not_connected",
  no_recipe: "shell.automation.refusal.no_recipe",
  revision_not_a_recipe: "shell.automation.refusal.revision_not_a_recipe",
  discussion_gone: "shell.automation.refusal.discussion_gone",
  assistant_gone: "shell.automation.refusal.assistant_gone",
  not_in_audience: "shell.automation.refusal.not_in_audience",
  assistant_not_ready: "shell.automation.refusal.assistant_not_ready",
  owner_gone: "shell.automation.refusal.owner_gone",
  automations_off: "shell.automation.refusal.automations_off",
  automation_suspended: "shell.automation.refusal.automation_suspended",
  batch_decided: "shell.automation.refusal.batch_decided",
  not_scheduled: "shell.automation.refusal.not_scheduled",
};

/** The refusal's code, when the server gave one. */
export function refusalCode(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const code = (error.problem as { code?: unknown }).code;
  return typeof code === "string" ? code : null;
}

/** Where the refusal sends the person, when it names a page of this console (a connector's account to connect). */
function linkOf(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const url = (error.problem as { connect_url?: unknown }).connect_url;
  return typeof url === "string" && url.startsWith("/") && !url.startsWith("//") ? url : null;
}

/** What a refusal says: the console's sentence for a code it knows, else the server's. */
export function useRefusalSentence(): (error: unknown) => string {
  const { t } = useMessages();
  return (error) => {
    const code = refusalCode(error);
    const key = code ? SAID[code] : undefined;
    if (key) return t(key);
    return error instanceof Error ? error.message : String(error);
  };
}

/** A refusal under a gesture of the automation's page, with the page it sends the person to when there is one. */
export function Refusal({ error, testId }: { error: unknown; testId?: string }) {
  const { t } = useMessages();
  const sentence = useRefusalSentence()(error);
  const link = linkOf(error);
  return (
    <p role="alert" className="text-xs text-danger-text" data-testid={testId} data-code={refusalCode(error) ?? undefined}>
      {sentence}
      {link && (
        <>
          {" "}
          <a className="underline" href={link}>
            {t("shell.automation.refusal.connect")}
          </a>
        </>
      )}
    </p>
  );
}
