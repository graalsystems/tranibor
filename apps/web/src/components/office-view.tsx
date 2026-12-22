// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { Empty } from "@/components/ui";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { WordDocument, WordParagraph, WordRun } from "@/lib/office/docx";
import { readOffice, type OfficeDocument } from "@/lib/office";
import { SlidePlayer } from "@/components/slide-player";
import { MAX_ROWS, type Workbook } from "@/lib/office/xlsx";

type State = { document: OfficeDocument } | { error: string | null } | null;

function wordStyle(run: WordRun): CSSProperties {
  return {
    fontWeight: run.bold ? 700 : undefined,
    fontStyle: run.italic ? "italic" : undefined,
    textDecoration: run.underline ? "underline" : undefined,
    color: run.color,
    fontSize: run.sizePt ? `${run.sizePt}pt` : undefined,
    whiteSpace: "pre-wrap",
  };
}

const HEADING_SIZE: Record<number, string> = {
  1: "text-2xl",
  2: "text-xl",
  3: "text-lg",
};

function WordLine({ paragraph }: { paragraph: WordParagraph }) {
  const content: ReactNode[] = paragraph.runs.map((run, index) =>
    run.image ? (
      // eslint-disable-next-line @next/next/no-img-element -- an object URL of raster bytes from the file
      <img
        key={index}
        src={run.image.url}
        alt=""
        width={run.image.width}
        height={run.image.height}
        className="inline-block max-w-full"
      />
    ) : (
      <span key={index} style={wordStyle(run)}>
        {run.text}
      </span>
    ),
  );
  const style: CSSProperties = {
    textAlign: paragraph.align,
    marginLeft: paragraph.marker
      ? `${(paragraph.level + 1) * 1.25}rem`
      : undefined,
  };
  if (paragraph.heading) {
    return (
      <p
        role="heading"
        aria-level={paragraph.heading}
        className={cn(
          "mt-3 font-semibold",
          HEADING_SIZE[paragraph.heading] ?? "text-base",
        )}
        style={style}
      >
        {content}
      </p>
    );
  }
  return (
    <p style={style} className="min-h-4">
      {paragraph.marker ? (
        <span className="mr-2 text-[#555]">{paragraph.marker}</span>
      ) : null}
      {content}
    </p>
  );
}

function Word({ document }: { document: WordDocument }) {
  const { t } = useMessages();
  return (
    <div
      className="max-h-[var(--viewer-height,42rem)] space-y-2 overflow-y-auto border border-line bg-white p-6 text-sm text-black"
      data-testid="office-docx"
      data-verbatim
    >
      {document.blocks.map((block, index) =>
        block.type === "paragraph" ? (
          <WordLine key={index} paragraph={block} />
        ) : (
          <table
            key={index}
            className="w-full border-collapse"
            aria-label={t("partsB.officeView.documentTable")}
          >
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, c) => (
                    <td
                      key={c}
                      className="border border-[#bbb] p-1 align-top"
                      style={{ backgroundColor: block.fills[r]?.[c] }}
                    >
                      {cell.map((paragraph, p) => (
                        <WordLine key={p} paragraph={paragraph} />
                      ))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ),
      )}
    </div>
  );
}

function Sheets({ workbook }: { workbook: Workbook }) {
  const { t } = useMessages();
  const [active, setActive] = useState(0);
  const sheet = workbook.sheets[active];
  return (
    <div className="space-y-2" data-testid="office-xlsx">
      {workbook.sheets.length > 1 && (
        <div
          role="tablist"
          aria-label={t("partsB.officeView.sheets")}
          className="flex flex-wrap gap-1"
        >
          {workbook.sheets.map((item, index) => (
            <button
              key={index}
              type="button"
              role="tab"
              aria-selected={index === active}
              onClick={() => setActive(index)}
              className={cn(
                "min-h-8 border border-line px-2 text-xs",
                index === active
                  ? "bg-primary-subtle text-primary-text"
                  : "text-ink-muted",
              )}
              data-verbatim
            >
              {item.name}
            </button>
          ))}
        </div>
      )}
      {sheet && sheet.rows.length > 0 ? (
        <div className="max-h-[var(--viewer-height,36rem)] overflow-auto">
          <table
            aria-label={t("partsB.officeView.sheet", { name: sheet.name })}
          >
            <tbody>
              {sheet.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, c) => (
                    <td
                      key={c}
                      className="whitespace-nowrap font-mono text-xs"
                      data-verbatim
                    >
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>{t("partsB.officeView.emptySheet")}</Empty>
      )}
      {sheet?.truncated && (
        <p
          className="text-xs text-ink-muted"
          data-testid="office-xlsx-truncated"
        >
          {t("partsB.officeView.truncated", { n: MAX_ROWS })}
        </p>
      )}
    </div>
  );
}

/**
 * A docx, pptx or xlsx drawn in the page (ADR 0129). The file is read in the browser into plain data, and
 * every element here is built from it: no markup, script, macro or external link of the file is used.
 */
export default function OfficeView({
  type,
  blob,
  fallback,
}: {
  type: string;
  blob: Blob;
  fallback: ReactNode;
}) {
  const { t } = useMessages();
  const [state, setState] = useState<State>(null);
  useEffect(() => {
    let alive = true;
    let urls: string[] = [];
    void (async () => {
      const document = await readOffice(type, await blob.arrayBuffer());
      urls = document.urls;
      if (alive) setState({ document });
      else urls.forEach((url) => URL.revokeObjectURL(url));
    })().catch((cause: unknown) => {
      if (alive)
        setState({ error: cause instanceof Error ? cause.message : null });
    });
    return () => {
      alive = false;
      urls.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [type, blob]);

  if (state === null) return <Empty>{t("partsB.officeView.reading")}</Empty>;
  if ("error" in state) {
    return (
      <div className="space-y-2">
        <p className="text-xs text-ink-muted" data-testid="office-refused">
          {t("partsB.officeView.refused", {
            reason: state.error ?? t("partsB.officeView.unreadable"),
          })}
        </p>
        {fallback}
      </div>
    );
  }
  const { document } = state;
  return (
    <div className="space-y-2" data-testid="office-view">
      <p className="text-xs text-ink-muted" data-testid="office-note">
        {t("partsB.officeView.note")}
      </p>
      {document.kind === "pptx" && <SlidePlayer deck={document} />}
      {document.kind === "docx" && <Word document={document} />}
      {document.kind === "xlsx" && <Sheets workbook={document} />}
    </div>
  );
}
