// SPDX-License-Identifier: Apache-2.0
"use client";

import { CopyButton, TipAlign } from "@/components/ask/message-actions";
import { useMessages } from "@/lib/i18n";

/** A command to copy: on its own line, the whole text in the DOM, a copy button named after what it copies. */
export function CommandLine({
  command,
  what,
  testId,
}: {
  command: string;
  what: string;
  testId?: string;
}) {
  const { t } = useMessages();
  return (
    <div className="flex items-start gap-2 bg-surface-sunken p-2">
      <pre
        className="min-w-0 flex-1 whitespace-pre-wrap break-all text-xs"
        data-testid={testId}
        data-verbatim
      >
        <code>{command}</code>
      </pre>
      {/* The button sits at the card's right edge: its tip opens leftward so the page never scrolls sideways. */}
      <TipAlign.Provider value="end">
        <CopyButton text={command} label={t("shell.code.copy", { what })} />
      </TipAlign.Provider>
    </div>
  );
}
