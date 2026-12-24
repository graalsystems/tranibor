import { describe, expect, it } from "vitest";
import {
  comparedPaths,
  fileChanges,
  splitRows,
  type SplitRow,
} from "@/lib/agent-compare";
import type { AgentFile } from "@/lib/agent-files";

/** Two versions of an agent compared file by file (S90-25). */

const text = (path: string, body: string): AgentFile => ({
  path,
  kind: "text",
  text: body,
});
const source = (path: string): AgentFile => ({
  path: `source/${path}`,
  kind: "source",
  sourcePath: path,
});

describe("fileChanges", () => {
  const before = [
    text("agent.yaml", "a: 1\n"),
    text("instructions.md", "Hello"),
    source("main.py"),
    source("old.py"),
  ];
  const after = [
    text("agent.yaml", "a: 2\n"),
    text("instructions.md", "Hello"),
    source("main.py"),
    source("new.py"),
  ];

  it("marks a modified, an added and a deleted file, and leaves an unchanged one unmarked", () => {
    const changes = fileChanges(before, after, {
      before: { "main.py": "1".repeat(64), "old.py": "2".repeat(64) },
      after: { "main.py": "1".repeat(64), "new.py": "3".repeat(64) },
    });
    expect(Object.fromEntries(changes)).toEqual({
      "agent.yaml": "M",
      "source/new.py": "A",
      "source/old.py": "D",
    });
  });

  it("compares a zip's files by their digests, never by their path alone", () => {
    const changes = fileChanges([source("main.py")], [source("main.py")], {
      before: { "main.py": "1".repeat(64) },
      after: { "main.py": "9".repeat(64) },
    });
    expect(changes.get("source/main.py")).toBe("M");
  });

  it("tells two binary files of the same size apart by their content", () => {
    const logo = (content: string): AgentFile => ({
      path: "skills/brand/logo.png",
      kind: "binary",
      label: "binary, 5 bytes",
      content,
    });
    expect(
      fileChanges([logo("AAAA")], [logo("BBBB")], {
        before: undefined,
        after: undefined,
      }).get("skills/brand/logo.png"),
    ).toBe("M");
    expect(
      fileChanges([logo("AAAA")], [logo("AAAA")], {
        before: undefined,
        after: undefined,
      }).size,
    ).toBe(0);
  });

  it("lists every path of either side once", () => {
    expect(comparedPaths(before, after).sort()).toEqual([
      "agent.yaml",
      "instructions.md",
      "source/main.py",
      "source/new.py",
      "source/old.py",
    ]);
  });
});

const changed = (rows: SplitRow[]) =>
  rows.filter(
    (r) =>
      !("fold" in r) && (r.left?.kind !== "same" || r.right?.kind !== "same"),
  );

describe("splitRows", () => {
  it("puts the older text on the left and faces a replaced line with its replacement", () => {
    const rows = splitRows("a\nb\nc\n", "a\nB\nc\n")!;
    expect(rows).toEqual([
      {
        left: { n: 1, text: "a", kind: "same" },
        right: { n: 1, text: "a", kind: "same" },
      },
      {
        left: { n: 2, text: "b", kind: "del" },
        right: { n: 2, text: "B", kind: "add" },
      },
      {
        left: { n: 3, text: "c", kind: "same" },
        right: { n: 3, text: "c", kind: "same" },
      },
    ]);
  });

  it("opens an added file on its right side only, a deleted one on its left only", () => {
    const added = splitRows(null, "x\ny\n")!;
    expect(
      added.every(
        (r) =>
          !("fold" in r) && r.left === undefined && r.right?.kind === "add",
      ),
    ).toBe(true);
    expect(added).toHaveLength(2);
    const deleted = splitRows("x\n", null)!;
    expect(deleted).toEqual([
      { left: { n: 1, text: "x", kind: "del" }, right: undefined },
    ]);
  });

  it("folds the unchanged lines more than three lines away from a change, and numbers each side", () => {
    const lines = Array.from({ length: 40 }, (_, i) => `line ${i + 1}`);
    const after = [...lines.slice(0, 20), "inserted", ...lines.slice(20)];
    const rows = splitRows(lines.join("\n"), after.join("\n"))!;
    expect(rows[0]).toEqual({ fold: 17 });
    expect(changed(rows)).toEqual([
      { left: undefined, right: { n: 21, text: "inserted", kind: "add" } },
    ]);
    expect(rows[rows.length - 1]).toEqual({ fold: 17 });
    const last = rows[rows.length - 2] as {
      left: { n: number };
      right: { n: number };
    };
    expect([last.left.n, last.right.n]).toEqual([23, 24]);
  });

  it("compares a large file whose changes are few, and refuses one where too much differs", () => {
    const big = Array.from({ length: 20_000 }, (_, i) => `row ${i}`);
    const edited = [...big];
    edited[10_000] = "changed";
    const rows = splitRows(big.join("\n"), edited.join("\n"))!;
    expect(changed(rows)).toHaveLength(1);
    const other = Array.from({ length: 5_000 }, (_, i) => `other ${i}`);
    expect(splitRows(big.join("\n"), other.join("\n"))).toBeNull();
  });
});
