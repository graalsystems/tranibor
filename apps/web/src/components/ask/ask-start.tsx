// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, Gauge, Paperclip, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { EffortSelect } from "@/components/effort-select";
import { openDiscussion } from "@/lib/ask-api";
import { EVERYTHING, type Focus } from "@/lib/ask-focus";
import { handOver } from "@/lib/ask-handoff";
import { assistantsApi } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import {
  DISCUSSION_ACCEPT,
  fileErrorMessage,
  fileErrorOf,
  isImageName,
  namedPaste,
  refusalAtDrop,
  type FileChip,
  type FileState,
} from "@/lib/discussion-files";
import type { Effort } from "@/lib/types";
import { Textarea } from "@/components/ui";
import type { ConversationUpdate } from "@tranibor/contracts/api";
import { SourcesChip } from "./sources-chip";
import { isModelRefusal, ModelChip, useConversationModels } from "./model-chip";
import { SuggestionChips } from "./suggestions";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { MeDto } from "@/lib/types";
import { ImageThumb, previewOf } from "./discussion-images";

/** The tallest the start box grows before it scrolls inside, in pixels. */
export const START_MAX_PX = 320;

/** The questions offered under the box, until the server computes them from the person's state (S63-57). */
export const SUGGESTIONS = ["ask.home.suggest.waiting", "ask.home.suggest.week", "ask.home.suggest.find", "ask.home.suggest.draft"] as const satisfies readonly MessageKey[];

/** A file given before the discussion exists: `held` until the message goes, then uploaded to the new discussion. */
export type StartFile = Omit<FileChip, "state"> & { state: FileState | "held" };

/** The name to greet: the identity provider's given name, else the first word of the display name; never an address. */
export function firstName(me: Pick<MeDto, "display_name"> & { given_name?: string | null } | null | undefined): string | null {
  const given = me?.given_name?.trim();
  if (given) return given;
  const word = me?.display_name?.trim().split(/\s+/)[0];
  return word && !word.includes("@") ? word : null;
}

let counter = 0;

const STATE_KEY = {
  uploading: "ask.fileUploading",
  reading: "ask.fileReading",
  ready: "ask.fileReady",
  failed: "ask.fileFailed",
} as const;

function carriesFiles(data: DataTransfer | null): boolean {
  return !!data && Array.from(data.types ?? []).includes("Files");
}

export interface AskStartProps {
  /**
   * `page` (default): the `/ask` start screen, with its own heading and static ideas. `hero`: the box of the
   * console's home, which brings its own heading; it glows softly and offers the questions computed from the
   * person's state (`GET /me/suggestions`), a chosen one being sent at once.
   */
  variant?: "page" | "hero";
  /** What the discussion is about; everything by default. */
  focus?: Focus;
  /** Extra controls in the box's tool row (the home's scope chip). */
  controls?: ReactNode;
}

/**
 * The Ask home (S63-90): a greeting, one large box and a few questions to start from. Sending opens a discussion
 * (`POST /me/conversations` in the current organisation, never reusing one), uploads the files given here to it,
 * hands the message over in memory and goes to `/ask/<id>`, where it is sent and its answer streams. A file that
 * fails keeps the person here, the discussion already opened is the one the next attempt uses. The reasoning
 * effort chosen here is set on the discussion (`PATCH`, ADR 0255) before the message is handed over, so the first
 * answer already runs at it; the default (the agent's) sends nothing. The model chosen here (S63-92, ADR 0264) is
 * sent with the opening (`POST`), so a model the discussion may not be given is refused before any discussion
 * exists, keeps the person here and says so; one changed after the opening (a retry after a failed file) goes with
 * the effort, in the `PATCH`.
 */
export function AskStart({ variant = "page", focus = EVERYTHING, controls }: AskStartProps = {}) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const { me, org } = useSession();
  const [text, setText] = useState("");
  const [files, setFiles] = useState<StartFile[]>([]);
  const [notes, setNotes] = useState<string[]>([]);
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  // null: the discussion follows its agent's effort (the default, nothing to send).
  const [effort, setEffort] = useState<Effort | null>(null);
  const opened = useRef<string | null>(null);
  // The effort the opened discussion carries already: a retry after a failed file does not set it twice.
  const applied = useRef<Effort | null>(null);
  // null: the assistant version's model (the default, nothing to send); the one set already, as for the effort.
  const [model, setModel] = useState<string | null>(null);
  const appliedModel = useRef<string | null>(null);
  const models = useConversationModels({ org: org || null });
  const field = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const hintId = useId();
  const titleId = useId();
  const name = firstName(me);
  const hero = variant === "hero";
  const suggestions = useQuery({
    queryKey: ["me-suggestions", org],
    queryFn: () => assistantsApi.suggestions({ org }),
    staleTime: 60_000,
    enabled: hero,
  });

  useEffect(() => {
    field.current?.focus();
  }, []);

  // Grow to the text: measure from "auto" so the box also shrinks when text is removed.
  useLayoutEffect(() => {
    const el = field.current;
    if (!el) return;
    el.style.height = "auto";
    const wanted = el.scrollHeight;
    if (wanted > 0) el.style.height = `${Math.min(wanted, START_MAX_PX)}px`;
    el.style.overflowY = wanted > START_MAX_PX ? "auto" : "hidden";
  }, [text]);

  const patch = (key: string, change: Partial<StartFile>) => setFiles((all) => all.map((f) => (f.key === key ? { ...f, ...change } : f)));

  function add(given: File[]) {
    if (opening) return;
    const refused: string[] = [];
    const accepted: StartFile[] = [];
    // A pasted screenshot comes as `image.png`, or with no name: it gets one that says when (S63-93).
    for (const file of given.map((f) => namedPaste(f))) {
      const why = refusalAtDrop(file, files.length + accepted.length);
      if (why) refused.push(t(why.key, why.values));
      else accepted.push({ key: `s${++counter}`, file, state: "held", preview: previewOf(file) });
    }
    setNotes(refused);
    if (accepted.length > 0) setFiles((all) => [...all, ...accepted]);
  }

  function remove(chip: StartFile) {
    setFiles((all) => all.filter((f) => f.key !== chip.key));
    if (chip.preview) URL.revokeObjectURL(chip.preview);
    if (chip.id && opened.current) void assistantsApi.deleteConversationFile(opened.current, chip.id).catch(() => undefined);
  }

  /** Uploads what is not on the server yet; the files once there, or null when one did not make it. */
  async function upload(id: string): Promise<StartFile[] | null> {
    const done = await Promise.all(
      files.map(async (chip): Promise<StartFile> => {
        if (chip.state === "ready" && chip.id) return chip;
        // Only an upload that did not go through is tried again: a file the API could not read or refused stays so.
        if (chip.state === "failed" && chip.error && chip.error !== "upload") return chip;
        patch(chip.key, { state: "uploading", error: undefined });
        try {
          const stored = await assistantsApi.uploadConversationFile(id, chip.file, () => patch(chip.key, { state: "reading" }));
          const next: StartFile = { ...chip, state: stored.state, id: stored.id, error: stored.state === "failed" ? "read" : undefined };
          patch(chip.key, next);
          return next;
        } catch (cause) {
          const next: StartFile = { ...chip, state: "failed", error: fileErrorOf(cause) };
          patch(chip.key, next);
          return next;
        }
      }),
    );
    if (done.length > 0) void client.invalidateQueries({ queryKey: ["conversation-files", id] });
    return done.every((f) => f.state === "ready" && f.id) ? done : null;
  }

  async function start(question?: string) {
    const value = (question ?? text).trim();
    if (!value || opening) return;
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
      const sent = await upload(id);
      if (sent === null) {
        setOpening(false);
        return;
      }
      // The images among the files (S63-93) show with the message while its first answer is on its way.
      const images = sent.filter((f) => isImageName(f.file.name)).map((f) => f.id as string);
      handOver(id, { text: value, files: sent.map((f) => f.id as string), ...(images.length > 0 ? { images } : {}) });
      router.push(`/ask/${encodeURIComponent(id)}`);
    } catch (cause) {
      setError(isModelRefusal(cause) ? t("ask.modelRefused") : t("ask.home.openFailed"));
      setOpening(false);
    }
  }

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
      <div className="relative">
        {hero && (
          <span
            aria-hidden
            data-testid="start-glow"
            className="pointer-events-none absolute -inset-1.5 rounded-panel border border-primary-line bg-primary-subtle opacity-70 blur-[2px] motion-safe:animate-pulse motion-safe:[animation-duration:5s]"
          />
        )}
      {/* Dropping is a pointer shortcut; the paperclip is the keyboard path. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <form
        data-testid="start-composer"
        aria-busy={opening}
        className={cn(
          "relative rounded-panel border border-line-strong bg-raised px-3 pt-3 pb-2 shadow-sm transition-colors focus-within:border-ink-subtle",
          dragging && "border-dashed border-primary",
        )}
        onDragOver={(event) => {
          if (!carriesFiles(event.dataTransfer)) return;
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          setDragging(false);
          if (!carriesFiles(event.dataTransfer)) return;
          event.preventDefault();
          add(Array.from(event.dataTransfer.files));
        }}
        onSubmit={(event) => {
          event.preventDefault();
          void start();
        }}
      >
        {files.length > 0 && <StartChips files={files} onRemove={remove} disabled={opening} />}
        <Textarea
          ref={field}
          rows={2}
          aria-label={t("ask.composerLabel")}
          aria-describedby={hintId}
          placeholder={t("ask.home.placeholder")}
          value={text}
          onChange={(event) => setText(event.target.value)}
          onPaste={(event) => {
            if (event.clipboardData.files.length > 0 && !event.clipboardData.getData("text/plain")) {
              event.preventDefault();
              add(Array.from(event.clipboardData.files));
            }
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void start();
            }
          }}
          // The box is the rounded frame around it: the field itself has no border of its own.
          className="block min-h-12 resize-none rounded-none border-0 bg-transparent px-1 py-0 text-[15px] leading-relaxed placeholder:text-ink-placeholder pointer-coarse:min-h-12"
        />
        <p id={hintId} className="sr-only">
          {t("ask.hint")} {t("ask.attachHint")}
        </p>
        {dragging && (
          <p role="status" className="px-1 text-xs text-ink-muted">
            {t("ask.dropHere")}
          </p>
        )}
        <div className="mt-1 flex items-center justify-between gap-2">
          <input
            ref={picker}
            type="file"
            multiple
            hidden
            accept={DISCUSSION_ACCEPT}
            data-testid="start-file-input"
            onChange={(event) => {
              add(Array.from(event.target.files ?? []));
              event.target.value = "";
            }}
          />
          <div className="flex min-w-0 flex-wrap items-center gap-1">
            <button
              type="button"
              aria-label={t("ask.attach")}
              title={t("ask.attachHint")}
              disabled={opening}
              onClick={() => picker.current?.click()}
              className="inline-flex size-8 shrink-0 items-center justify-center rounded text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink disabled:opacity-40 pointer-coarse:size-11"
            >
              <Paperclip size={18} aria-hidden />
            </button>
            {/* A compact chip: the effort the whole discussion starts with, the thread can change it later. The icon
                and the word say what the choice is about; the select's own name stays the full "Reasoning effort". */}
            <div className="flex items-center gap-1 text-xs text-ink-muted" data-testid="start-effort">
              <Gauge size={16} aria-hidden className="shrink-0" />
              <span aria-hidden data-testid="start-effort-cue">
                {t("ask.effortShort")}
              </span>
              {/* No fixed width: the select is as wide as its longest choice, in either language (a `w-28` box cut
                  the French default label short). */}
              <EffortSelect
                compact
                label={t("ask.effort")}
                value={effort}
                inherit={t("ask.effortAgents")}
                disabled={opening}
                onChange={setEffort}
              />
            </div>
            <ModelChip models={models.data} value={model} disabled={opening} onChange={setModel} />
            <SourcesChip disabled={opening} />
            {controls}
          </div>
          <button
            type="submit"
            aria-label={t("ask.send")}
            title={t("ask.hint")}
            disabled={!text.trim() || opening}
            className="inline-flex size-8 shrink-0 items-center justify-center rounded bg-inverse text-inverse-ink transition-colors hover:bg-inverse-hover disabled:cursor-not-allowed disabled:opacity-30 pointer-coarse:size-11"
          >
            <ArrowUp size={18} aria-hidden strokeWidth={2.25} />
          </button>
        </div>
      </form>
      </div>
      {opening && (
        <p role="status" className="text-center text-sm text-ink-muted">
          {t("ask.home.opening")}
        </p>
      )}
      {notes.map((note) => (
        <p key={note} role="alert" className="text-center text-sm text-failed-ink">
          {note}
        </p>
      ))}
      {error && (
        <p role="alert" className="text-center text-sm text-failed-ink">
          {error}
        </p>
      )}
      {hero ? (
        <SuggestionChips items={suggestions.data?.items ?? []} disabled={opening} onChoose={(question) => void start(question)} />
      ) : (
      <ul aria-label={t("ask.home.suggestions")} className="flex flex-wrap justify-center gap-2">
        {SUGGESTIONS.map((key) => (
          <li key={key}>
            <button
              type="button"
              disabled={opening}
              onClick={() => {
                setText(t(key));
                field.current?.focus();
              }}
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

/** The files of the first message: their name, where they stand once sending began, a way to take one back. */
function StartChips({ files, onRemove, disabled }: { files: StartFile[]; onRemove: (chip: StartFile) => void; disabled: boolean }) {
  const { t } = useMessages();
  return (
    <ul className="mb-2 flex flex-wrap gap-2" data-testid="start-files">
      {files.map((chip) => (
        <li
          key={chip.key}
          data-state={chip.state}
          className={cn(
            "flex max-w-full items-center gap-2 rounded-md border bg-surface px-2 py-1 text-xs",
            chip.state === "failed" ? "border-failed-line" : "border-line",
          )}
        >
          {chip.preview && chip.state !== "failed" ? (
            <span className="inline-flex shrink-0" data-testid="start-image-preview">
              <ImageThumb src={chip.preview} name={chip.file.name} size={32} />
            </span>
          ) : (
            <Paperclip size={12} aria-hidden className="shrink-0 text-ink-subtle" />
          )}
          <span className="truncate text-ink" data-verbatim>
            {chip.file.name}
          </span>
          {chip.state !== "held" && <span className={chip.state === "failed" ? "text-failed-ink" : "text-ink-muted"}>{t(STATE_KEY[chip.state])}</span>}
          <button
            type="button"
            disabled={disabled}
            aria-label={t("ask.fileRemove", { name: chip.file.name })}
            onClick={() => onRemove(chip)}
            className="inline-flex size-5 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink disabled:opacity-40"
          >
            <X size={12} aria-hidden />
          </button>
          {chip.state === "failed" && chip.error && (
            <span role="alert" className="basis-full text-failed-ink">
              {t(fileErrorMessage(chip.error).key, fileErrorMessage(chip.error).values)}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
