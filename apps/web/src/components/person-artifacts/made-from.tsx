// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ArtifactProvenance, ArtifactSource } from "@tranibor/contracts/schemas";
import { useState } from "react";
import { sourceTitle } from "@/components/ask/source-list";
import { Badge, LEGENDE } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

type Kind = ArtifactSource["kind"];

/** The kinds of source, in the order they are named: what the organisation holds first, the open web last but one. */
const KINDS: readonly Kind[] = ["knowledge", "connector", "file", "web", "platform"];
/** How many sources of a kind are named before "and N more": the restricted ones come first, so none is behind it. */
export const SHOWN = 5;

/** The restricted sources first, each group in the order the server gave (the order first read). */
const restrictedFirst = (sources: readonly ArtifactSource[]) => [...sources.filter((s) => s.restricted), ...sources.filter((s) => !s.restricted)];

/**
 * What a version was made from (S95-05 and S95-07, ADR 0295 §10): the sources its discussion had read when it was
 * written, as the server recorded them, grouped by kind, the restricted ones marked. It shows the record and
 * nothing else: no source is asked anything, so a label is all a reader learns of a source they may not read.
 * The share dialog names them before the person shares, and the artifact's page shows them to a reader.
 */
export function MadeFrom({
  provenance,
  restricted,
  as: Title = "h3",
  title,
}: {
  provenance: ArtifactProvenance | null | undefined;
  /** Whether the version itself is restricted: said above its sources, with the reason. */
  restricted: boolean;
  /** The level of its title where it stands: under a dialog's title, or under a page's. */
  as?: "h2" | "h3";
  /** Its title, where two versions' sources are named in one place; "Made from" otherwise. */
  title?: string;
}) {
  const { t } = useMessages();
  const [opened, setOpened] = useState<readonly Kind[]>([]);
  const named = title ?? t("shell.artifacts.from.title");
  const sources = provenance?.sources ?? [];
  const groups = KINDS.map((kind) => ({ kind, sources: restrictedFirst(sources.filter((s) => s.kind === kind)) })).filter((group) => group.sources.length > 0);
  return (
    <section aria-label={named} data-testid="made-from" className="space-y-2 text-sm">
      <Title className={LEGENDE}>{named}</Title>
      {restricted && (
        <p className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
          <Badge tone="warn">{t("ask.artifactRestricted")}</Badge>
          {t("ask.artifactRestrictedWhy")}
        </p>
      )}
      {groups.length === 0 ? (
        <p className="text-xs text-ink-muted">{t("shell.artifacts.from.nothing")}</p>
      ) : (
        <dl className="space-y-2">
          {groups.map((group) => {
            const shown = opened.includes(group.kind) ? group.sources : group.sources.slice(0, SHOWN);
            const more = group.sources.length - shown.length;
            return (
              <div key={group.kind} data-testid={`made-from-${group.kind}`}>
                <dt className="text-xs text-ink-muted">{t(`shell.artifacts.from.kind.${group.kind}`)}</dt>
                <dd>
                  <ul className="flex flex-wrap gap-x-3 gap-y-1">
                    {shown.map((source, index) => (
                      <li key={index} className="inline-flex min-w-0 items-center gap-1.5">
                        <span className="min-w-0 break-words" data-verbatim>
                          {sourceTitle({ title: source.label, title_key: source.label_key, params: source.label_params }, t)}
                        </span>
                        {source.restricted && <Badge tone="warn">{t("ask.artifactRestricted")}</Badge>}
                      </li>
                    ))}
                    {more > 0 && (
                      <li>
                        <button type="button" className="text-accent-strong underline-offset-2 hover:underline" onClick={() => setOpened([...opened, group.kind])}>
                          {t("shell.artifacts.from.more", { n: more })}
                        </button>
                      </li>
                    )}
                  </ul>
                </dd>
              </div>
            );
          })}
        </dl>
      )}
      {provenance?.truncated && <p className="text-xs text-ink-muted">{t("shell.artifacts.from.truncated")}</p>}
    </section>
  );
}
