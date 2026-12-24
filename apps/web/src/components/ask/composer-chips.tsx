// SPDX-License-Identifier: Apache-2.0
"use client";

import { FileText, Loader2, X } from "lucide-react";
import { fileErrorMessage, isImageName } from "@/lib/discussion-files";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { ImageThumb } from "./discussion-images";
import type { BoxChip } from "./use-composer-files";

const STATE_KEY = {
  uploading: "ask.fileUploading",
  reading: "ask.fileReading",
  ready: "ask.fileReady",
  failed: "ask.fileFailed",
} as const;

/** A file's size in the units a person reads, in their language (`12 kB`, `12 ko`). */
export function sizeOf(bytes: number, locale: string): string {
  const [value, unit] = bytes < 1024 ? [bytes, "byte"] : bytes < 1024 * 1024 ? [bytes / 1024, "kilobyte"] : [bytes / (1024 * 1024), "megabyte"];
  return new Intl.NumberFormat(locale, { style: "unit", unit, unitDisplay: "short", maximumFractionDigits: value < 10 ? 1 : 0 }).format(value);
}

/** The files of the message being written, each a chip with its name, size and where it stands; a failed one says why. */
export function FileChips({
  chips,
  onRemove,
  testid,
  disabled = false,
}: {
  chips: BoxChip[];
  onRemove: (chip: BoxChip) => void;
  /** The box's prefix for its test ids: `composer` in a discussion, `start` on the home. */
  testid: string;
  disabled?: boolean;
}) {
  const { t, locale } = useMessages();
  if (chips.length === 0) return null;
  const failures = chips.filter((chip) => chip.state === "failed" && chip.error);
  return (
    <div className="space-y-1.5 px-3 pt-3">
    <ul className="flex flex-wrap gap-2" data-testid={`${testid}-files`}>
      {chips.map((chip) => {
        const failed = chip.state === "failed";
        const working = chip.state === "uploading" || chip.state === "reading";
        return (
          <li
            key={chip.key}
            className={cn(
              "flex max-w-full items-center gap-2 rounded-md border py-1.5 pr-1 pl-2 text-xs",
              failed ? "border-failed-line bg-failed-soft" : "border-line bg-surface",
            )}
            data-state={chip.state}
          >
            {isImageName(chip.file.name) && !failed ? (
              <ChipThumb name={chip.file.name} preview={chip.preview ?? null} working={working} testid={testid} />
            ) : (
              <span
                className={cn(
                  "inline-flex size-7 shrink-0 items-center justify-center rounded",
                  failed ? "bg-failed text-surface" : "bg-surface-muted text-ink-muted",
                )}
              >
                {working ? <Loader2 size={14} className="motion-safe:animate-spin" aria-hidden /> : <FileText size={14} aria-hidden />}
              </span>
            )}
            <span className="min-w-0">
              <span className="block max-w-[14rem] truncate font-medium text-ink" data-verbatim title={chip.file.name}>
                {chip.file.name}
              </span>
              <span className={cn("block", failed ? "text-failed-ink" : "text-ink-muted")}>
                <span>{sizeOf(chip.file.size, locale)}</span>
                {chip.state !== "held" && (
                  <>
                    {" · "}
                    <span>{t(STATE_KEY[chip.state])}</span>
                  </>
                )}
              </span>
            </span>
            <button
              type="button"
              className="inline-flex size-6 shrink-0 items-center justify-center rounded text-ink-muted hover:bg-surface-muted hover:text-ink disabled:opacity-40"
              disabled={disabled}
              aria-label={t("ask.fileRemove", { name: chip.file.name })}
              onClick={() => onRemove(chip)}
            >
              <X size={13} aria-hidden />
            </button>
          </li>
        );
      })}
    </ul>
      {failures.map((chip) => {
        // An image the API refused says why, in the catalogue's words (S63-93b).
        const why = fileErrorMessage(chip.error ?? "upload");
        return (
          <p key={chip.key} role="alert" className="text-xs text-failed-ink" data-testid={`${testid}-file-error`}>
            <span data-verbatim>{chip.file.name}</span>
            {": "}
            <span>{t(why.key, why.values)}</span>
          </p>
        );
      })}
    </div>
  );
}

/** An image chip's preview (S63-93): the file the person chose, read locally; a click enlarges it. */
function ChipThumb({ name, preview, working, testid }: { name: string; preview: string | null; working: boolean; testid: string }) {
  return (
    <span className="relative inline-flex shrink-0" data-testid={`${testid}-image-preview`}>
      <ImageThumb src={preview} name={name} size={40} />
      {working && (
        <span className="pointer-events-none absolute inset-0 inline-flex items-center justify-center rounded-lg bg-surface/60">
          <Loader2 size={14} className="text-ink motion-safe:animate-spin" aria-hidden />
        </span>
      )}
    </span>
  );
}
