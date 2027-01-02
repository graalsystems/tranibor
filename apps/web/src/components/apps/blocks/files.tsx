// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The documents and photos of a card, read through `readAppItemFile`. A file was sent by anybody: its
 * bytes are never opened as a page of this origin. A photo is drawn in an image; the rest is saved.
 */
import type { AppFile } from "@tranibor/contracts/api";
import { useEffect, useState } from "react";
import { appApi, type AppSource } from "@/lib/apps/api";
import { useAppMessages } from "@/lib/apps/i18n";
import { phone } from "@/lib/apps/native";
import { cn } from "@/lib/cn";
import { ANYWHERE, BUTTONS, Sheet } from "./parts";

export type FileReader = { org: string; app: string; item: string; from: AppSource };

/** What an `<img>` draws and a script cannot hide in. */
const PICTURES = new Set(["image/jpeg", "image/png", "image/gif", "image/webp", "image/heic"]);

const read = ({ org, app, item, from }: FileReader, file: AppFile) =>
  appApi.itemFile(org, app, item, file.id, from);

async function save(reader: FileReader, file: AppFile): Promise<void> {
  const bytes = await read(reader, file);
  const type = file.media_type === "application/pdf" ? file.media_type : "application/octet-stream";
  // A web view saves nothing by itself: the phone application takes the bytes.
  const application = phone();
  if (application) return application.saveFile(file.name, type, new Blob([bytes], { type }));
  const url = URL.createObjectURL(new Blob([bytes], { type }));
  const link = document.createElement("a");
  link.href = url;
  // No path, and no mark that turns the end of a name around.
  link.download = file.name.replace(/[\\/\p{Cc}\p{Cf}]/gu, "_") || "file";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

function Picture({ reader, file }: { reader: FileReader; file: AppFile }) {
  const { t } = useAppMessages();
  const [url, setUrl] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const { org, app, item, from } = reader;
  const { screen, block } = from;
  const { id, media_type } = file;

  useEffect(() => {
    let wanted = true;
    let made: string | null = null;
    appApi.itemFile(org, app, item, id, { screen, block }).then(
      (bytes) => {
        if (!wanted) return;
        made = URL.createObjectURL(new Blob([bytes], { type: media_type }));
        setUrl(made);
      },
      () => {},
    );
    return () => {
      wanted = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [org, app, item, id, media_type, screen, block]);

  return (
    <>
      <button
        type="button"
        aria-label={file.name}
        disabled={!url}
        onClick={() => setOpen(true)}
        className="flex size-20 shrink-0 items-center justify-center overflow-hidden rounded border border-line bg-surface-muted text-xs text-ink-muted"
      >
        {url ? (
          // A blob of this page: the image component of the framework has nothing to do with it.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={url} alt="" className="size-full object-cover" />
        ) : (
          "…"
        )}
      </button>
      {open && url && (
        <Sheet title={file.name} onClose={() => setOpen(false)}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={url} alt={file.name} className="max-h-[65dvh] w-full object-contain" />
          <button type="button" className={BUTTONS.quiet} onClick={() => setOpen(false)}>
            {t("appsBlocks.close")}
          </button>
        </Sheet>
      )}
    </>
  );
}

export function CardFiles({
  reader,
  documents = [],
  photos = [],
}: {
  reader: FileReader;
  documents?: AppFile[];
  photos?: AppFile[];
}) {
  const { t } = useAppMessages();
  const [failed, setFailed] = useState(false);
  const pictures = photos.filter((file) => PICTURES.has(file.media_type));
  const rows = [...documents, ...photos.filter((file) => !PICTURES.has(file.media_type))];
  return (
    <>
      {pictures.length > 0 && (
        <div role="group" aria-label={t("appsBlocks.photos")} className="flex flex-wrap gap-2">
          {pictures.map((file) => (
            <Picture key={file.id} reader={reader} file={file} />
          ))}
        </div>
      )}
      {rows.length > 0 && (
        <ul aria-label={t("appsBlocks.documents")} className="flex flex-col gap-2">
          {rows.map((file) => (
            <li key={file.id} className="min-w-0">
              <button
                type="button"
                className={cn(BUTTONS.quiet, "w-full justify-start text-left underline")}
                onClick={() => {
                  setFailed(false);
                  save(reader, file).catch(() => setFailed(true));
                }}
              >
                <bdi className={ANYWHERE}>{file.name}</bdi>
              </button>
            </li>
          ))}
        </ul>
      )}
      {failed && (
        <p role="alert" className="text-sm text-danger-text">
          {t("appsBlocks.openFailed")}
        </p>
      )}
    </>
  );
}
