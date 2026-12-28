// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The cards of a `list`, `decisions` or `agenda` block (S112-31), and what a person does to them. The
 * block is what the server last said; what a press learnt since lies over it until the server says
 * something else.
 */
import type { AppBlock, AppCard, AppChoice, MyApp } from "@tranibor/contracts/api";
import { useEffect, useRef, useState } from "react";
import type { AppFieldValues } from "@/components/apps/fields";
import { appApi } from "@/lib/apps/api";
import { decide, type DecisionOutcome } from "@/lib/apps/decide";
import { useAppMessages } from "@/lib/apps/i18n";
import { useReadAgain } from "@/lib/apps/session";
import { cn } from "@/lib/cn";
import { CardView, type CardDraft, type CardNote } from "./card";
import {
  asksFirst,
  canDecide,
  decisionBody,
  initialValues,
  type Signed,
} from "./decision";
import { dayHeading, dayOf } from "./format";
import { ANYWHERE, BUTTONS } from "./parts";
import { ConfirmSheet, SendAllSheet, type Planned, type RowResult } from "./sheets";

/** How long a card that is done stays, with what became of it. */
export const LEAVES_AFTER_MS = 2500;

type Learnt = {
  /** The `seen` of the card this was learnt about. */
  from: string;
  card: AppCard;
  /** Where it stood, to keep it there while it leaves. */
  at: number;
  note?: CardNote;
  leaving?: boolean;
  gone?: boolean;
};

type Shown = { card: AppCard; learnt?: Learnt };

export function CardList({
  org,
  app,
  screen,
  block,
}: {
  org: string;
  app: MyApp;
  screen: string;
  block: AppBlock;
}) {
  const { t } = useAppMessages();
  const readAgain = useReadAgain();
  const [learnt, setLearnt] = useState<Record<string, Learnt>>({});
  const [more, setMore] = useState<{ cards: AppCard[]; next: string | null } | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const [opened, setOpened] = useState<Record<string, string | undefined>>({});
  const [drafts, setDrafts] = useState<Record<string, CardDraft>>({});
  const [asking, setAsking] = useState<Planned | null>(null);
  const [all, setAll] = useState<Planned[] | null>(null);
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const running = timers.current;
    return () => running.forEach(clearTimeout);
  }, []);

  const read = new Map<string, AppCard>();
  for (const card of [...(block.cards ?? []), ...(more?.cards ?? [])])
    if (!read.has(card.item)) read.set(card.item, card);
  const shown: Shown[] = [];
  for (const card of read.values()) {
    const over = learnt[card.item];
    if (!over || (card.seen !== over.from && card.seen !== over.card.seen)) shown.push({ card });
    else if (!over.gone) shown.push({ card: over.card, learnt: over });
  }
  // A card the server already dropped still says what became of it.
  for (const over of Object.values(learnt))
    if (over.leaving && !over.gone && !read.has(over.card.item))
      shown.splice(over.at, 0, { card: over.card, learnt: over });

  const next = more ? more.next : (block.next_cursor ?? null);

  const showMore = async () => {
    setLoading(true);
    setFailed(false);
    try {
      const page = await appApi.block(org, app.slug, screen, block.id, next!);
      setMore((before) => ({
        cards: [...(before?.cards ?? []), ...(page.cards ?? [])],
        next: page.next_cursor ?? null,
      }));
    } catch {
      setFailed(true);
    } finally {
      setLoading(false);
    }
  };

  const learn = (item: string, value: Learnt) => {
    setLearnt((before) => ({ ...before, [item]: value }));
    if (!value.leaving) return;
    const timer = setTimeout(() => {
      timers.current.delete(timer);
      setLearnt((before) =>
        before[item] ? { ...before, [item]: { ...before[item], gone: true } } : before,
      );
    }, LEAVES_AFTER_MS);
    timers.current.add(timer);
  };

  /** What became of a press, on the card and as a line of "Send all". */
  const apply = (card: AppCard, choice: AppChoice, outcome: DecisionOutcome): RowResult => {
    const base = {
      // What the server's list still says, so that this stays over it.
      from: read.get(card.item)?.seen ?? card.seen,
      card,
      at: Math.max(0, shown.findIndex((s) => s.card.item === card.item)),
    };
    const say = (text: string, over: Partial<Learnt> = {}): RowResult => {
      learn(card.item, { ...base, note: { tone: "trouble", text }, ...over });
      return { sent: false, text };
    };
    switch (outcome.kind) {
      case "sent": {
        const after = outcome.card;
        setOpened((before) => ({ ...before, [card.item]: undefined }));
        // A held decision has not left: the choice's own "Sent" would be a lie.
        const text = after.held
          ? t("appsBlocks.held", { partner: app.partner })
          : (choice.done ?? t("appsBlocks.done"));
        learn(card.item, {
          ...base,
          card: after,
          note: after.held ? undefined : { tone: "plain", text },
          leaving: after.status === "done" || after.status === "stopped",
        });
        return { sent: true, text };
      }
      case "changed":
        return say(t("appsBlocks.changed"), { card: outcome.card ?? card });
      case "already":
        return say(t("appsBlocks.already"), { leaving: true });
      case "refused":
        return say(t(`appsBlocks.${outcome.why}`), { leaving: outcome.why === "gone" });
      case "busy":
        return { sent: false, text: t("appsBlocks.sending") };
      default:
        return say(t("appsBlocks.notSent"));
    }
  };

  const send = async (card: AppCard, choice: AppChoice, signed: Signed): Promise<RowResult> => {
    setBusy((before) => new Set(before).add(card.item));
    const body = decisionBody({ screen, block: block.id }, card, choice, signed);
    const outcome = await decide(org, app.slug, card.item, body);
    // What waits has changed: the count on the tab and the screen's totals are the server's to say.
    if (outcome.kind === "sent" || outcome.kind === "already") readAgain();
    // The second of two quick presses: the first says what happened.
    if (outcome.kind !== "busy")
      setBusy((before) => {
        const left = new Set(before);
        left.delete(card.item);
        return left;
      });
    return apply(card, choice, outcome);
  };

  /** The values of a choice as the person sees them: what they typed over this card, else what it says. */
  const onScreen = (card: AppCard, choice: AppChoice): AppFieldValues => {
    const draft = drafts[`${card.item}:${choice.id}`];
    return draft && draft.seen === card.seen ? draft.values : initialValues(choice);
  };

  const sendable: Planned[] = shown.flatMap(({ card, learnt: over }) => {
    const choice = card.choices?.find((c) => c.tone === "primary");
    return choice && canDecide(card) && !over?.leaving && !busy.has(card.item)
      ? [{ card, choice, values: onScreen(card, choice) }]
      : [];
  });

  const cardOf = ({ card, learnt: over }: Shown) => (
    <li key={card.item} className="min-w-0">
      <CardView
        heading={block.title || block.type === "agenda" ? "h3" : "h2"}
        app={app}
        reader={{ org, app: app.slug, item: card.item, from: { screen, block: block.id } }}
        card={card}
        note={over?.note}
        busy={busy.has(card.item)}
        leaving={Boolean(over?.leaving)}
        opened={opened[card.item]}
        draft={drafts[`${card.item}:${opened[card.item]}`]}
        onOpen={(choice) => setOpened((before) => ({ ...before, [card.item]: choice }))}
        onDraft={(values) =>
          setDrafts((before) => ({
            ...before,
            [`${card.item}:${opened[card.item]}`]: { seen: card.seen, values },
          }))
        }
        onPress={(choice, values) => {
          if (asksFirst(choice)) setAsking({ card, choice, values });
          else void send(card, choice, { values });
        }}
      />
    </li>
  );

  const DayHeading = block.title ? "h3" : "h2";
  const days = new Map<string, Shown[]>();
  if (block.type === "agenda")
    for (const one of shown) {
      const day = dayOf(one.card.date) ?? "";
      days.set(day, [...(days.get(day) ?? []), one]);
    }

  return (
    <div className="flex min-w-0 flex-col gap-3">
      {block.all_at_once && sendable.length > 1 && (
        <button type="button" className={BUTTONS.primary} onClick={() => setAll(sendable)}>
          {t("appsBlocks.sendAll", { count: sendable.length })}
        </button>
      )}
      {shown.length === 0 && (
        <p className={cn("text-base text-ink-muted", ANYWHERE)}>
          <bdi>{block.empty ?? t("appsBlocks.empty")}</bdi>
        </p>
      )}
      {block.type === "agenda" ? (
        // The days in order, what has none at the end.
        [...days]
          .sort(([a], [b]) => (a || "~").localeCompare(b || "~"))
          .map(([day, cards]) => (
            <section key={day} className="flex flex-col gap-3">
              <DayHeading className="text-sm font-semibold text-ink-muted">
                {day ? dayHeading(day, app, t) : t("appsBlocks.noDate")}
              </DayHeading>
              <ul className="flex flex-col gap-3">{cards.map(cardOf)}</ul>
            </section>
          ))
      ) : (
        <ul className="flex flex-col gap-3">{shown.map(cardOf)}</ul>
      )}
      {next && (
        <button type="button" className={BUTTONS.quiet} disabled={loading} onClick={() => void showMore()}>
          {t("appsBlocks.showMore")}
        </button>
      )}
      {failed && (
        <p role="alert" className="text-sm text-danger-text">
          {t("appsBlocks.loadFailed")}
        </p>
      )}
      {asking && (
        <ConfirmSheet
          card={asking.card}
          choice={asking.choice}
          values={asking.values}
          onClose={() => setAsking(null)}
          onSign={(signed) => {
            setAsking(null);
            void send(asking.card, asking.choice, signed);
          }}
        />
      )}
      {all && (
        <SendAllSheet
          app={app}
          planned={all}
          onClose={() => setAll(null)}
          onSend={(one, signed) => send(one.card, one.choice, signed)}
        />
      )}
    </div>
  );
}
