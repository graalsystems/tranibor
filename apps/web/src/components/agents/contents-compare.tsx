// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import {
  comparedPaths,
  fileChanges,
  splitRows,
  type FileChange,
  type SideLine,
  type SplitRow,
} from "@/lib/agent-compare";
import { defaultFile, type AgentFile } from "@/lib/agent-files";
import { api } from "@/lib/api";
import { humanSize } from "@/lib/artifacts";
import { useMessages } from "@/lib/i18n";
import type { AgentSpec } from "@/lib/types";
import { AgentFileTree } from "./agent-file-tree";
import {
  noteText,
  reasonOf,
  sourceKey,
  useVersionFiles,
} from "./contents-data";

/**
 * Two versions of an agent compared file by file (S90-25, layout D of the mock-ups reviewed on 2026-12-22): the
 * tree of both versions' files, each changed file marked M, A or D; the file opened side by side, the older
 * version on the left, its changed lines marked by colour and by sign. Both versions are in the address
 * (`&version=N&against=M`). A file one side cannot read is said so, never compared.
 */

export type ComparedVersion = {
  version: number;
  spec: AgentSpec;
  remote: boolean;
};

function Note({ children, testId }: { children: string; testId: string }) {
  return (
    <p className="p-4 text-sm text-ink-muted" data-testid={testId}>
      {children}
    </p>
  );
}

type Side = { text: string | null; unreadable?: string; pending: boolean };

/** One side's text: held already, read from the zip, or the reason it cannot be compared. */
function useSide(
  org: string,
  slug: string,
  version: number,
  file: AgentFile | undefined,
): Side {
  const { t } = useMessages();
  const sourcePath = file?.kind === "source" ? file.sourcePath : null;
  const read = useQuery({
    queryKey: sourceKey(org, slug, version, sourcePath ?? ""),
    queryFn: () => api.agentSourceFile(org, slug, version, sourcePath ?? ""),
    enabled: sourcePath !== null,
    retry: false,
    staleTime: Infinity,
  });
  if (!file) return { text: null, pending: false };
  switch (file.kind) {
    case "text":
      return { text: file.text, pending: false };
    case "binary":
      return {
        text: null,
        pending: false,
        unreadable: t("agents.contents.binary", { size: file.label }),
      };
    case "note":
      return { text: null, pending: false, unreadable: noteText(file.note, t) };
    case "source":
      if (read.error)
        return {
          text: null,
          pending: false,
          unreadable: t("agents.contents.fileUnreadable", {
            reason: reasonOf(read.error),
          }),
        };
      if (!read.data) return { text: null, pending: true };
      if (read.data.unreadable === "too_large")
        return {
          text: null,
          pending: false,
          unreadable: t("agents.contents.tooLarge", {
            size: humanSize(read.data.size_bytes),
          }),
        };
      if (read.data.unreadable === "binary" || read.data.text == null)
        return {
          text: null,
          pending: false,
          unreadable: t("agents.contents.binary", {
            size: humanSize(read.data.size_bytes),
          }),
        };
      return { text: read.data.text, pending: false };
  }
}

const TONE: Record<SideLine["kind"], string> = {
  same: "",
  del: "bg-failed-soft",
  add: "bg-succeeded-soft",
};
const SIGN: Record<SideLine["kind"], string> = {
  same: " ",
  del: "−",
  add: "+",
};

function Cells({ line }: { line: SideLine | undefined }) {
  const { t } = useMessages();
  if (!line)
    return (
      <>
        <td className="border-r border-line bg-surface-muted" />
        <td className="border-r border-line bg-surface-muted" />
      </>
    );
  return (
    <>
      <td
        className={`w-10 select-none px-1 text-right align-top text-ink-muted ${TONE[line.kind]}`}
      >
        {line.n}
      </td>
      <td
        className={`whitespace-pre-wrap break-all border-r border-line pr-2 align-top ${TONE[line.kind]}`}
      >
        {line.kind !== "same" && (
          <span className="sr-only">
            {t(
              line.kind === "del"
                ? "agents.contents.compare.removed"
                : "agents.contents.compare.added",
            )}{" "}
          </span>
        )}
        <span aria-hidden className="select-none text-ink-muted">
          {SIGN[line.kind]}{" "}
        </span>
        {line.text}
      </td>
    </>
  );
}

function Split({
  path,
  older,
  newer,
  rows,
  hasLeft,
  hasRight,
}: {
  path: string;
  older: number;
  newer: number;
  rows: SplitRow[];
  hasLeft: boolean;
  hasRight: boolean;
}) {
  const { t } = useMessages();
  const head = (version: number, present: boolean) =>
    present ? `v${version}` : t("agents.contents.compare.absent", { version });
  return (
    <div
      className="h-full overflow-auto font-mono text-xs"
      data-testid="compare-split"
    >
      <table className="w-full table-fixed border-collapse">
        <caption className="sr-only">
          {t("agents.contents.compare.caption", { path, older, newer })}
        </caption>
        <colgroup>
          <col className="w-10" />
          <col />
          <col className="w-10" />
          <col />
        </colgroup>
        <thead className="sticky top-0 bg-surface-muted text-ink-muted">
          <tr>
            <th
              scope="col"
              colSpan={2}
              className="border-b border-r border-line px-2 py-1 text-left font-semibold"
            >
              {head(older, hasLeft)}
            </th>
            <th
              scope="col"
              colSpan={2}
              className="border-b border-line px-2 py-1 text-left font-semibold"
            >
              {head(newer, hasRight)}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) =>
            "fold" in row ? (
              <tr key={i} data-testid="compare-fold">
                <td
                  colSpan={4}
                  className="bg-surface-muted px-2 py-0.5 text-center text-ink-muted"
                >
                  {t("agents.contents.compare.folded", { count: row.fold })}
                </td>
              </tr>
            ) : (
              <tr key={i} data-testid="compare-row">
                <Cells line={row.left} />
                <Cells line={row.right} />
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}

function ComparePane({
  org,
  slug,
  older,
  newer,
  path,
  left,
  right,
  change,
}: {
  org: string;
  slug: string;
  older: number;
  newer: number;
  path: string;
  left: AgentFile | undefined;
  right: AgentFile | undefined;
  change: FileChange | undefined;
}) {
  const { t } = useMessages();
  const a = useSide(org, slug, older, left);
  const b = useSide(org, slug, newer, right);
  const rows = useMemo(
    () =>
      a.pending || b.pending || a.unreadable || b.unreadable
        ? null
        : splitRows(a.text, b.text),
    [a.pending, b.pending, a.unreadable, b.unreadable, a.text, b.text],
  );
  let body;
  if (!left && !right)
    body = <Note testId="contents-reading">{t("agents.contents.noFile")}</Note>;
  else if (a.pending || b.pending)
    body = (
      <Note testId="contents-reading">{t("agents.contents.reading")}</Note>
    );
  else if (a.unreadable || b.unreadable)
    body = (
      <Note testId="compare-unreadable">
        {t("agents.contents.compare.unreadable", {
          version: a.unreadable ? older : newer,
          reason: (a.unreadable ?? b.unreadable)!,
        })}
      </Note>
    );
  else if (!change)
    body = (
      <Note testId="compare-same">
        {t("agents.contents.compare.same", { older, newer })}
      </Note>
    );
  else if (rows === null)
    body = (
      <Note testId="compare-too-large">
        {t("agents.contents.compare.tooLarge")}
      </Note>
    );
  else
    body = (
      <Split
        path={path}
        older={older}
        newer={newer}
        rows={rows}
        hasLeft={!!left}
        hasRight={!!right}
      />
    );
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-1.5">
        <span
          className="break-all font-mono text-xs text-ink"
          data-testid="contents-path"
        >
          {path}
        </span>
        {change && (
          <span
            className="shrink-0 text-xs text-ink-muted"
            data-testid="compare-change"
          >
            {t(`agents.contents.compare.mark.${change}`)}
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1">{body}</div>
    </div>
  );
}

export function AgentCompare({
  org,
  slug,
  older,
  newer,
  file,
  onSelect,
}: {
  org: string;
  slug: string;
  older: ComparedVersion;
  newer: ComparedVersion;
  file: string | null;
  onSelect: (path: string) => void;
}) {
  const { t } = useMessages();
  const before = useVersionFiles(org, older.spec, older.remote);
  const after = useVersionFiles(org, newer.spec, newer.remote);
  const loading = before.loading || after.loading;
  const changes = fileChanges(before.files, after.files, {
    before: before.source?.digests,
    after: after.source?.digests,
  });
  const paths = comparedPaths(before.files, after.files);
  const firstChanged = paths.find((p) => changes.has(p));
  const selected =
    file !== null && (paths.includes(file) || loading)
      ? file
      : (firstChanged ?? defaultFile(newer.spec, after.files));
  const count = (c: FileChange) =>
    [...changes.values()].filter((v) => v === c).length;
  const markLabels: Record<FileChange, string> = {
    M: t("agents.contents.compare.mark.M"),
    A: t("agents.contents.compare.mark.A"),
    D: t("agents.contents.compare.mark.D"),
  };
  const label = t("agents.contents.compare.files", {
    older: older.version,
    newer: newer.version,
  });
  return (
    <div className="space-y-2" data-testid="contents-compare">
      <p
        className="text-sm text-ink-muted"
        data-testid="compare-summary"
        aria-live="polite"
      >
        {loading
          ? t("agents.contents.readingTree")
          : changes.size === 0
            ? t("agents.contents.compare.noChange", {
                older: older.version,
                newer: newer.version,
              })
            : t("agents.contents.compare.summary", {
                older: older.version,
                newer: newer.version,
                modified: count("M"),
                added: count("A"),
                deleted: count("D"),
              })}
      </p>
      <div className="flex min-h-[32rem] flex-col overflow-hidden rounded border border-line bg-surface md:flex-row">
        <nav
          aria-label={label}
          className="max-h-[70vh] shrink-0 overflow-auto border-b border-line bg-surface-muted md:w-64 md:border-b-0 md:border-r"
        >
          <AgentFileTree
            paths={paths}
            notes={
              new Set(
                [...before.files, ...after.files]
                  .filter((f) => f.kind === "note")
                  .map((f) => f.path),
              )
            }
            selected={selected}
            onSelect={onSelect}
            label={label}
            marks={changes}
            markLabels={markLabels}
          />
        </nav>
        <section
          className="flex h-[70vh] min-w-0 flex-1 flex-col"
          aria-label={selected}
        >
          <ComparePane
            key={selected}
            org={org}
            slug={slug}
            older={older.version}
            newer={newer.version}
            path={selected}
            left={before.files.find((f) => f.path === selected)}
            right={after.files.find((f) => f.path === selected)}
            change={changes.get(selected)}
          />
        </section>
      </div>
    </div>
  );
}
