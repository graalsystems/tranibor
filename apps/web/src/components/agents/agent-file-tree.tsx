// SPDX-License-Identifier: Apache-2.0
"use client";

import { ChevronDown, ChevronRight, FileText, Folder, Info } from "lucide-react";
import { useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { FileChange } from "@/lib/agent-compare";
import { fileTree, type TreeNode } from "@/lib/skill-contents";

/**
 * The left pane of an agent's Contents tab (S90-24): its files as a tree, as an editor's explorer shows them.
 * Folders fold; the selected file is marked (`aria-selected`); the keyboard moves through it as through a
 * WAI-ARIA tree: up and down, right opens a folder or enters it, left closes it or goes to its parent, Home
 * and End, Enter or Space opens a file or folds a folder. One item takes the focus at a time (a roving
 * tabindex), so Tab leaves the tree.
 */

type Row = { node: TreeNode; depth: number; parent: string | null };

const MARK_TONE: Record<FileChange, string> = { M: "text-waiting-ink", A: "text-succeeded-ink", D: "text-failed-ink" };

/** A folder larger than this stays folded until asked, unless it holds the selected file. */
const FOLDED_ABOVE = 40;

function startsOpen(node: TreeNode, selected: string | null): boolean {
  return (!!selected && selected.startsWith(`${node.path}/`)) || node.count <= FOLDED_ABOVE;
}

function initialOpen(nodes: TreeNode[], selected: string | null, into = new Set<string>()): Set<string> {
  for (const node of nodes)
    if (node.children) {
      if (startsOpen(node, selected)) into.add(node.path);
      initialOpen(node.children, selected, into);
    }
  return into;
}

function visibleRows(nodes: TreeNode[], open: Set<string>, depth = 1, parent: string | null = null): Row[] {
  return nodes.flatMap((node) => [
    { node, depth, parent },
    ...(node.children && open.has(node.path) ? visibleRows(node.children, open, depth + 1, node.path) : []),
  ]);
}

export function AgentFileTree({
  paths,
  notes,
  selected,
  onSelect,
  label,
  marks,
  markLabels,
}: {
  paths: readonly string[];
  /** The paths that hold a note rather than a file (an image's source, an unreadable skill). */
  notes: ReadonlySet<string>;
  selected: string | null;
  onSelect: (path: string) => void;
  label: string;
  /** When two versions are compared (S90-25): each changed file's letter, modified, added or deleted. */
  marks?: ReadonlyMap<string, FileChange>;
  markLabels?: Record<FileChange, string>;
}) {
  // The same paths in a new array are the same tree: the folders the reader folded stay folded.
  const key = paths.join("\n");
  const nodes = useMemo(() => fileTree(key === "" ? [] : key.split("\n")), [key]);
  // What the reader folded or unfolded; every other folder follows `startsOpen`, so folders that arrive later
  // (a zip's list, a skill's files) and the folders of a newly selected file open by the same rule.
  const [toggled, setToggled] = useState<ReadonlyMap<string, boolean>>(new Map());
  const open = useMemo(() => {
    const defaults = initialOpen(nodes, selected);
    const all = new Set<string>();
    const walk = (list: TreeNode[]) =>
      list.forEach((n) => {
        if (!n.children) return;
        if (toggled.get(n.path) ?? defaults.has(n.path)) all.add(n.path);
        walk(n.children);
      });
    walk(nodes);
    return all;
  }, [nodes, selected, toggled]);

  const rows = useMemo(() => visibleRows(nodes, open), [nodes, open]);
  const [focused, setFocused] = useState<string | null>(null);
  const current = rows.some((r) => r.node.path === focused)
    ? focused
    : rows.some((r) => r.node.path === selected)
      ? selected
      : (rows[0]?.node.path ?? null);
  const items = useRef(new Map<string, HTMLDivElement>());
  const move = (path: string | undefined) => {
    if (!path) return;
    setFocused(path);
    items.current.get(path)?.focus();
  };
  const toggle = (path: string, to?: boolean) =>
    setToggled((was) => new Map(was).set(path, to ?? !open.has(path)));

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>, row: Row, index: number) {
    const folder = !!row.node.children;
    const expanded = folder && open.has(row.node.path);
    switch (event.key) {
      case "ArrowDown":
        move(rows[index + 1]?.node.path);
        break;
      case "ArrowUp":
        move(rows[index - 1]?.node.path);
        break;
      case "Home":
        move(rows[0]?.node.path);
        break;
      case "End":
        move(rows[rows.length - 1]?.node.path);
        break;
      case "ArrowRight":
        if (folder && !expanded) toggle(row.node.path, true);
        else if (folder) move(rows[index + 1]?.node.path);
        else return;
        break;
      case "ArrowLeft":
        if (expanded) toggle(row.node.path, false);
        else move(row.parent ?? undefined);
        break;
      case "Enter":
      case " ":
        if (folder) toggle(row.node.path);
        else onSelect(row.node.path);
        break;
      default:
        return;
    }
    event.preventDefault();
  }

  return (
    <div role="tree" aria-label={label} className="py-1 text-xs" data-testid="agent-file-tree">
      {rows.map((row, index) => {
        const { node } = row;
        const folder = !!node.children;
        const expanded = folder && open.has(node.path);
        const isSelected = !folder && node.path === selected;
        const note = notes.has(node.path);
        const Icon = folder ? Folder : note ? Info : FileText;
        const mark = folder ? undefined : marks?.get(node.path);
        return (
          <div
            key={`${folder ? "d" : "f"}:${node.path}`}
            ref={(element) => {
              if (element) items.current.set(node.path, element);
              else items.current.delete(node.path);
            }}
            role="treeitem"
            aria-level={row.depth}
            aria-expanded={folder ? expanded : undefined}
            aria-selected={folder ? undefined : isSelected}
            tabIndex={node.path === current ? 0 : -1}
            data-path={node.path}
            className={`flex cursor-pointer select-none items-center gap-1 rounded py-0.5 pr-2 font-mono outline-none focus-visible:ring-2 focus-visible:ring-focus ${
              isSelected ? "bg-primary-subtle font-semibold text-ink" : "text-ink-muted hover:bg-surface-muted hover:text-ink"
            }`}
            style={{ paddingLeft: `${(row.depth - 1) * 12 + 4}px` }}
            onClick={() => {
              setFocused(node.path);
              if (folder) toggle(node.path);
              else onSelect(node.path);
            }}
            onKeyDown={(event) => onKeyDown(event, row, index)}
          >
            {folder ? (
              expanded ? (
                <ChevronDown aria-hidden className="size-3 shrink-0" />
              ) : (
                <ChevronRight aria-hidden className="size-3 shrink-0" />
              )
            ) : (
              <span aria-hidden className="w-3 shrink-0" />
            )}
            <Icon aria-hidden className="size-3.5 shrink-0" />
            <span className={`break-all ${note ? "italic" : ""} ${mark === "D" ? "line-through" : ""}`}>{node.name}</span>
            {mark && (
              <span className={`ml-auto shrink-0 pl-2 font-semibold ${MARK_TONE[mark]}`} data-testid="tree-mark" title={markLabels?.[mark]}>
                <span aria-hidden>{mark}</span>
                <span className="sr-only">{markLabels?.[mark] ?? mark}</span>
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}
