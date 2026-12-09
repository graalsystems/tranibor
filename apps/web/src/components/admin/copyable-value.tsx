// SPDX-License-Identifier: Apache-2.0
"use client";

import { CopyButton, TipAlign } from "@/components/ask/message-actions";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";

/**
 * A value an administrator copies (a redirect URI, an issuer, a client id): on one line, cut with an
 * ellipsis when it is long, the whole value in the tooltip and in the DOM, and a copy button named after
 * what it copies.
 */
export function CopyableValue({
  value,
  label,
  className,
}: {
  value: string;
  /** What the value is: the copy button reads "Copy {label}". */
  label: string;
  className?: string;
}) {
  const { t } = useMessages();
  return (
    <span
      className={cn(
        "inline-flex min-w-0 max-w-full items-center gap-1",
        className,
      )}
    >
      <span
        className="min-w-0 truncate font-mono text-xs"
        title={value}
        data-verbatim
      >
        {value}
      </span>
      {/* The tip ends with its button: a centred one ran past a narrow screen's edge. */}
      <TipAlign.Provider value="end">
        <CopyButton text={value} label={t("admin.identity.copy", { label })} />
      </TipAlign.Provider>
    </span>
  );
}
