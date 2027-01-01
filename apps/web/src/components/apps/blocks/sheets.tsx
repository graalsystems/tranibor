// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The two sheets before something leaves (S112-31): one decision that has a sentence, a reason or a box;
 * and "Send all", which lists what will be sent, card by card.
 */
import type { AppCard, AppChoice, MyApp } from "@tranibor/contracts/api";
import { useId, useState } from "react";
import { fieldErrors, type AppFieldValues } from "@/components/apps/fields";
import { Textarea } from "@/components/ui-base";
import { useAppMessages } from "@/lib/apps/i18n";
import { cn } from "@/lib/cn";
import { Clamped } from "./clamped";
import { edited, formOf, written, type Signed } from "./decision";
import { valueText } from "./format";
import { ANYWHERE, BUTTONS, READ_FIRST_MS, Sheet } from "./parts";

/** The sentences to read, the reason to give and the boxes to tick, for one choice or for several. */
function useSignature(choices: AppChoice[]) {
  const { t } = useAppMessages();
  const [reason, setReason] = useState("");
  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const reasonId = useId();
  const [openedAt] = useState(() => Date.now());
  const confirms = [...new Set(choices.flatMap((c) => (c.confirm ? [c.confirm] : [])))];
  const attests = [...new Set(choices.flatMap((c) => (c.attest ? [c.attest] : [])))];
  const needsReason = choices.some((c) => c.needs_reason);

  const fields = (disabled: boolean) => (
    <>
      {confirms.map((sentence) => (
        <p key={sentence} className={cn("text-base", ANYWHERE)}>
          <bdi>{sentence}</bdi>
        </p>
      ))}
      {needsReason && (
        <div className="flex flex-col gap-1">
          <label htmlFor={reasonId} className="text-sm font-medium">
            {t("appsBlocks.reason")}
          </label>
          <Textarea
            id={reasonId}
            className="text-base"
            maxLength={2000}
            disabled={disabled}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </div>
      )}
      {attests.map((sentence) => (
        <label key={sentence} className="flex min-h-11 items-center gap-3">
          <input
            type="checkbox"
            className="size-6 shrink-0 accent-primary"
            disabled={disabled}
            checked={ticked.has(sentence)}
            onChange={(event) => {
              const next = new Set(ticked);
              if (event.target.checked) next.add(sentence);
              else next.delete(sentence);
              setTicked(next);
            }}
          />
          <bdi className={cn("text-base", ANYWHERE)}>{sentence}</bdi>
        </label>
      ))}
      {error && (
        <p role="alert" className="text-sm text-danger-text">
          {error}
        </p>
      )}
    </>
  );

  /** What was signed, or null with the reason why not said on screen. */
  const sign = (): { reason: string; ticked: ReadonlySet<string> } | null => {
    if (Date.now() - openedAt < READ_FIRST_MS) return null;
    const missing =
      needsReason && !reason.trim()
        ? t("appsBlocks.reasonNeeded")
        : attests.some((sentence) => !ticked.has(sentence))
          ? t("appsBlocks.tickNeeded")
          : null;
    setError(missing);
    return missing ? null : { reason, ticked };
  };

  return { fields, sign };
}

export function ConfirmSheet({
  card,
  choice,
  values,
  onClose,
  onSign,
}: {
  card: AppCard;
  choice: AppChoice;
  values: AppFieldValues;
  onClose: () => void;
  onSign: (signed: Signed) => void;
}) {
  const { t } = useAppMessages();
  const { fields, sign } = useSignature([choice]);
  return (
    <Sheet title={card.title} onClose={onClose}>
      {fields(false)}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={cn(BUTTONS[choice.tone], "flex-[3_1_10rem]")}
          onClick={() => {
            const signed = sign();
            if (signed) onSign({ values, reason: signed.reason, attested: Boolean(choice.attest) });
          }}
        >
          <bdi>{choice.label}</bdi>
        </button>
        <button type="button" className={cn(BUTTONS.quiet, "flex-[1_1_6rem]")} onClick={onClose}>
          {t("appsBlocks.cancel")}
        </button>
      </div>
    </Sheet>
  );
}

/** One line of "Send all", as it was when the sheet opened: that is what is sent. */
export type Planned = { card: AppCard; choice: AppChoice; values: AppFieldValues };

export type RowResult = { sent: boolean; text: string };

/** What will leave, whole behind "Read all": nothing is sent that could not be read here. */
function Leaving({ card, choice, values }: Planned) {
  const { t } = useAppMessages();
  const texts = written(choice, values);
  const changed = formOf(choice) !== null && edited(choice, values);
  return (
    <div className="flex min-w-0 flex-col gap-1">
      {changed && <p className="text-sm font-medium text-ink-muted">{t("appsBlocks.edited")}</p>}
      {texts.map(({ name, label, text }) => (
        <div key={name} className="min-w-0">
          {texts.length > 1 && (
            <p className={cn("text-sm text-ink-muted", ANYWHERE)}>
              <bdi>{label}</bdi>
            </p>
          )}
          <Clamped text={text} />
        </div>
      ))}
      {/* A text the person emptied is not replaced by the card's. */}
      {texts.length === 0 && !changed && card.text && <Clamped text={card.text} />}
    </div>
  );
}

export function SendAllSheet({
  app,
  planned,
  onClose,
  onSend,
}: {
  app: MyApp;
  planned: Planned[];
  onClose: () => void;
  onSend: (one: Planned, signed: Signed) => Promise<RowResult>;
}) {
  const { t } = useAppMessages();
  const [removed, setRemoved] = useState<ReadonlySet<string>>(new Set());
  const [results, setResults] = useState<Record<string, RowResult>>({});
  const [phase, setPhase] = useState<"check" | "sending" | "sent">("check");
  const kept = planned.filter((one) => !removed.has(one.card.item));
  const { fields, sign } = useSignature(kept.map((one) => one.choice));
  const count = Object.keys(results).length;

  const send = async () => {
    const signed = sign();
    if (!signed) return;
    setPhase("sending");
    // One after the other, each with its own key; a failure stops nothing.
    for (const one of kept) {
      const form = formOf(one.choice);
      const result =
        form && Object.keys(fieldErrors(form, one.values, t)).length > 0
          ? { sent: false, text: t("appsBlocks.incomplete") }
          : await onSend(one, {
              values: one.values,
              reason: signed.reason,
              attested: Boolean(one.choice.attest),
            });
      setResults((before) => ({ ...before, [one.card.item]: result }));
    }
    setPhase("sent");
  };

  return (
    <Sheet title={t("appsBlocks.sendAllTitle")} onClose={phase === "sending" ? undefined : onClose}>
      <ul className="flex flex-col gap-2">
        {kept.map((one) => {
          const result = results[one.card.item];
          return (
            <li key={one.card.item} className="flex gap-2 rounded border border-line p-3">
              <div className={cn("flex-1", ANYWHERE)}>
                <p className="flex gap-3 font-medium">
                  <bdi className={cn("flex-1", ANYWHERE)}>{one.card.title}</bdi>
                  {one.card.amount && (
                    <bdi className={cn("max-w-[55%] text-right", ANYWHERE)}>
                      {valueText(one.card.amount, app)}
                    </bdi>
                  )}
                </p>
                <Leaving {...one} />
                {result && (
                  <p className={cn("text-sm font-medium", !result.sent && "text-danger-text")}>
                    <bdi>{result.text}</bdi>
                  </p>
                )}
              </div>
              {phase === "check" && (
                <button
                  type="button"
                  aria-label={t("appsBlocks.remove", { title: one.card.title })}
                  className={cn(BUTTONS.quiet, "size-11 shrink-0 self-center p-0")}
                  onClick={() => setRemoved(new Set(removed).add(one.card.item))}
                >
                  <span aria-hidden>✕</span>
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {phase !== "sent" && fields(phase !== "check")}
      {phase !== "check" && (
        <p role="status" className="text-base font-medium">
          {t("appsBlocks.progress", { done: count, count: kept.length })}
        </p>
      )}
      {/* In reach of the thumb however long the list is. */}
      <div className="sticky -bottom-4 -mb-4 flex flex-wrap gap-2 bg-raised pt-2 pb-4">
        {phase !== "sent" && (
          <button
            type="button"
            className={cn(BUTTONS.primary, "flex-[3_1_10rem]")}
            disabled={phase === "sending" || kept.length === 0}
            onClick={() => void send()}
          >
            {phase === "sending"
              ? t("appsBlocks.sending")
              : t("appsBlocks.sendCount", { count: kept.length })}
          </button>
        )}
        <button
          type="button"
          className={cn(BUTTONS.quiet, "flex-[1_1_6rem]")}
          disabled={phase === "sending"}
          onClick={onClose}
        >
          {t(phase === "sent" ? "appsBlocks.close" : "appsBlocks.cancel")}
        </button>
      </div>
    </Sheet>
  );
}
