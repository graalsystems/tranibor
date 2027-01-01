// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The platform's sheet before what a partner's page asks leaves (ADR 0391 point 6, S112-41), outside its frame.
 * **What is read is what is sent**: the card is the API's answer of now, every value that will be sent is written
 * whole, those that are not the card's are marked, a character that hides or turns text is drawn as a mark, and the
 * request is built from this sheet alone, never again from the page.
 */
import type { AppCard, AppChoice, AppStartForm, MyApp } from "@tranibor/contracts/api";
import { useEffect, useId, useRef, useState } from "react";
import { AppFields, fieldDefaults, fieldErrors, fieldNames, type AppFieldErrors, type AppFieldValues } from "@/components/apps/fields";
import { dateWords, valueText } from "@/components/apps/blocks/format";
import { decisionBody, formOf, initialValues, longFields, type Schema } from "@/components/apps/blocks/decision";
import { ANYWHERE, BUTTONS, Sheet } from "@/components/apps/blocks/parts";
import { newKey } from "@/components/apps/start/draft";
import { Textarea } from "@/components/ui-base";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { ANSWER_WITHIN_MS, decide } from "@/lib/apps/decide";
import { within } from "@/lib/apps/dictation";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";
import { PageRefusal, realPress } from "@/lib/apps/page-relay";
import { cn } from "@/lib/cn";

/** How long the button that sends stays inactive: a press meant for the page does not land on it. */
export const ARMED_AFTER_MS = 600;

// Controls but the line feed, format characters (bidirectional ones among them), separators that break a line,
// private and unassigned code points, lone surrogates, what is ignorable when drawn, and the blank Braille cell.
const HIDDEN = /[^\P{Cc}\n]|[\p{Cf}\p{Zl}\p{Zp}\p{Co}\p{Cs}\p{Cn}\p{Default_Ignorable_Code_Point}\u2800]/u;
/** The joiner and the selector inside an emoji are part of its drawing. */
const EMOJI_GLUE = /(?<=\p{Extended_Pictographic}[\p{Emoji_Modifier}\uFE0F]?)\u200D(?=\p{Extended_Pictographic})|(?<=\p{Extended_Pictographic})\uFE0F/gu;

/** A text cut where it hides something: a text, or the code point written in its place. */
export function marked(text: string): (string | { code: string })[] {
  const glue = new Set([...text.matchAll(EMOJI_GLUE)].map((found) => found.index));
  const parts: (string | { code: string })[] = [];
  let kept = "";
  let at = 0;
  for (const character of text) {
    if (HIDDEN.test(character) && !glue.has(at)) {
      if (kept) parts.push(kept);
      kept = "";
      parts.push({ code: `U+${character.codePointAt(0)!.toString(16).toUpperCase().padStart(4, "0")}` });
    } else kept += character;
    at += character.length;
  }
  if (kept) parts.push(kept);
  return parts;
}

/** A text of anybody, whole, its own direction, nothing in it hidden. */
export function Exact({ text }: { text: string }) {
  return (
    <bdi className={cn("whitespace-pre-wrap", ANYWHERE)}>
      {marked(text).map((part, index) =>
        typeof part === "string" ? (
          part
        ) : (
          <span key={index} dir="ltr" data-mark={part.code} className="rounded bg-warning-subtle px-1 font-mono text-xs text-warning-text">
            {part.code}
          </span>
        ),
      )}
    </bdi>
  );
}

/**
 * What a form sends for what is on the sheet. A field the person emptied is left out by the form, and the platform
 * would then put the card's own words back: a text goes empty, anything else cannot be emptied.
 */
export function toSend(form: Schema, own: AppFieldValues, values: AppFieldValues): { sent: AppFieldValues; stuck: string[] } {
  const properties = (form.properties ?? {}) as Record<string, { type?: unknown; enum?: unknown; oneOf?: unknown; anyOf?: unknown }>;
  const sent: AppFieldValues = { ...values };
  const stuck: string[] = [];
  for (const name of Object.keys(own)) {
    if (name in values) continue;
    const field = properties[name] ?? {};
    const types = [field.type].flat();
    if (types.includes("string") && !field.enum && !field.oneOf && !field.anyOf) sent[name] = "";
    else stuck.push(name);
  }
  return { sent, stuck };
}

export type Asked =
  | { kind: "decide"; block: string; card: AppCard; choice: AppChoice; values: AppFieldValues }
  | { kind: "start"; block: string; start: AppStartForm; values: AppFieldValues };

/** What became of what the page asked: what left, or why nothing is known to have. */
export type Ended = { sent: true; value: unknown; done: string | null } | { sent: false; refusal: PageRefusal };

type Note = { code: string; key: AppMessageKey };

export function PageConfirmSheet({
  org,
  app,
  screen,
  asked,
  onEnd,
}: {
  org: string;
  app: MyApp;
  screen: string;
  asked: Asked;
  onEnd: (ended: Ended) => void;
}) {
  const { t } = useAppMessages();
  const [card, setCard] = useState(asked.kind === "decide" ? asked.card : null);
  const [choice, setChoice] = useState(asked.kind === "decide" ? asked.choice : null);
  const form: Schema | null = asked.kind === "start" ? asked.start.form : formOf(choice!);
  const own = asked.kind === "start" ? fieldDefaults(asked.start.form) : initialValues(choice!);
  const [values, setValues] = useState<AppFieldValues>(() => ({ ...own, ...asked.values }));
  const [errors, setErrors] = useState<AppFieldErrors>({});
  const [reason, setReason] = useState("");
  const [ticked, setTicked] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const [sending, setSending] = useState(false);
  /** Nothing more can be sent from this sheet. */
  const [over, setOver] = useState(false);
  const [armed, setArmed] = useState(false);
  const armedAt = useRef(Number.POSITIVE_INFINITY);
  const inFlight = useRef(false);
  const startKey = useRef<{ print: string; key: string } | null>(null);
  const reasonId = useId();
  const seen = card?.seen;

  useEffect(() => {
    // The frame may have the keyboard: the window takes it back before the sheet does.
    window.focus();
  }, []);
  useEffect(() => {
    armedAt.current = Date.now() + ARMED_AFTER_MS;
    const timer = setTimeout(() => setArmed(true), ARMED_AFTER_MS);
    return () => clearTimeout(timer);
  }, [seen]);

  const label = asked.kind === "start" ? asked.start.label : choice!.label;
  const unsent = note?.code === "unsent";
  const close = () =>
    onEnd({
      sent: false,
      // Never "cancelled" for what may have left.
      refusal: new PageRefusal(note?.code ?? "cancelled", note ? t(note.key) : "the person did not press"),
    });

  const sendDecision = async (from: AppCard, what: AppChoice, sent: AppFieldValues) => {
    const signed = { values: sent, reason, attested: ticked };
    const body = { ...decisionBody({ screen, block: asked.block }, from, what, signed), drawn_by: "page" as const };
    const outcome = await decide(org, app.slug, from.item, body);
    switch (outcome.kind) {
      case "sent":
        return onEnd({
          sent: true,
          value: { card: outcome.card },
          done: outcome.card.held ? t("appsBlocks.held", { partner: app.partner }) : (what.done ?? t("appsBlocks.done")),
        });
      case "changed": {
        const next =
          outcome.card ?? (await appApi.item(org, app.slug, from.item, { screen, block: asked.block }).catch(() => undefined));
        const offered = next?.choices?.find((each) => each.id === what.id);
        setNote({ code: "changed_since", key: "appsBlocks.changed" });
        if (next && offered && next.request_id) {
          // Another card: it is read again before it can be sent.
          setArmed(false);
          setTicked(false);
          setCard(next);
          setChoice(offered);
          setValues({ ...initialValues(offered), ...asked.values });
        } else setOver(true);
        return;
      }
      case "already":
        setOver(true);
        return setNote({ code: "already_decided", key: "appsBlocks.already" });
      case "refused":
        if (outcome.why === "gone" || outcome.why === "signedOut") setOver(true);
        return setNote({ code: outcome.why === "invalid" ? "invalid" : outcome.why, key: `appsBlocks.${outcome.why}` });
      case "busy":
        return setNote({ code: "busy", key: "appsBlocks.sending" });
      default:
        return setNote({ code: "unsent", key: "appsBlocks.notSent" });
    }
  };

  const sendStart = async (start: AppStartForm, sent: AppFieldValues) => {
    const print = JSON.stringify(sent);
    // One key for one press: kept while the same words are tried again, so that they start one piece of work.
    if (startKey.current?.print !== print) startKey.current = { print, key: newKey() };
    try {
      const made = await within(
        appApi.start(org, app.slug, { screen, block: asked.block, values: sent }, startKey.current.key),
        ANSWER_WITHIN_MS,
      );
      onEnd({ sent: true, value: made, done: made.done ?? start.done ?? t("appsStart.sent") });
    } catch (error) {
      if (!(error instanceof ApiError) || error.status >= 500) return setNote({ code: "unsent", key: "appsBlocks.notSent" });
      if (error.status === 401) setNote({ code: "signedOut", key: "appsBlocks.signedOut" });
      else if (error.problem.code === "app_suspended") setNote({ code: "suspended", key: "appsBlocks.suspended" });
      else setNote({ code: "invalid", key: "appsBlocks.invalid" });
    }
  };

  const press = async (event: { nativeEvent: Event }) => {
    if (!realPress(event) || inFlight.current || over || Date.now() < armedAt.current) return;
    const { sent, stuck } = form ? toSend(form, own, values) : { sent: {}, stuck: [] };
    const wrong = form ? fieldErrors(form, sent, t) : {};
    for (const name of stuck) wrong[name] = t("appsPage.cannotEmpty");
    setErrors(wrong);
    if (Object.keys(wrong).length > 0) return;
    if (choice?.needs_reason && !reason.trim()) return setNote({ code: "cancelled", key: "appsBlocks.reasonNeeded" });
    if (choice?.attest && !ticked) return setNote({ code: "cancelled", key: "appsBlocks.tickNeeded" });
    inFlight.current = true;
    setSending(true);
    setNote(null);
    try {
      if (asked.kind === "start") await sendStart(asked.start, sent);
      else await sendDecision(card!, choice!, sent);
    } finally {
      inFlight.current = false;
      setSending(false);
    }
  };

  const properties = (form?.properties ?? {}) as Record<string, { title?: string } | undefined>;
  const names = form ? [...new Set([...fieldNames(form), ...Object.keys(values)])] : [];
  const written = (value: unknown) =>
    typeof value === "boolean" ? t(value ? "appsPage.yes" : "appsPage.no") : String(value);

  return (
    <Sheet title={t("appsPage.check")} onClose={sending ? undefined : close}>
      <p className={cn("text-sm text-ink-muted", ANYWHERE)}>{t("appsPage.youPress")}</p>

      {card && (
        <div className="flex min-w-0 flex-col gap-1 rounded border border-line p-3">
          <p className="font-semibold">
            <Exact text={card.title} />
          </p>
          {card.subtitle && (
            <p className="text-sm text-ink-muted">
              <Exact text={card.subtitle} />
            </p>
          )}
          {card.amount && (
            <p className="text-lg font-semibold">
              <Exact text={valueText(card.amount, app)} />
            </p>
          )}
          {card.date && <p className="text-sm text-ink-muted">{dateWords(card.date, app)}</p>}
          {card.lines?.map((line, index) => (
            <p key={index} className="text-sm">
              <Exact text={`${line.label}: ${valueText(line.value, app)}`} />
            </p>
          ))}
          {card.text && (
            <p className="text-sm">
              <Exact text={card.text} />
            </p>
          )}
        </div>
      )}

      {form && (
        <AppFields
          key={seen}
          schema={form}
          values={values}
          onChange={setValues}
          errors={errors}
          disabled={sending || over}
          currency={app.currency}
          long={longFields(own)}
        />
      )}

      <section aria-label={t("appsPage.willBeSent")} className="flex min-w-0 flex-col gap-2">
        <h3 className="text-sm font-semibold">{t("appsPage.willBeSent")}</h3>
        {!form && (
          <p className="text-base">
            <Exact text={label} />
            {" · "}
            {t("appsPage.asTheCard")}
          </p>
        )}
        {names.map((name) => {
          const value = values[name];
          const empty = value === undefined || value === null || value === "";
          const differs = empty ? !(own[name] === undefined || own[name] === "") : value !== own[name];
          if (empty && !differs) return null;
          return (
            <div key={name} data-field={name} className={cn("min-w-0 rounded border p-2", differs ? "border-warning-line" : "border-line")}>
              <p className="text-sm text-ink-muted">
                <Exact text={properties[name]?.title || name} />
                {differs && <strong className="ml-2 text-warning-text">{t("appsPage.changed")}</strong>}
              </p>
              <p data-testid="sheet-sent" className="text-base">
                {empty ? <em>{t("appsPage.empty")}</em> : <Exact text={written(value)} />}
              </p>
            </div>
          );
        })}
      </section>

      {choice?.confirm && (
        <p className="text-base">
          <Exact text={choice.confirm} />
        </p>
      )}
      {choice?.needs_reason && (
        <div className="flex flex-col gap-1">
          <label htmlFor={reasonId} className="text-sm font-medium">
            {t("appsBlocks.reason")}
          </label>
          <Textarea id={reasonId} className="text-base" maxLength={2000} disabled={sending} value={reason} onChange={(event) => setReason(event.target.value)} />
        </div>
      )}
      {choice?.attest && (
        <label className="flex min-h-11 items-center gap-3">
          <input type="checkbox" className="size-6 shrink-0 accent-primary" disabled={sending} checked={ticked} onChange={(event) => setTicked(event.target.checked)} />
          <span className="text-base">
            <Exact text={choice.attest} />
          </span>
        </label>
      )}
      {note && (
        <p role="alert" className={cn("text-sm text-danger-text", ANYWHERE)}>
          {t(note.key)}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {!over && (
          <button
            type="button"
            className={cn(BUTTONS[choice?.tone ?? "primary"], "flex-[3_1_10rem]")}
            disabled={!armed || sending}
            onClick={(event) => void press(event)}
          >
            {sending ? t("appsBlocks.sending") : <Exact text={label} />}
          </button>
        )}
        <button type="button" className={cn(BUTTONS.quiet, "flex-[1_1_6rem]")} disabled={sending} onClick={close}>
          {t(over || unsent ? "appsBlocks.close" : "appsBlocks.cancel")}
        </button>
      </div>
    </Sheet>
  );
}
