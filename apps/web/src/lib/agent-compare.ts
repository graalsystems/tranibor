// SPDX-License-Identifier: Apache-2.0
import type { AgentFile } from "@/lib/agent-files";
import { diffLines, type DiffLine } from "@/lib/diff";

/**
 * Two versions of an agent compared file by file (S90-25), the model behind the Contents tab's comparison: which
 * files a newer version modified (M), added (A) or deleted (D), and a modified file's lines side by side. A zip's
 * files are compared by the digests its listing carries, never by reading them; every other file by its content.
 */

export type FileChange = "M" | "A" | "D";

/** A zip's files' digests on one side, by their path in the zip (the listing's `digests`). */
export type SourceDigests = Readonly<Record<string, string>> | undefined;

/** What stands for a file's content on one side: equal fingerprints are the same file. */
function fingerprint(file: AgentFile, digests: SourceDigests): string {
  switch (file.kind) {
    case "text":
      return `text:${file.text}`;
    case "source":
      return `source:${digests?.[file.sourcePath] ?? file.sourcePath}`;
    case "binary":
      return `binary:${file.content}`;
    case "note":
      return `note:${JSON.stringify(file.note)}`;
  }
}

/** Every path of either side with its change; a path the two sides hold alike is left out. */
export function fileChanges(
  before: readonly AgentFile[],
  after: readonly AgentFile[],
  digests: { before: SourceDigests; after: SourceDigests },
): Map<string, FileChange> {
  const older = new Map(before.map((f) => [f.path, f]));
  const newer = new Map(after.map((f) => [f.path, f]));
  const out = new Map<string, FileChange>();
  for (const [path, file] of newer) {
    const was = older.get(path);
    if (!was) out.set(path, "A");
    else if (
      fingerprint(was, digests.before) !== fingerprint(file, digests.after)
    )
      out.set(path, "M");
  }
  for (const path of older.keys()) if (!newer.has(path)) out.set(path, "D");
  return out;
}

/** The union of both sides' paths, as the comparison's tree lists them. */
export function comparedPaths(
  before: readonly AgentFile[],
  after: readonly AgentFile[],
): string[] {
  return [
    ...new Set([...after.map((f) => f.path), ...before.map((f) => f.path)]),
  ];
}

export type SideLine = { n: number; text: string; kind: DiffLine["kind"] };
/** One row of the side-by-side view: a line on either side, or a run of unchanged lines folded away. */
export type SplitRow = { left?: SideLine; right?: SideLine } | { fold: number };

/** Lines either side of a change that stay shown; the rest of an unchanged run is folded. */
const CONTEXT = 3;
/**
 * The longest-common-subsequence table the diff fills is `lines × lines` integers: past this many cells (16 MB)
 * the comparison is refused, never left to freeze the tab. The common start and end are trimmed first.
 */
const MAX_CELLS = 4_000_000;

function linesOf(text: string | null): string[] {
  if (text === null || text === "") return [];
  return (text.endsWith("\n") ? text.slice(0, -1) : text).split("\n");
}

/** A diff line by line, with the start and the end the two texts share kept out of the table. */
function trimmedDiff(a: string[], b: string[]): DiffLine[] | null {
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start])
    start += 1;
  let end = 0;
  while (
    end < a.length - start &&
    end < b.length - start &&
    a[a.length - 1 - end] === b[b.length - 1 - end]
  )
    end += 1;
  const midA = a.slice(start, a.length - end);
  const midB = b.slice(start, b.length - end);
  if ((midA.length + 1) * (midB.length + 1) > MAX_CELLS) return null;
  const same = (i: number, j: number): DiffLine => ({
    kind: "same",
    text: a[i] ?? "",
    before: i + 1,
    after: j + 1,
  });
  const middle =
    midA.length === 0
      ? midB.map((text, j): DiffLine => ({
          kind: "add",
          text,
          after: start + j + 1,
        }))
      : midB.length === 0
        ? midA.map((text, i): DiffLine => ({
            kind: "del",
            text,
            before: start + i + 1,
          }))
        : diffLines(midA.join("\n"), midB.join("\n")).map((line) => ({
            ...line,
            before: line.before === undefined ? undefined : line.before + start,
            after: line.after === undefined ? undefined : line.after + start,
          }));
  return [
    ...Array.from({ length: start }, (_, i) => same(i, i)),
    ...middle,
    ...Array.from({ length: end }, (_, k) =>
      same(a.length - end + k, b.length - end + k),
    ),
  ];
}

/**
 * Two texts side by side, the older on the left: unchanged lines face each other, a run of deleted lines faces
 * the run of added lines that replaced it, and unchanged runs further than three lines from a change are folded.
 * A side that does not exist is `null` (an added or a deleted file). `null` when the two are too large to compare.
 */
export function splitRows(
  before: string | null,
  after: string | null,
): SplitRow[] | null {
  const lines = trimmedDiff(linesOf(before), linesOf(after));
  if (lines === null) return null;
  const rows: { left?: SideLine; right?: SideLine }[] = [];
  let dels: SideLine[] = [];
  let adds: SideLine[] = [];
  const flush = () => {
    for (let k = 0; k < Math.max(dels.length, adds.length); k += 1)
      rows.push({ left: dels[k], right: adds[k] });
    dels = [];
    adds = [];
  };
  for (const line of lines) {
    if (line.kind === "del")
      dels.push({ n: line.before ?? 0, text: line.text, kind: "del" });
    else if (line.kind === "add")
      adds.push({ n: line.after ?? 0, text: line.text, kind: "add" });
    else {
      flush();
      rows.push({
        left: { n: line.before ?? 0, text: line.text, kind: "same" },
        right: { n: line.after ?? 0, text: line.text, kind: "same" },
      });
    }
  }
  flush();
  const changed = rows.map(
    (row) => row.left?.kind !== "same" || row.right?.kind !== "same",
  );
  const near = rows.map((_, i) =>
    changed.slice(Math.max(0, i - CONTEXT), i + CONTEXT + 1).some(Boolean),
  );
  const out: SplitRow[] = [];
  let folded = 0;
  rows.forEach((row, i) => {
    if (near[i]) {
      if (folded) out.push({ fold: folded });
      folded = 0;
      out.push(row);
    } else folded += 1;
  });
  if (folded) out.push({ fold: folded });
  return out;
}
