// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Cpu, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, type KeyboardEvent } from "react";
import { Popover } from "@/components/popover";
import { ApiError } from "@/lib/api";
import { assistantsApi, type ConversationModel, type ConversationModelList } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { modelHref } from "@/lib/library-models";
import { useSession } from "@/lib/session";
import { useModelVerdict } from "@/components/model-refusal";

/** The problem code of a model the discussion may not be given (ADR 0327 §3). */
export const MODEL_NOT_CHOOSABLE = "model_not_choosable";

/** True when `cause` is the API refusing a model for the discussion (`422 model_not_choosable`). */
export function isModelRefusal(cause: unknown): boolean {
  return cause instanceof ApiError && cause.problem.code === MODEL_NOT_CHOOSABLE;
}

/**
 * The models a discussion may be given (S63-92, ADR 0327): with `conversation`, its own rules apply and `default`
 * names what its assistant version calls; with `org` alone, what the organisation allows. Read once a minute at
 * most; a failure leaves the chip out rather than showing an error where nothing was asked.
 */
export function useConversationModels(where: { conversation?: string | null; org?: string | null }) {
  const conversation = where.conversation ?? null;
  const org = conversation ? null : (where.org ?? null);
  return useQuery({
    queryKey: ["conversation-models", conversation, org],
    queryFn: () => assistantsApi.conversationModels({ conversation, org }),
    staleTime: 60_000,
    retry: false,
  });
}

/**
 * The one line under a model's name, in the reader's language: an administrator's note is shown as written; the
 * API's own sentence for a profile (it writes it in English when there is no note) is read from the catalogue.
 */
export function useModelLine(): (model: ConversationModel) => string | null {
  const { t } = useMessages();
  return (model) => {
    const profile = model.profile ?? null;
    if (profile && (!model.description || model.description === en[`ask.modelProfile.${profile}`])) {
      return t(`ask.modelProfile.${profile}`);
    }
    return model.description ?? null;
  };
}

/** Whether the chip is worth showing: more than one model to pick, or a choice no longer listed to undo. */
export function modelChoiceShown(models: ConversationModelList | undefined, value: string | null): boolean {
  if (!models) return false;
  return models.items.length > 1 || (value !== null && !models.items.some((m) => m.name === value));
}

interface Choice {
  value: string | null;
  label: string;
  hint: string | null;
  /** The data policy does not admit the model for this discussion (S106-20): listed, read, never chosen. */
  forbidden?: boolean;
  /** `report` mode (S106-26): the rules would refuse it, nothing does. Chosen as any other, with a note and a link. */
  soft?: boolean;
  /** The forbidden model is the one in force: its hint says the runs will be refused. */
  warn?: boolean;
}

/**
 * The model of a discussion as a compact chip in the composer (S63-92, ADR 0327), beside the effort's: the chip
 * says the model the next turn calls, a click opens the models the organisation allows with one line each, the
 * current one checked and "Default (…)" (the assistant version's) first. Hidden when there is only one model to
 * choose; on a phone it shows its icon alone. `onChange` gets null for the default. Enter on a model chooses it and never sends the message being
 * written in the box around the chip.
 */
export function ModelChip({
  models,
  value,
  onChange,
  disabled = false,
  started = false,
}: {
  models: ConversationModelList | undefined;
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
  /** True once the discussion has messages: the menu then says what changing the model costs (S63-138). */
  started?: boolean;
}) {
  const { t } = useMessages();
  const lineOf = useModelLine();
  const { org } = useSession();
  const verdict = useModelVerdict(org);
  if (!models || !modelChoiceShown(models, value)) return null;
  const byName = new Map(models.items.map((m) => [m.name, m]));
  const fallback = models.default ? byName.get(models.default) : undefined;
  const current = value !== null ? (byName.get(value)?.label ?? value) : (fallback?.label ?? t("ask.modelDefault"));
  const choices: Choice[] = [
    {
      value: null,
      label: fallback ? t("ask.modelDefaultNamed", { name: fallback.label }) : t("ask.modelDefault"),
      hint: t("ask.modelDefaultHint"),
    },
    ...models.items.map((m): Choice => {
      const what = verdict({ allowed: m.allowed });
      if (what === "ok") return { value: m.name, label: m.label, hint: lineOf(m) };
      if (what === "would-refuse") {
        // `report`: chosen as any other, with a soft note; never an alarm (nothing is refused).
        return {
          value: m.name,
          label: m.label,
          hint: [t("agents.model.wouldBeRefused"), m.refusal ?? lineOf(m)].filter(Boolean).join(" "),
          soft: true,
        };
      }
      // The API's sentence is the explanation, as it came; the console adds the short label only.
      const warn = m.name === value;
      return {
        value: m.name,
        label: `${m.label}${t("agents.model.notAllowedSuffix")}`,
        hint: [warn ? t("agents.model.forbiddenNow") : null, m.refusal ?? lineOf(m)].filter(Boolean).join(" ") || null,
        forbidden: true,
        warn,
      };
    }),
  ];
  const currentForbidden = choices.some((choice) => choice.forbidden && choice.warn);
  return (
    <Popover
      label={t("ask.model")}
      placement="above"
      // Never wider than the screen less its margins; the popover shifts it sideways and opens it downwards when
      // there is no room above (the home's box, in the middle of the page).
      className="w-[min(20rem,calc(100vw-2rem))] p-1.5"
      // The chip may shrink in the box's row, so the Send button always keeps its place.
      rootClassName="min-w-0"
      trigger={
        <button
          type="button"
          disabled={disabled}
          aria-label={t("ask.modelChip", { name: current })}
          title={t("ask.modelChip", { name: current })}
          aria-describedby={currentForbidden ? "model-chip-forbidden" : undefined}
          data-testid="model-chip"
          className={cn(
            "inline-flex h-8 max-w-full items-center gap-1.5 rounded px-2.5 text-xs font-medium text-ink-muted transition-colors sm:max-w-48",
            "hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:h-10",
          )}
        >
          <Cpu size={14} aria-hidden className="shrink-0" />
          {currentForbidden && (
            <>
              <TriangleAlert size={14} aria-hidden className="shrink-0 text-warn" data-testid="model-chip-warning" />
              <span id="model-chip-forbidden" className="sr-only">
                {t("agents.model.forbiddenNow")}
              </span>
            </>
          )}
          {/* On a phone the chip is its icon: the name is in its accessible label and its tooltip, and the row
              keeps room for the effort's words and the Send button (S63-92). */}
          <span className="hidden truncate sm:inline">{current}</span>
          <ChevronDown size={12} aria-hidden className="shrink-0" />
        </button>
      }
    >
      {(close) => (
        <ModelChoices
          title={t("ask.model")}
          value={value}
          choices={choices}
          note={started ? t("ask.modelChangeCost") : null}
          onChoose={(choice) => {
            if (choice !== value) onChange(choice);
            close();
          }}
        />
      )}
    </Popover>
  );
}

/**
 * The models as a menu of `menuitemradio` (as the effort's levels, S63-91): the arrows, Home and End move the
 * focus; a click, Enter or Space chooses the focused model and closes.
 */
function ModelChoices({
  title,
  value,
  choices,
  note,
  onChoose,
}: {
  title: string;
  value: string | null;
  choices: Choice[];
  note: string | null;
  onChoose: (value: string | null) => void;
}) {
  const { t } = useMessages();
  const id = useId();
  const items = useRef<Array<HTMLButtonElement | null>>([]);
  // A choice no longer listed (a model withdrawn, an alias chosen by name) checks nothing: the first item, the
  // default, is then the Tab stop and takes the focus, so the keyboard can always go back to the default.
  const at = choices.findIndex((choice) => choice.value === value);
  const start = at < 0 ? 0 : at;
  const opening = useRef(start);

  // On open, the focus goes to the model in force (or the default), so the arrows work at once. The popover
  // focuses its own wrapper in its effect, which runs after this one: the next frame comes after both.
  useEffect(() => {
    const frame = requestAnimationFrame(() => items.current[opening.current]?.focus());
    return () => cancelAnimationFrame(frame);
  }, []);

  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const last = choices.length - 1;
    const at = items.current.findIndex((item) => item === document.activeElement);
    const next =
      event.key === "ArrowDown" ? (at < 0 || at === last ? 0 : at + 1)
      : event.key === "ArrowUp" ? (at <= 0 ? last : at - 1)
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : null;
    if (next === null) return;
    event.preventDefault();
    items.current[next]?.focus();
  };

  return (
    <div role="menu" aria-labelledby={`${id}-title`} aria-describedby={note ? `${id}-note` : undefined} tabIndex={-1} onKeyDown={move} className="max-h-96 overflow-y-auto focus:outline-none">
      <p id={`${id}-title`} className="px-2 pt-1 pb-1.5 text-xs font-medium text-ink-muted">
        {title}
      </p>
      {choices.map((choice, index) => {
        const checked = choice.value === value;
        const key = `${id}-${index}`;
        const button = (
          <button
            key={choice.forbidden ? undefined : (choice.value ?? "default")}
            ref={(element) => {
              items.current[index] = element;
            }}
            type="button"
            role="menuitemradio"
            aria-checked={checked}
            aria-disabled={choice.forbidden || undefined}
            aria-labelledby={key}
            aria-describedby={choice.hint ? `${key}-hint` : undefined}
            // One stop for Tab: the model in force, or the default when the choice is not listed; the arrows
            // reach the others.
            tabIndex={index === start ? 0 : -1}
            className={cn(
              "flex w-full items-start gap-2.5 rounded px-2 py-1.5 text-left hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:outline-none",
              checked && "bg-surface-muted",
            )}
            onClick={() => {
              if (!choice.forbidden) onChoose(choice.value);
            }}
            // The chip sits inside the composer's <form>: Enter chooses here and never sends the message.
            onKeyDown={(event) => {
              if (event.key !== "Enter") return;
              event.preventDefault();
              event.stopPropagation();
              if (!choice.forbidden) onChoose(choice.value);
            }}
          >
            <span
              aria-hidden
              className={cn(
                "mt-1 grid size-3.5 shrink-0 place-items-center rounded-pill border",
                checked ? "border-[var(--tranibor-accent)]" : "border-line",
              )}
            >
              {checked && <span className="size-2 rounded-pill bg-[var(--tranibor-accent)]" />}
            </span>
            <span className="min-w-0">
              <span id={key} className="block text-sm text-ink" data-verbatim={choice.value !== null || undefined}>
                {choice.label}
              </span>
              {choice.hint && (
                <span
                  id={`${key}-hint`}
                  className={cn("block text-xs", choice.warn ? "text-warn" : "text-ink-muted")}
                >
                  {choice.warn && <TriangleAlert size={12} aria-hidden className="mr-1 inline align-[-1px]" />}
                  {choice.hint}
                </span>
              )}
            </span>
          </button>
        );
        if (!(choice.forbidden || choice.soft) || choice.value === null) return button;
        // A link cannot sit inside a button: it follows the forbidden model, under its explanation.
        return (
          <div key={choice.value} role="none">
            {button}
            <Link
              href={modelHref(choice.value)}
              role="menuitem"
              tabIndex={-1}
              className="mb-1 block px-2 pl-8 text-xs underline"
            >
              {t("agents.model.seeUse")}
            </Link>
          </div>
        );
      })}
      {note && (
        <p id={`${id}-note`} className="mt-1 border-t border-line px-2 pt-1.5 pb-1 text-xs text-ink-muted">
          {note}
        </p>
      )}
    </div>
  );
}
