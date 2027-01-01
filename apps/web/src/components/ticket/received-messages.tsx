// SPDX-License-Identifier: Apache-2.0
"use client";

import type { WorkItem } from "@tranibor/contracts/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";

/** What arrived on a work item after it was opened (S112-64), under its comments: a stranger's words, drawn
 *  as text. */
export function ReceivedMessages({ messages }: { messages: WorkItem["received_messages"] }) {
  const { t } = useMessages();
  if (!messages?.length) return null;
  const title = t("project.item.received");
  return (
    <div className="mt-3 text-sm">
      <h3 className="font-medium">{title}</h3>
      <ul aria-label={title} className="mt-1 space-y-2">
        {messages.map((message, index) => (
          <li key={index}>
            <p className="text-xs text-ink-muted">
              {[shortDate(message.at), message.sender].filter(Boolean).join(" · ")}
            </p>
            <p dir="auto" className="break-words whitespace-pre-wrap" data-verbatim>
              {message.text || (message.via === "call" && t("project.item.missedCall"))}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
