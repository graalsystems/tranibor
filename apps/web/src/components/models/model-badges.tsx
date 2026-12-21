// SPDX-License-Identifier: Apache-2.0
"use client";

import { Badge } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { CLASS_LABEL, modalityWord } from "@/lib/library-model-words";
import { DATA_CLASSES } from "@/lib/library-models";
import type { DataClass } from "@/lib/types";

/**
 * What the Library's list (S106-16) and the administrator's catalogue (S106-18) both say of a model in the
 * same words: the data classes it may be used for, and what it reads and writes.
 */
/** What a model reads or writes: a label and one badge per modality, or "Not stated" when the API said nothing. */
export function Modalities({ label, kinds }: { label: string; kinds: string[] | null }) {
  const { t } = useMessages();
  return (
    <span className="flex flex-wrap items-center gap-1">
      <span className="text-ink-muted">{label}</span>
      {kinds ? (
        kinds.map((kind) => (
          <Badge key={kind} tone="neutral">
            {modalityWord(t, kind)}
          </Badge>
        ))
      ) : (
        <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>
      )}
    </span>
  );
}

/** The classes of data a model may be used for; `undefined` is "not assessed yet", never "none". */
export function UsableFor({ classes }: { classes: readonly DataClass[] | undefined }) {
  const { t } = useMessages();
  if (!classes) return <span className="text-ink-muted">{t("partsB.libraryModels.notAssessed")}</span>;
  const held = DATA_CLASSES.filter((c) => classes.includes(c));
  if (held.length === 0) return <span className="text-ink-muted">{t("partsB.libraryModels.noClass")}</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {held.map((c) => (
        <Badge key={c} tone="ok">
          {t(CLASS_LABEL[c])}
        </Badge>
      ))}
    </span>
  );
}
