// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { assistantsApi } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

/**
 * The images of a discussion (S63-93): a thumbnail in the composer while the message is written, thumbnails in
 * the person's message once sent, and a click (or Enter) that enlarges one. The thumbnails of a sent message are
 * the API's re-encoding (`…/files/{id}/content`, same-origin, no metadata); a chip being written shows the file
 * the person chose, read locally (`blob:`), never sent anywhere else.
 */

/** A local preview of a `File`, released when the chip goes away. */
export function useObjectUrl(file: File | null): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!file || typeof URL.createObjectURL !== "function") return;
    const made = URL.createObjectURL(file);
    setUrl(made);
    return () => {
      URL.revokeObjectURL(made);
      setUrl(null);
    };
  }, [file]);
  return url;
}

/** The enlarged image: a native modal `<dialog>` (focus kept inside, Escape closes, the page behind inert). */
export function ImageViewer({ src, name, onClose }: { src: string; name: string; onClose: () => void }) {
  const { t } = useMessages();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || dialog.open) return;
    // jsdom has no `showModal`: the attribute is enough to show it there.
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  }, []);
  return (
    // A click on the backdrop (the dialog itself, outside the figure) closes it, as Escape does.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onClose={onClose}
      onCancel={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      data-testid="image-viewer"
      className="m-auto max-h-[92dvh] max-w-[92vw] overflow-visible bg-transparent p-0 backdrop:bg-black/70"
    >
      <figure className="relative flex flex-col items-center gap-2">
        {/* A served file, same-origin: `next/image` would add an optimiser in front of it. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt={name} className="max-h-[84dvh] max-w-[92vw] rounded-lg object-contain shadow-2xl" />
        <figcaption id={titleId} className="max-w-[80vw] truncate text-xs text-white/85" data-verbatim>
          {name}
        </figcaption>
        <button
          type="button"
          autoFocus
          onClick={onClose}
          aria-label={t("ask.imageClose")}
          className="absolute -right-3 -top-3 inline-flex size-8 items-center justify-center rounded-full bg-surface text-ink shadow-md ring-1 ring-line hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          <X size={16} aria-hidden />
        </button>
      </figure>
    </dialog>
  );
}

/** One thumbnail that enlarges on click; `size` in pixels (square, the image covers it). */
export function ImageThumb({ src, name, size = 56 }: { src: string | null; name: string; size?: number }) {
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const box = { width: size, height: size };
  if (!src || failed) {
    return (
      <span
        style={box}
        className="inline-flex shrink-0 items-center justify-center rounded-lg bg-surface-muted text-[10px] uppercase text-ink-muted ring-1 ring-line"
        aria-hidden
      >
        img
      </span>
    );
  }
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t("ask.imageOpen", { name })}
        style={box}
        className="group relative shrink-0 overflow-hidden rounded-lg ring-1 ring-line transition hover:ring-ink-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        data-testid="image-thumb"
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt="" className="size-full object-cover" onError={() => setFailed(true)} />
      </button>
      {open && <ImageViewer src={src} name={name} onClose={() => setOpen(false)} />}
    </>
  );
}

/**
 * The images a sent message of the person carries: their thumbnails, above the bubble, right-aligned like it.
 * The names come from the discussion's files (the alternative text and the viewer's caption).
 */
export function MessageImages({ conversation, ids }: { conversation: string; ids: readonly string[] }) {
  const { t } = useMessages();
  const files = useQuery({
    queryKey: ["conversation-files", conversation],
    queryFn: () => assistantsApi.conversationFiles(conversation),
    enabled: ids.length > 0,
  });
  if (ids.length === 0) return null;
  const names = new Map((files.data?.items ?? []).map((f) => [f.id, f.filename]));
  return (
    <ul className="flex flex-wrap justify-end gap-2" aria-label={t("ask.imagesOfMessage", { n: ids.length })} data-testid="message-images">
      {ids.map((id) => (
        <li key={id}>
          <ImageThumb src={assistantsApi.conversationImageUrl(conversation, id)} name={names.get(id) ?? t("ask.imageUnnamed")} size={ids.length === 1 ? 160 : 96} />
        </li>
      ))}
    </ul>
  );
}
