// SPDX-License-Identifier: Apache-2.0
"use client";

/** The camera of a `start` block and what became of each photo (S112-32). */
import { useId, useRef } from "react";
import { buttonClasses } from "@/components/ui-base";
import { useAppMessages } from "@/lib/apps/i18n";

export type Photo = {
  local: string;
  name: string;
  thumb: string | null;
  state: "preparing" | "uploading" | "done" | "failed" | "type" | "size";
  id?: string;
  expires_at?: string;
  /** Kept to send again. */
  blob?: Blob;
};

export function PhotosField({
  photos,
  max,
  disabled,
  onChoose,
  onRetry,
  onRemove,
}: {
  photos: Photo[];
  max: number;
  disabled?: boolean;
  onChoose: (files: File[]) => void;
  onRetry: (photo: Photo) => void;
  onRemove: (photo: Photo) => void;
}) {
  const { t } = useAppMessages();
  const input = useRef<HTMLInputElement>(null);
  const id = useId();
  const words = {
    preparing: t("appsStart.preparing"),
    uploading: t("appsStart.uploading"),
    done: t("appsStart.uploaded"),
    failed: t("appsStart.uploadFailed"),
    type: t("appsStart.wrongType"),
    size: t("appsStart.tooBig"),
  };
  const held = photos.filter((p) => p.state !== "type" && p.state !== "size").length;

  return (
    <div className="flex flex-col gap-2">
      <input
        ref={input}
        id={id}
        data-testid="photos"
        type="file"
        accept="image/*"
        multiple
        className="hidden"
        onChange={(event) => {
          onChoose(Array.from(event.target.files ?? []));
          // The same file may be chosen again after it was removed.
          event.target.value = "";
        }}
      />
      {photos.length > 0 && (
        <ul className="flex flex-col gap-2">
          {photos.map((photo) => (
            <li key={photo.local} className="flex items-center gap-3 rounded border border-line p-2">
              {photo.thumb ? (
                // A `data:` address made on this phone: nothing for the image optimiser.
                // eslint-disable-next-line @next/next/no-img-element
                <img src={photo.thumb} alt="" className="size-14 shrink-0 rounded object-cover" />
              ) : (
                <span aria-hidden className="size-14 shrink-0 rounded bg-surface-sunken" />
              )}
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm text-ink">
                  <bdi>{photo.name}</bdi>
                </p>
                <p
                  role={photo.state === "done" ? undefined : "status"}
                  className={
                    photo.state === "failed" || photo.state === "type" || photo.state === "size"
                      ? "text-sm text-danger-text"
                      : "text-sm text-ink-muted"
                  }
                >
                  {words[photo.state]}
                </p>
                <div className="flex flex-wrap gap-2">
                  {photo.state === "failed" && (
                    <button
                      type="button"
                      className={buttonClasses("secondary", "md", "min-h-11 text-sm")}
                      disabled={disabled}
                      onClick={() => onRetry(photo)}
                    >
                      {t("appsStart.tryAgain")}
                    </button>
                  )}
                  <button
                    type="button"
                    className={buttonClasses("ghost", "md", "-ml-3 min-h-11 text-sm")}
                    disabled={disabled}
                    aria-label={t("appsStart.removeNamed", { name: photo.name })}
                    onClick={() => onRemove(photo)}
                  >
                    {t("appsStart.remove")}
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      <button
        type="button"
        className={buttonClasses("secondary", "lg", "min-h-12 w-full")}
        disabled={disabled || held >= max}
        onClick={() => input.current?.click()}
      >
        <svg aria-hidden viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M3 8h4l2-3h6l2 3h4v11H3zM12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7Z" />
        </svg>
        {t("appsStart.addPhotos")}
      </button>
      <p className="text-xs text-ink-muted">{t("appsStart.photosMax", { max })}</p>
    </div>
  );
}
