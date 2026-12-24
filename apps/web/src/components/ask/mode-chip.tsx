// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, Gauge, SlidersHorizontal, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useModelVerdict } from "@/components/model-refusal";
import { Popover } from "@/components/popover";
import { ApiError } from "@/lib/api";
import { assistantsApi, type ConversationModel, type ConversationModelList } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { EFFORTS } from "@/lib/effort";
import { useMessages } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { modelHref } from "@/lib/library-models";
import { useSession } from "@/lib/session";
import type { Effort } from "@/lib/types";
import { MenuList, type MenuEntry } from "./menu-list";

/** True when `cause` is the API refusing a model for the discussion (`422 model_not_choosable`, ADR 0327 §3). */
export function isModelRefusal(cause: unknown): boolean {
  return cause instanceof ApiError && cause.problem.code === "model_not_choosable";
}

/**
 * The models a discussion may be given (S63-92, ADR 0327): with `conversation`, its own rules apply and `default`
 * names what its assistant version calls; with `org` alone, what the organisation allows. Read once a minute at
 * most; a failure leaves the choice of a model out rather than showing an error where nothing was asked.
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

/** What a discussion carries: its own model and effort, null for its assistant version's. */
export interface Choice {
  model: string | null;
  effort: Effort | null;
}

/**
 * The mode of a discussion in the composer (S63-172, ADR 0361 §2), in place of the effort and the model: Fast,
 * Balanced or Thorough, a pair the console writes through the two fields. Balanced clears both; Fast is the first
 * allowed model of profile `fast` with effort `low`, Thorough the first of `most_capable` with effort `high`; a mode
 * no allowed model answers is not listed, and any other pair reads Custom with the model's name. The exact model and
 * effort are one step away in the same menu, or are the menu when there is one mode only. Nothing is shown when
 * there is nothing to choose.
 */
export function ModeChip({
  models,
  model,
  effort,
  onChange,
  disabled = false,
  started = false,
}: {
  models: ConversationModelList | undefined;
  model: string | null;
  effort: Effort | null;
  /** The fields to write, both for a mode, one for an exact choice; null is the assistant's own. */
  onChange: (change: Partial<Choice>) => void;
  disabled?: boolean;
  /** True once the discussion has messages: the menu then says what a change costs (S63-138). */
  started?: boolean;
}) {
  const { t } = useMessages();
  const { org } = useSession();
  const verdict = useModelVerdict(org);
  const [precise, setPrecise] = useState(false);
  const items = models?.items ?? [];
  const byName = new Map(items.map((m) => [m.name, m]));
  const fallback = models?.default ? byName.get(models.default) : undefined;
  const inForce = model !== null ? byName.get(model) : fallback;
  const forbidden = model !== null && !!inForce && verdict(inForce) === "refuse";

  const pair = (key: "fast" | "thorough", profile: ConversationModel["profile"], wanted: Effort) => {
    const found = items.find((m) => m.profile === profile && verdict(m) === "ok");
    return found ? [{ key, model: found.name, effort: found.reasoning === false ? null : wanted }] : [];
  };
  const modes: (Choice & { key: "fast" | "balanced" | "thorough" })[] = [
    ...pair("fast", "fast", "low"),
    { key: "balanced", model: null, effort: null },
    ...pair("thorough", "most_capable", "high"),
  ];
  const current = modes.find((mode) => mode.model === model && mode.effort === effort);
  const name = current
    ? t(`ask.mode.${current.key}`)
    : `${t("ask.mode.custom")} · ${inForce?.label ?? model ?? t("ask.modelDefault")}`;

  // More than one model to pick, or a choice no longer listed to undo; a model that does not reason takes no effort.
  const modelChoice = items.length > 1 || (model !== null && !byName.has(model));
  const effortChoice = inForce?.reasoning !== false || effort !== null;
  const oneMode = modes.length < 2;
  if (oneMode && !modelChoice && !effortChoice) return null;
  const note = started && modelChoice ? t("ask.modelChangeCost") : null;

  function modelEntries(close: () => void): MenuEntry[] {
    const choose = (value: string | null) => {
      if (value !== model) onChange({ model: value });
      close();
    };
    return [
      {
        key: "default",
        label: fallback ? t("ask.modelDefaultNamed", { name: fallback.label }) : t("ask.modelDefault"),
        hint: t("ask.modelDefaultHint"),
        checked: model === null,
        onSelect: () => choose(null),
      },
      ...items.map((m, index): MenuEntry => {
        const what = verdict({ allowed: m.allowed });
        const profile = m.profile ?? null;
        // An administrator's note is shown as written; the API's own sentence for a profile is read from the catalogue.
        const line = profile && (!m.description || m.description === en[`ask.modelProfile.${profile}`]) ? t(`ask.modelProfile.${profile}`) : m.description;
        const link = what === "ok" ? undefined : { href: modelHref(m.name), label: t("agents.model.seeUse") };
        const base = { key: String(index), label: m.label, verbatim: true, checked: m.name === model, link, onSelect: () => choose(m.name) };
        if (what === "ok") return { ...base, hint: line };
        // `report`: chosen as any other, with a soft note; never an alarm (nothing is refused).
        if (what === "would-refuse") return { ...base, hint: [t("agents.model.wouldBeRefused"), m.refusal ?? line].filter(Boolean).join(" ") };
        // The API's sentence is the explanation, as it came; the console adds the short label only.
        const warn = m.name === model;
        return {
          ...base,
          label: `${m.label}${t("agents.model.notAllowedSuffix")}`,
          hint: [warn ? t("agents.model.forbiddenNow") : null, m.refusal ?? line].filter(Boolean).join(" ") || null,
          disabled: true,
          warn,
        };
      }),
    ];
  }

  function effortEntries(close: () => void): MenuEntry[] {
    return [null, ...EFFORTS].map((value) => ({
      key: value ?? "default",
      label: value ? t(`ask.effortLevel.${value}`) : t("ask.effortAgents"),
      hint: value ? t(`ask.effortHint.${value}`) : t("ask.effortDefaultHint"),
      checked: value === effort,
      onSelect: () => {
        if (value !== effort) onChange({ effort: value });
        close();
      },
    }));
  }

  return (
    <Popover
      label={t("ask.mode")}
      placement="above"
      // Never wider than the screen less its margins, and scrolling inside: the lists of an exact choice are long.
      className="max-h-96 w-[min(20rem,calc(100vw-2rem))] overflow-y-auto p-1.5"
      rootClassName="min-w-0"
      trigger={
        <button
          type="button"
          disabled={disabled}
          aria-label={t("ask.modeChip", { name })}
          title={t("ask.modeChip", { name })}
          aria-describedby={forbidden ? "mode-chip-forbidden" : undefined}
          data-testid="mode-chip"
          onClick={() => setPrecise(false)}
          className={cn(
            "inline-flex h-8 max-w-full items-center gap-1.5 rounded px-2.5 text-xs font-medium text-ink-muted transition-colors sm:max-w-64",
            "hover:bg-surface-muted hover:text-ink disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:h-10",
          )}
        >
          <Gauge size={14} aria-hidden className="shrink-0" />
          {forbidden && (
            <>
              <TriangleAlert size={14} aria-hidden className="shrink-0 text-warn" data-testid="mode-chip-warning" />
              <span id="mode-chip-forbidden" className="sr-only">
                {t("agents.model.forbiddenNow")}
              </span>
            </>
          )}
          <span className="truncate">{name}</span>
          <ChevronDown size={12} aria-hidden className="shrink-0" />
        </button>
      }
    >
      {(close) =>
        precise || oneMode ? (
          <div key="precise">
            {modelChoice && <MenuList title={t("ask.model")} entries={modelEntries(close)} note={note} />}
            {effortChoice && <MenuList title={t("ask.effort")} entries={effortEntries(close)} takesFocus={!modelChoice} />}
          </div>
        ) : (
          <MenuList
            key="modes"
            title={t("ask.mode")}
            note={note}
            entries={[
              ...modes.map((mode) => ({
                key: mode.key,
                label: t(`ask.mode.${mode.key}`),
                hint: t(`ask.modeHint.${mode.key}`),
                checked: mode === current,
                onSelect: () => {
                  if (mode !== current) onChange({ model: mode.model, effort: mode.effort });
                  close();
                },
              })),
              ...(modelChoice || effortChoice
                ? [{ key: "precise", label: t("ask.modePrecise"), icon: SlidersHorizontal, onSelect: () => setPrecise(true) }]
                : []),
            ]}
          />
        )
      }
    </Popover>
  );
}
