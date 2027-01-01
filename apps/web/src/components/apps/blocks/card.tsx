// SPDX-License-Identifier: Apache-2.0
"use client";

/** One card (S112-31). It holds no decision: the list does, so that "Send all" sends what is on screen. */
import type { AppCard, AppChoice, MyApp } from "@tranibor/contracts/api";
import { useId, useRef, useState } from "react";
import {
  AppFields,
  fieldErrors,
  type AppFieldErrors,
  type AppFieldValues,
} from "@/components/apps/fields";
import { useAppMessages } from "@/lib/apps/i18n";
import { cn } from "@/lib/cn";
import { Clamped } from "./clamped";
import { canDecide, edited, formOf, initialValues, longFields } from "./decision";
import { CardFiles, type FileReader } from "./files";
import { dateWords, mailHref, telHref, valueText } from "./format";
import { ANYWHERE, BUTTONS, LINK, READ_FIRST_MS } from "./parts";

const TONES: Record<string, string> = {
  neutral: "bg-surface-muted text-ink",
  info: "bg-info-subtle text-info-text",
  ok: "bg-success-subtle text-success-text",
  warn: "bg-warning-subtle text-warning-text",
  danger: "bg-danger-subtle text-danger-text",
};

/** What became of the message a decision let leave by the person's phone (S112-52). */
const DELIVERY = {
  queued: "appsBlocks.delivery.queued",
  sending: "appsBlocks.delivery.sending",
  sent: "appsBlocks.delivery.sent",
  failed: "appsBlocks.delivery.failed",
  expired: "appsBlocks.delivery.expired",
  in_doubt: "appsBlocks.delivery.in_doubt",
} as const;

export type CardNote = { tone: "plain" | "trouble"; text: string };

export type CardDraft = { seen: string; values: AppFieldValues };

/** What arrived since the request (S112-64): a stranger's words. A trigger's name says nothing here. */
function Received({ app, messages }: { app: MyApp; messages: NonNullable<AppCard["messages"]> }) {
  const { t } = useAppMessages();
  const title = t("appsBlocks.received");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <p className="text-sm font-medium text-ink-muted">{title}</p>
      <ul aria-label={title} className="flex flex-col gap-2">
        {messages.map((message, index) => (
          <li key={index} className="min-w-0">
            <p className={cn("text-sm text-ink-muted", ANYWHERE)}>
              <bdi>{dateWords(message.at, app)}</bdi>
              {message.sender && message.via !== "event" && (
                <>
                  {" · "}
                  <bdi>{message.sender}</bdi>
                </>
              )}
            </p>
            {message.text ? (
              <Clamped text={message.text} />
            ) : (
              message.via === "call" && <p className="text-base text-ink">{t("appsBlocks.missedCall")}</p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function CardView({
  app,
  reader,
  card,
  note,
  busy,
  leaving,
  opened,
  draft,
  onOpen,
  onDraft,
  onPress,
  heading: Heading = "h3",
}: {
  /** `h2` where nothing titles the cards, so that no level is skipped. */
  heading?: "h2" | "h3";
  app: MyApp;
  reader: FileReader;
  card: AppCard;
  note?: CardNote;
  busy: boolean;
  /** Decided: only its title and what became of it, for a moment. */
  leaving: boolean;
  /** The choice whose form is open. */
  opened?: string;
  draft?: CardDraft;
  onOpen: (choice: string | undefined) => void;
  onDraft: (values: AppFieldValues) => void;
  onPress: (choice: AppChoice, values: AppFieldValues) => void;
}) {
  const { t } = useAppMessages();
  const titleId = useId();
  const [errors, setErrors] = useState<AppFieldErrors>({});
  const openedAt = useRef(0);
  const choices = canDecide(card) && !leaving ? (card.choices ?? []) : [];
  const open = choices.find((c) => c.id === opened && formOf(c));
  // What was typed over a card that has since changed is not shown over the new one.
  const stale = Boolean(open && draft && draft.seen !== card.seen);
  const values = open ? (draft && !stale ? draft.values : initialValues(open)) : {};
  const changed = open && edited(open, values);
  const said = stale && !note ? { tone: "trouble" as const, text: t("appsBlocks.changed") } : note;

  /** `at` is the press's own time, in milliseconds. */
  const press = (choice: AppChoice, at: number) => {
    const form = formOf(choice);
    if (!form) return onPress(choice, {});
    if (open?.id !== choice.id) {
      openedAt.current = at;
      setErrors({});
      return onOpen(choice.id);
    }
    if (at - openedAt.current < READ_FIRST_MS) return;
    const wrong = fieldErrors(form, values, t);
    setErrors(wrong);
    if (Object.keys(wrong).length === 0) onPress(choice, values);
  };

  const state =
    card.status === "working"
      ? card.held
        ? t("appsBlocks.held", { partner: app.partner })
        : t("appsBlocks.working")
      : card.status === "stopped"
        ? t("appsBlocks.stopped")
        : null;
  const phone = card.phone ? telHref(card.phone) : null;
  const email = card.email ? mailHref(card.email) : null;

  return (
    <article
      aria-labelledby={titleId}
      className="raised flex min-w-0 flex-col gap-3 rounded-md border border-line p-4"
    >
      {/* With large text the amount goes under the name, rather than cut both in pieces. */}
      <div className="flex flex-wrap items-start gap-3">
        <div className={cn("flex-1 basis-32", ANYWHERE)}>
          <Heading id={titleId} className="text-base font-semibold text-ink">
            <bdi>{card.title}</bdi>
          </Heading>
          {card.subtitle && !leaving && (
            <p className="text-sm text-ink-muted">
              <bdi>{card.subtitle}</bdi>
            </p>
          )}
        </div>
        {card.amount && !leaving && (
          <p className={cn("ml-auto max-w-full text-right text-lg font-semibold text-ink", ANYWHERE)}>
            <bdi>{valueText(card.amount, app)}</bdi>
          </p>
        )}
      </div>

      {!leaving && (
        <>
          {(card.date || card.badge?.label) && (
            <div className="flex flex-wrap items-center gap-2">
              {card.date && (
                <span className={cn("text-sm text-ink-muted", ANYWHERE)}>
                  {dateWords(card.date, app)}
                </span>
              )}
              {card.badge?.label && (
                <span
                  className={cn(
                    "rounded-pill px-2 py-0.5 text-sm",
                    ANYWHERE,
                    TONES[card.badge.tone ?? "neutral"],
                  )}
                >
                  <bdi>{card.badge.label}</bdi>
                </span>
              )}
            </div>
          )}
          {card.lines && card.lines.length > 0 && (
            <dl className="flex flex-col gap-1 text-sm">
              {card.lines.map((line, index) => {
                const text = valueText(line.value, app);
                const href =
                  line.value.value === null
                    ? null
                    : line.value.format === "phone"
                      ? telHref(text)
                      : line.value.format === "email"
                        ? mailHref(text)
                        : null;
                return (
                  <div key={index} className="flex gap-3">
                    <dt className={cn("flex-1 text-ink-muted", ANYWHERE)}>
                      <bdi>{line.label}</bdi>
                    </dt>
                    <dd className={cn("max-w-[65%] text-right text-ink", ANYWHERE)}>
                      {href ? (
                        <a href={href} className={LINK}>
                          <bdi>{text}</bdi>
                        </a>
                      ) : (
                        <bdi>{text}</bdi>
                      )}
                    </dd>
                  </div>
                );
              })}
            </dl>
          )}
          {card.text && <Clamped text={card.text} />}
          {card.messages && card.messages.length > 0 && <Received app={app} messages={card.messages} />}
          {(card.phone || card.email) && (
            <div className="flex flex-wrap gap-x-4">
              {card.phone &&
                (phone ? (
                  <a href={phone} className={LINK}>
                    <bdi>{card.phone}</bdi>
                  </a>
                ) : (
                  <bdi className={ANYWHERE}>{card.phone}</bdi>
                ))}
              {card.email &&
                (email ? (
                  <a href={email} className={LINK}>
                    <bdi>{card.email}</bdi>
                  </a>
                ) : (
                  <bdi className={ANYWHERE}>{card.email}</bdi>
                ))}
            </div>
          )}
          <CardFiles reader={reader} documents={card.documents} photos={card.photos} />
        </>
      )}

      {open && !leaving && (
        <AppFields
          key={`${open.id}:${card.seen}`}
          schema={formOf(open)!}
          values={values}
          onChange={onDraft}
          errors={errors}
          disabled={busy}
          currency={app.currency}
          long={longFields(initialValues(open))}
        />
      )}

      {state && !leaving && (
        <p className={cn("text-sm font-medium text-ink-muted", ANYWHERE)}>{state}</p>
      )}
      {card.delivery && !leaving && (
        <p
          className={cn(
            "text-sm font-medium",
            ANYWHERE,
            ["failed", "expired", "in_doubt"].includes(card.delivery.state)
              ? "text-danger-text"
              : "text-ink-muted",
          )}
        >
          {t(DELIVERY[card.delivery.state])}
        </p>
      )}
      <p
        role="status"
        className={cn(
          "text-base font-medium",
          ANYWHERE,
          said?.tone === "trouble" ? "text-danger-text" : "text-ink",
          !said && !busy && "sr-only",
        )}
      >
        {busy ? t("appsBlocks.sending") : said?.text}
      </p>

      {choices.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {choices.map((choice) => (
            <button
              key={choice.id}
              type="button"
              disabled={busy}
              onClick={(event) => press(choice, event.timeStamp)}
              className={cn(
                BUTTONS[choice.tone],
                choice.tone === "primary" ? "flex-[3_1_10rem]" : "flex-[1_1_6rem]",
              )}
            >
              <bdi>
                {open?.id === choice.id
                  ? t(changed ? "appsBlocks.withChanges" : "appsBlocks.asWritten", {
                      choice: choice.label,
                    })
                  : choice.label}
              </bdi>
            </button>
          ))}
          {open && (
            <button type="button" disabled={busy} className={BUTTONS.quiet} onClick={() => onOpen(undefined)}>
              {t("appsBlocks.cancel")}
            </button>
          )}
        </div>
      )}
    </article>
  );
}
