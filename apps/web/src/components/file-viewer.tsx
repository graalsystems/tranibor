// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * One file shown in the page (S31-04, ADR 0049), whoever holds it: a ticket's artifact (`artifacts.tsx`) or a
 * person's artifact exported for the Ask panel (ADR 0295 §4, `ask/artifact-panel.tsx`). The caller fetched the
 * bytes; nothing here runs them.
 */
import {
  AppWindow,
  Braces,
  File,
  FileText,
  GitCompare,
  Image as ImageIcon,
  type LucideIcon,
  Presentation,
  ShieldAlert,
  Table2,
  Workflow,
} from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import { DiffView } from "@/components/diff-view";
import { MarkdownView } from "@/components/markdown-view";
import {
  CsvTable,
  JsonTree,
  KeyValueViewer,
  ValueViewer,
} from "@/components/typed-viewers";
import { Empty, ErrorNote } from "@/components/ui";
import { filenameOf, viewerOf } from "@/lib/artifacts";
import { useMessages } from "@/lib/i18n";
import { sarifRows } from "@/lib/sarif";
import type { Artifact } from "@/lib/types";

/** What the viewer needs to know of a file. */
export type Shown = Pick<
  Artifact,
  "name" | "type" | "kind" | "media_type" | "display" | "value"
>;

/** What a file holds, at a glance. */
export function iconOf(file: Shown): LucideIcon {
  if (file.type === "html") return AppWindow;
  if (file.type === "mermaid") return Workflow;
  switch (viewerOf(file)) {
    case "diff":
      return GitCompare;
    case "csv":
      return Table2;
    case "office":
      return file.type === "pptx" ? Presentation : file.type === "xlsx" ? Table2 : FileText;
    case "json":
    case "keyvalue":
      return Braces;
    case "sarif":
      return ShieldAlert;
    case "image":
    case "video":
      return ImageIcon;
    case "markdown":
    case "text":
      return FileText;
    default:
      return File;
  }
}

/** An object URL for a blob, revoked when the blob changes or the panel goes. */
export function useObjectUrl(blob: Blob | undefined): string | null {
  const url = useMemo(() => (blob ? URL.createObjectURL(blob) : null), [blob]);
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  return url;
}

function useText(blob: Blob): string | null {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    void blob.text().then((value) => alive && setText(value));
    return () => {
      alive = false;
    };
  }, [blob]);
  return text;
}

/** What the office viewer shows while its code loads. */
function ReadingFile() {
  const { t } = useMessages();
  return <Empty>{t("partsA.artifacts.readingFile")}</Empty>;
}

/** Read only when one is opened: the console does not carry it on every page. */
const OfficeView = dynamic(() => import("@/components/office-view"), {
  ssr: false,
  loading: () => <ReadingFile />,
});

export function FileViewer({
  file,
  blob,
  url,
}: {
  file: Shown;
  blob: Blob;
  url: string | null;
}) {
  const { t } = useMessages();
  const kind = viewerOf(file);
  if (kind === "image") {
    return url ? (
      // eslint-disable-next-line @next/next/no-img-element -- an object URL, not an optimisable asset
      <img
        src={url}
        alt={file.name}
        className="max-h-[32rem] max-w-full border border-line"
        data-testid="artifact-image"
      />
    ) : null;
  }
  if (kind === "pdf") {
    // The browser's own PDF viewer, on bytes typed `application/pdf`: never rendered as a page.
    return url ? (
      <iframe
        src={url}
        title={`${file.name} (PDF)`}
        className="h-[36rem] w-full border border-line"
        data-testid="artifact-pdf"
      />
    ) : null;
  }
  if (kind === "video") {
    return url ? (
      <video
        controls
        preload="metadata"
        className="max-h-[32rem] max-w-full border border-line"
        data-testid="artifact-video"
      >
        <source src={url} type={file.media_type} />
        <track kind="captions" />
        {t("partsA.artifacts.cannotPlay", { mediaType: file.media_type })}
      </video>
    ) : null;
  }
  const downloadOnly = (
    <Empty title={filenameOf(file)}>
      <span data-testid="artifact-download-only">
        {t("partsA.artifacts.downloadOnly")}
      </span>
    </Empty>
  );
  if (kind === "download") return downloadOnly;
  if (kind === "office")
    return (
      <OfficeView type={file.type} blob={blob} fallback={downloadOnly} />
    );
  if (kind === "diff") return <Diff file={file} blob={blob} />;
  if (kind === "value") return <ValueViewer artifact={file} />;
  return <TextViewer kind={kind} blob={blob} />;
}

function Diff({ file, blob }: { file: Shown; blob: Blob }) {
  const text = useText(blob);
  const { t } = useMessages();
  if (text === null) return <Empty>{t("partsA.artifacts.reading")}</Empty>;
  return <DiffView text={text} stat={file.display?.diff} />;
}

function TextViewer({
  kind,
  blob,
}: {
  kind: "markdown" | "sarif" | "json" | "text" | "csv" | "keyvalue";
  blob: Blob;
}) {
  const text = useText(blob);
  const { t } = useMessages();
  if (text === null) return <Empty>{t("partsA.artifacts.reading")}</Empty>;
  if (kind === "markdown") return <MarkdownView text={text} />;
  if (kind === "sarif") return <SarifTable text={text} />;
  if (kind === "csv") return <CsvTable text={text} />;
  if (kind === "keyvalue") return <KeyValueViewer text={text} />;
  if (kind === "json") return <JsonTree text={text} />;
  return (
    <pre
      className="max-h-[32rem] overflow-auto border border-line p-2 font-mono text-xs"
      data-testid="artifact-text"
    >
      {text}
    </pre>
  );
}

function SarifTable({ text }: { text: string }) {
  const { t } = useMessages();
  let rows;
  try {
    rows = sarifRows(text);
  } catch {
    return <ErrorNote>{t("partsA.artifacts.sarifInvalid")}</ErrorNote>;
  }
  if (rows.length === 0)
    return <Empty>{t("partsA.artifacts.sarifEmpty")}</Empty>;
  return (
    <div className="overflow-x-auto">
      <table aria-label={t("partsA.artifacts.sarifResults")}>
        <thead>
          <tr>
            <th>{t("partsA.artifacts.sarif.level")}</th>
            <th>{t("partsA.artifacts.sarif.rule")}</th>
            <th>{t("partsA.artifacts.sarif.message")}</th>
            <th>{t("partsA.artifacts.sarif.location")}</th>
            <th>{t("partsA.artifacts.sarif.tool")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} data-level={row.level}>
              <td>{row.level}</td>
              <td className="font-mono text-xs">{row.rule}</td>
              <td className="text-sm">{row.message}</td>
              <td className="font-mono text-xs">{row.location}</td>
              <td className="text-xs text-ink-muted">{row.tool}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
