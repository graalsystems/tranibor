// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Gauge } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type ReactNode } from "react";
import { EffortSelect } from "@/components/effort-select";
import { openDiscussion } from "@/lib/ask-api";
import { aboutOf, EVERYTHING, type Focus } from "@/lib/ask-focus";
import { handOver } from "@/lib/ask-handoff";
import { assistantsApi } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { isImageName } from "@/lib/discussion-files";
import type { Effort } from "@/lib/types";
import type { ConversationUpdate } from "@tranibor/contracts/api";
import { SourcesChip } from "./sources-chip";
import { isModelRefusal, ModelChip, useConversationModels } from "./model-chip";
import { SuggestionChips } from "./suggestions";
import { Composer, type ComposerHandle, type ComposerSendOptions } from "./composer";
import { ComposerAssist } from "./assist/composer-assist";
import { usePendingFiles } from "./use-pending-files";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { MeDto } from "@/lib/types";

/** The questions offered under the box, until the server computes them from the person's state (S63-57). */
export const SUGGESTIONS = ["ask.home.suggest.waiting", "ask.home.suggest.week", "ask.home.suggest.find", "ask.home.suggest.draft"] as const satisfies readonly MessageKey[];

/** The name to greet: the identity provider's given name, else the first word of the display name; never an address. */
export function firstName(me: Pick<MeDto, "display_name"> & { given_name?: string | null } | null | undefined): string | null {
  const given = me?.given_name?.trim();
  if (given) return given;
  const word = me?.display_name?.trim().split(/\s+/)[0];
  return word && !word.includes("@") ? word : null;
}

export interface AskStartProps {
  /**
   * `page` (default): the `/ask` start screen, with its own heading and static ideas. `hero`: the box of the
   * console's home, which brings its own heading; it glows softly and offers the questions computed from the
   * person's state (`GET /me/suggestions`). A chosen one fills the box, as an idea of `/ask` does.
   */
  variant?: "page" | "hero";
  /** What the discussion is about; everything by default. */
  focus?: Focus;
  /** Extra controls in the box's tool row (the home's scope chip). */
  controls?: ReactNode;
}

/**
 * The Ask home (S63-90): a greeting, the discussion's own box (`Composer`, ADR 0361 §1), larger, and a few questions
 * to start from. What is typed and not sent is kept for the tab. Sending opens a discussion
 * (`POST /me/conversations` in the current organisation, never reusing one), uploads the files given here to it,
 * hands the message over in memory and goes to `/ask/<id>`, where it is sent and its answer streams. A file that
 * fails keeps the person here, the discussion already opened is the one the next attempt uses. The reasoning
 * effort chosen here is set on the discussion (`PATCH`, ADR 0255) before the message is handed over, so the first
 * answer already runs at it; the default (the agent's) sends nothing. The model chosen here (S63-92, ADR 0327) is
 * sent with the opening (`POST`), so a model the discussion may not be given is refused before any discussion
 * exists, keeps the person here and says so; one changed after the opening (a retry after a failed file) goes with
 * the effort, in the `PATCH`. With Research on, the hand-over says so: the discussion starts the research job with the
 * text instead of a turn (S63-78).
 */
export function AskStart({ variant = "page", focus = EVERYTHING, controls }: AskStartProps = {}) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const { me, org } = useSession();
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [research, setResearch] = useState(false);
  // null: the discussion follows its agent's effort (the default, nothing to send).
  const [effort, setEffort] = useState<Effort | null>(null);
  const opened = useRef<string | null>(null);
  // The effort the opened discussion carries already: a retry after a failed file does not set it twice.
  const applied = useRef<Effort | null>(null);
  // null: the assistant version's model (the default, nothing to send); the one set already, as for the effort.
  const [model, setModel] = useState<string | null>(null);
  const appliedModel = useRef<string | null>(null);
  const models = useConversationModels({ org: org || null });
  const files = usePendingFiles();
  const composer = useRef<ComposerHandle>(null);
  const titleId = useId();
  const name = firstName(me);
  const hero = variant === "hero";
  // The suggestions are about what the box's question will be about (ADR 0361 §3): the chosen scope.
  const about = focus.kind === "organisation" ? null : (aboutOf(focus).ref ?? null);
  const suggestions = useQuery({
    queryKey: ["me-suggestions", org, about],
    queryFn: () => assistantsApi.suggestions({ org, ...(about ? { about } : {}) }),
    staleTime: 60_000,
    enabled: hero,
  });

  /** Opens the discussion and hands it the message; false when it stays here, with the text in its box. */
  async function start(value: string, options?: ComposerSendOptions): Promise<boolean> {
    setOpening(true);
    setError(null);
    try {
      let id = opened.current;
      if (!id) {
        const conversation = await openDiscussion(focus, { org: org || undefined, ...(model ? { model } : {}) });
        id = conversation.id;
        opened.current = id;
        appliedModel.current = model;
        client.setQueryData(["conversation", id], conversation);
        void client.invalidateQueries({ queryKey: ["my-conversations"] });
      }
      const change: ConversationUpdate = {};
      if (effort !== applied.current) change.effort = effort;
      if (model !== appliedModel.current) change.model = model;
      if (Object.keys(change).length > 0) {
        client.setQueryData(["conversation", id], await assistantsApi.updateConversation(id, change));
        applied.current = effort;
        appliedModel.current = model;
      }
      const sent = await files.upload(id);
      if (sent === null) {
        setOpening(false);
        return false;
      }
      // The images among the files (S63-93) show with the message while its first answer is on its way.
      const images = sent.filter((f) => isImageName(f.file.name)).map((f) => f.id as string);
      handOver(id, {
        text: value,
        files: sent.map((f) => f.id as string),
        ...(images.length > 0 ? { images } : {}),
        ...(research ? { research: true } : {}),
        ...(options?.mentions ? { mentions: options.mentions } : {}),
      });
      router.push(`/ask/${encodeURIComponent(id)}`);
      return true;
    } catch (cause) {
      setError(isModelRefusal(cause) ? t("ask.modelRefused") : t("ask.home.openFailed"));
      setOpening(false);
      return false;
    }
  }

  const suggest = (question: string) => composer.current?.suggest(question);

  return (
    <section
      aria-labelledby={hero ? undefined : titleId}
      aria-label={hero ? t("ask.composerLabel") : undefined}
      className={cn("mx-auto flex w-full max-w-3xl flex-col items-stretch gap-6", !hero && "pt-[12vh] pb-10")}
    >
      {!hero && (
        <h1 id={titleId} className="text-center text-3xl font-semibold tracking-tight text-ink">
          {name ? t("ask.home.hello", { name }) : t("ask.home.helloAnonymous")}
        </h1>
      )}
      <Composer
        ref={composer}
        variant="start"
        assist={ComposerAssist}
        glow={hero}
        focusOnMount
        kept={org ? `start.${hero ? "home" : "ask"}:${org}` : undefined}
        keepWhileSending
        locked={opening}
        files={{ pending: files }}
        research={{ on: research, onChange: setResearch }}
        placeholder={t("ask.home.placeholder")}
        onSend={start}
        tools={
          <>
            {/* A compact chip: the effort the whole discussion starts with, the thread can change it later. The icon
                and the word say what the choice is about; the select's own name stays the full "Reasoning effort". */}
            <div className="flex items-center gap-1 text-xs text-ink-muted" data-testid="start-effort">
              <Gauge size={16} aria-hidden className="shrink-0" />
              <span aria-hidden data-testid="start-effort-cue">
                {t("ask.effortShort")}
              </span>
              {/* No fixed width: the select is as wide as its longest choice, in either language (a `w-28` box cut
                  the French default label short). */}
              <EffortSelect compact label={t("ask.effort")} value={effort} inherit={t("ask.effortAgents")} disabled={opening} onChange={setEffort} />
            </div>
            <ModelChip models={models.data} value={model} disabled={opening} onChange={setModel} />
            <SourcesChip disabled={opening} />
            {controls}
          </>
        }
      />
      {opening && (
        <p role="status" className="text-center text-sm text-ink-muted">
          {t("ask.home.opening")}
        </p>
      )}
      {error && (
        <p role="alert" className="text-center text-sm text-failed-ink">
          {error}
        </p>
      )}
      {hero ? (
        <SuggestionChips items={suggestions.data?.items ?? []} disabled={opening} onChoose={suggest} />
      ) : (
      <ul aria-label={t("ask.home.suggestions")} className="flex flex-wrap justify-center gap-2">
        {SUGGESTIONS.map((key) => (
          <li key={key}>
            <button
              type="button"
              disabled={opening}
              onClick={() => suggest(t(key))}
              className="rounded-pill border border-line px-3 py-1.5 text-[13px] text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink disabled:opacity-40 pointer-coarse:min-h-11"
            >
              {t(key)}
            </button>
          </li>
        ))}
      </ul>
      )}
    </section>
  );
}
