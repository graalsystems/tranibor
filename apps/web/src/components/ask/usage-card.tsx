// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { Button, ErrorNote } from "@/components/ui";
import { USAGE_REASONS, type UsageReason } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/** What a usage rule of the organisation says beside an answer it did not stop (ADR 0406). */
export function UsageNotice({ says }: { says: string }) {
  const { t } = useMessages();
  return (
    <p role="status" data-testid="usage-notice" className="text-xs text-ink-muted">
      {t("ask.usage.notice", { says })}
    </p>
  );
}

/**
 * A message a usage rule stopped before the assistant read it (ADR 0406). When the rule asks to confirm, the
 * message waits here: the person sends it anyway, with a reason if they want to give one, or takes it back to
 * change it. When the rule stops, the message is already back in the box.
 */
export function UsageCard({
  usage,
  onGoOn,
  onTakeBack,
}: {
  usage: { text: string; says: string; confirm: boolean };
  onGoOn: (reason?: UsageReason) => void;
  onTakeBack: () => void;
}) {
  const { t } = useMessages();
  const [reason, setReason] = useState<UsageReason | undefined>();
  if (!usage.confirm) return <ErrorNote>{t("ask.usage.stopped", { says: usage.says })}</ErrorNote>;
  return (
    <section
      role="alert"
      data-testid="usage-card"
      className="flex flex-col gap-3 rounded border border-line-strong bg-raised p-4 text-sm text-ink"
    >
      <p className="font-medium">{t("ask.usage.title")}</p>
      <p>{usage.says}</p>
      <blockquote className="line-clamp-3 whitespace-pre-wrap break-words border-l-2 border-line-strong pl-3 text-ink-muted">
        {usage.text}
      </blockquote>
      <fieldset className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <legend className="mb-1 text-xs text-ink-muted">{t("ask.usage.why")}</legend>
        {USAGE_REASONS.map((one) => (
          <label key={one} className="inline-flex items-center gap-2">
            <input type="radio" name="usage-reason" checked={reason === one} onChange={() => setReason(one)} />
            {t(`ask.usage.reason.${one}`)}
          </label>
        ))}
      </fieldset>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => onGoOn(reason)}>{t("ask.usage.goOn")}</Button>
        <Button onClick={onTakeBack}>{t("ask.usage.takeBack")}</Button>
      </div>
      <p className="text-xs text-ink-muted">{t("ask.usage.private")}</p>
    </section>
  );
}
