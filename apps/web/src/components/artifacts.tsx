// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState } from "react";
import { courte } from "@/components/passages";
import { ArtifactValue } from "@/components/artifact-value";
import { ExportLinks } from "@/components/export-links";
import { FileViewer, iconOf, useObjectUrl } from "@/components/file-viewer";
import { isSharedOutput, ShareOutput } from "@/components/person-artifacts/share-output";
import { TicketPage } from "@/components/ticket-page";
import { Badge, Empty, ErrorNote, Select } from "@/components/ui";
import { api, artifactExportUrl } from "@/lib/api";
import {
  type ArtifactGroup,
  exportable,
  exportNameOf,
  filenameOf,
  firstToOpen,
  groupArtifacts,
  humanSize,
  OFFICE_FORMATS,
  readersOf,
  shelve,
  titleOf,
} from "@/lib/artifacts";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { isPage } from "@/lib/pages";
import type { Artifact, HandOff } from "@/lib/types";

/**
 * The work item's artifacts (S31-04, ADR 0049): one tab per named output, its revisions, who
 * produced each one and who read it (the hand-off receipts, S25-04), a viewer for what the console
 * can show safely, and a download for everything. The bytes come from the API, which checked their
 * digest before serving them; a refused read says so instead of showing anything. A Markdown output
 * is also exported to Word, PowerPoint and Excel (S95-13): the links the preview of an artifact Ask
 * wrote offers, served by the work item's own route.
 */
export function Artifacts({
  itemId,
  slug,
  artifacts,
  handOffs,
  opened = null,
}: {
  itemId: string;
  slug: string;
  artifacts: Artifact[];
  handOffs: HandOff[];
  /** The tab to open first, when a fact of the ticket asked for it. */
  opened?: string | null;
}) {
  const { t } = useMessages();
  const groups = useMemo(() => groupArtifacts(artifacts), [artifacts]);
  const { values, tabs } = useMemo(() => shelve(groups), [groups]);
  const [selected, setSelected] = useState<string | null>(opened);
  const current = tabs.find((g) => g.name === selected) ?? firstToOpen(tabs);
  if (groups.length === 0) return <Empty>{t("partsA.artifacts.none")}</Empty>;
  return (
    <div className="space-y-3" data-testid="artifacts">
      {values.length > 0 && (
        <dl
          className="flex flex-wrap gap-x-6 gap-y-2 text-sm"
          data-testid="artifact-values"
        >
          {values.map((group) => (
            <div
              key={group.name}
              className="flex items-center gap-2"
              data-testid={`artifact-value-row-${group.name}`}
            >
              <dt className="text-xs text-ink-muted" data-verbatim>
                {titleOf(group)}
              </dt>
              <dd>
                <ArtifactValue artifact={group.latest} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {current && (
        <>
          <div
            role="tablist"
            aria-label={t("partsA.artifacts.tabs")}
            className="flex flex-wrap gap-1 border-b border-line"
          >
            {tabs.map((group) => {
              const Icon = iconOf(group.latest);
              return (
                <button
                  key={group.name}
                  type="button"
                  role="tab"
                  id={`artifact-tab-${group.name}`}
                  aria-selected={group.name === current.name}
                  aria-controls={`artifact-panel-${group.name}`}
                  data-artifact={group.name}
                  data-verbatim
                  onClick={() => setSelected(group.name)}
                  className={
                    "inline-flex min-h-11 items-center gap-1.5 px-3 font-mono text-xs " +
                    (group.name === current.name
                      ? "border-b-2 border-primary text-ink"
                      : "text-ink-muted hover:text-ink")
                  }
                >
                  <Icon
                    aria-hidden
                    className="size-3.5 shrink-0"
                    strokeWidth={1.75}
                  />
                  {group.name}
                </button>
              );
            })}
          </div>
          <ArtifactPanel
            key={current.name}
            group={current}
            itemId={itemId}
            slug={slug}
            handOffs={handOffs}
          />
        </>
      )}
    </div>
  );
}

function ArtifactPanel({
  group,
  itemId,
  slug,
  handOffs,
}: {
  group: ArtifactGroup;
  itemId: string;
  slug: string;
  handOffs: HandOff[];
}) {
  const { t } = useMessages();
  const [version, setVersion] = useState(group.latest.version);
  const artifact =
    group.revisions.find((r) => r.version === version) ?? group.latest;
  const ref = `${artifact.name}@${artifact.version}`;
  const content = useQuery({
    queryKey: ["artifact-content", itemId, ref],
    queryFn: () => api.artifactContent(itemId, ref),
    retry: false,
  });
  const url = useObjectUrl(content.data);
  const readers = readersOf(artifact, handOffs);
  return (
    <section
      role="tabpanel"
      id={`artifact-panel-${group.name}`}
      aria-labelledby={`artifact-tab-${group.name}`}
      className="space-y-3"
      data-version={artifact.version}
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-muted">
        <Badge tone="neutral">{artifact.type}</Badge>
        <span>{artifact.media_type}</span>
        <span>{humanSize(artifact.size)}</span>
        <code
          className="font-mono"
          title={artifact.digest}
          data-testid="artifact-digest"
        >
          {courte(artifact.digest)}
        </code>
        {group.revisions.length > 1 ? (
          <label className="flex items-center gap-1">
            {t("partsA.artifacts.revision")}
            <Select
              aria-label={t("partsA.artifacts.revision")}
              value={artifact.version}
              onChange={(event) => setVersion(Number(event.target.value))}
              className="w-20"
            >
              {group.revisions.map((r) => (
                <option key={r.version} value={r.version}>
                  v{r.version}
                </option>
              ))}
            </Select>
          </label>
        ) : (
          <span>v{artifact.version}</span>
        )}
        {url && (
          <a
            href={url}
            download={filenameOf(artifact)}
            className="text-primary-text"
            data-testid="artifact-download"
          >
            {t("partsA.artifacts.download", { filename: filenameOf(artifact) })}
          </a>
        )}
        {/* A Markdown output is a source: the API lays it out as an Office file when one is asked for (S95-13). */}
        {url && exportable(artifact) && (
          <ExportLinks
            name={exportNameOf(artifact)}
            formats={OFFICE_FORMATS}
            href={(format) => artifactExportUrl(itemId, ref, format)}
            label={(format) =>
              t("partsA.artifacts.export", {
                name: artifact.name,
                format: t(`partsA.artifacts.exportFormat.${format}`),
              })
            }
            text={(format) => t(`partsA.artifacts.exportFormat.${format}`)}
          />
        )}
      </div>
      <p className="text-xs text-ink-muted" data-testid="artifact-producer">
        {t("partsA.artifacts.producedBy")}{" "}
        <Link href={`/p/${slug}/runs/${artifact.produced_by.run_id}`}>
          {artifact.produced_by.stage ?? t("partsA.artifacts.aStep")}
          {artifact.produced_by.attempt
            ? ` · ${t("partsA.common.attempt", { attempt: artifact.produced_by.attempt })}`
            : ""}
        </Link>
        {artifact.produced_by.agent
          ? ` · ${t("partsA.common.agent", { agent: `${artifact.produced_by.agent}@${artifact.produced_by.agent_version}` })}`
          : ""}
        {artifact.created_at ? ` · ${shortDate(artifact.created_at)}` : ""}
        {readers.length > 0 && (
          <>
            {" "}
            · {t("partsA.artifacts.readBy")}{" "}
            {readers.map((reader, index) => (
              <span key={reader.run_id}>
                {index > 0 ? ", " : ""}
                <Link
                  href={`/p/${slug}/runs/${reader.run_id}`}
                  data-testid="artifact-reader"
                >
                  {reader.stage ?? reader.run_id}
                </Link>
              </span>
            ))}
          </>
        )}
      </p>
      {isSharedOutput(artifact) && (
        <ShareOutput
          itemId={itemId}
          artifact={artifact}
          latest={group.latest.version}
        />
      )}
      {content.error ? (
        <ErrorNote>
          <span data-testid="artifact-refused">
            {t("partsA.artifacts.refused", {
              reason: (content.error as Error).message,
            })}
          </span>
        </ErrorNote>
      ) : !content.data ? (
        <Empty>{t("partsA.artifacts.loading")}</Empty>
      ) : isPage(artifact.type) ? (
        <TicketPage key={ref} itemId={itemId} artifact={artifact} blob={content.data} />
      ) : (
        <FileViewer file={artifact} blob={content.data} url={url} />
      )}
    </section>
  );
}
