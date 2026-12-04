// SPDX-License-Identifier: Apache-2.0
"use client";

import { MarkdownView } from "@/components/markdown-view";
import { Disclosure } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  fileTree,
  parseSkillMd,
  summariseContents,
  type ContentGroup,
  type ContentKind,
  type TreeNode,
} from "@/lib/skill-contents";
import { skillFileLabel } from "@/lib/skill-files";

/**
 * The two views of a skill version's files (OR-1204-09). **Preview**, by default: the `SKILL.md`
 * frontmatter as a header, what the skill holds grouped by kind (an Office template is one line), a
 * folded tree of its files and the instructions rendered. **Raw**: the tree, and each file as written.
 */

const KIND: Record<ContentKind, MessageKey> = {
  powerpoint: "agents.skill.kind.powerpoint",
  word: "agents.skill.kind.word",
  excel: "agents.skill.kind.excel",
  script: "agents.skill.kind.script",
  reference: "agents.skill.kind.reference",
  data: "agents.skill.kind.data",
  image: "agents.skill.kind.image",
  font: "agents.skill.kind.font",
  other: "agents.skill.kind.other",
};

/** At most this many file names are spelt out in a group's line; the tree has them all. */
const NAMED = 4;

function useCount() {
  const { t } = useMessages();
  return (count: number) =>
    count === 1
      ? t("agents.runtimeForm.filesOne")
      : t("agents.runtimeForm.filesMany", { count });
}

function GroupLine({
  group,
  onOpen,
}: {
  group: ContentGroup;
  onOpen: (path: string) => void;
}) {
  const { t } = useMessages();
  const count = useCount();
  const parts = group.parts;
  return (
    <li className="space-y-0.5" data-testid={`content-${group.kind}`}>
      <p>
        <span className="font-medium text-ink">{t(KIND[group.kind])}</span>
        {" · "}
        {group.folder
          ? t("agents.skill.filesUnder", {
              files: count(group.files.length),
              folder: group.folder,
            })
          : count(group.files.length)}
      </p>
      {parts && (
        <p className="text-xs text-ink-muted">
          {t("agents.skill.pptParts", parts)}
        </p>
      )}
      {!group.folder && (
        <p className="flex flex-wrap gap-x-2 text-xs">
          {group.files.slice(0, NAMED).map((file) => (
            <button
              key={file}
              type="button"
              className="font-mono text-ink-muted underline-offset-2 hover:underline"
              onClick={() => onOpen(file)}
            >
              {file}
            </button>
          ))}
          {group.files.length > NAMED && (
            <span className="text-ink-muted">
              {t("agents.skill.andMore", {
                count: group.files.length - NAMED,
              })}
            </span>
          )}
        </p>
      )}
    </li>
  );
}

/** A tree of folders that fold, each with how many files it holds; a file is a button. */
export function FileTree({
  paths,
  selected,
  onSelect,
}: {
  paths: readonly string[];
  selected?: string | null;
  onSelect: (path: string) => void;
}) {
  return (
    <ul className="space-y-0.5 text-xs" data-testid="file-tree">
      {fileTree(paths).map((node) => (
        <Node
          key={node.path}
          node={node}
          selected={selected}
          onSelect={onSelect}
        />
      ))}
    </ul>
  );
}

function Node({
  node,
  selected,
  onSelect,
}: {
  node: TreeNode;
  selected?: string | null;
  onSelect: (path: string) => void;
}) {
  if (!node.children)
    return (
      <li>
        <button
          type="button"
          aria-current={node.path === selected ? "true" : undefined}
          className={`break-all text-left font-mono hover:underline ${node.path === selected ? "font-semibold text-ink" : "text-ink-muted"}`}
          onClick={() => onSelect(node.path)}
        >
          {node.name}
        </button>
      </li>
    );
  // A folder holding the selected file opens; a big one stays folded until asked.
  const open =
    (!!selected && selected.startsWith(`${node.path}/`)) || node.count <= 8;
  return (
    <li>
      <details open={open} className="group">
        <summary className="cursor-pointer list-none font-mono marker:hidden [&::-webkit-details-marker]:hidden">
          <span
            aria-hidden
            className="mr-1 inline-block text-ink-muted transition-transform group-open:rotate-90"
          >
            ›
          </span>
          {node.name}/{" "}
          <span className="text-ink-muted" data-testid="folder-count">
            ({node.count})
          </span>
        </summary>
        <ul className="ml-3 space-y-0.5 border-l border-line pl-2">
          {node.children.map((child) => (
            <Node
              key={child.path}
              node={child}
              selected={selected}
              onSelect={onSelect}
            />
          ))}
        </ul>
      </details>
    </li>
  );
}

/** The Preview view: what the skill is, what it holds, and its instructions as they read. */
export function SkillPreview({
  files,
  onOpen,
}: {
  files: Record<string, string>;
  onOpen: (path: string) => void;
}) {
  const { t } = useMessages();
  const count = useCount();
  const paths = Object.keys(files).sort();
  const skillMd = files["SKILL.md"];
  const parsed = skillMd === undefined ? null : parseSkillMd(skillMd);
  const meta = new Map(parsed?.meta ?? []);
  const others = (parsed?.meta ?? []).filter(
    ([key]) => key !== "name" && key !== "description",
  );
  const groups = summariseContents(paths);
  return (
    <div className="space-y-5" data-testid="skill-preview">
      {parsed && (meta.has("name") || meta.has("description")) && (
        <header className="space-y-1" data-testid="skill-header">
          {meta.get("name") && (
            <p className="font-mono text-sm font-semibold text-ink" data-verbatim>
              {meta.get("name")}
            </p>
          )}
          {meta.get("description") && (
            <p className="text-sm text-ink-muted">{meta.get("description")}</p>
          )}
          {others.length > 0 && (
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-xs">
              {others.map(([key, value]) => (
                <div key={key} className="contents">
                  <dt className="text-ink-muted">{key}</dt>
                  <dd className="break-words">{value}</dd>
                </div>
              ))}
            </dl>
          )}
        </header>
      )}
      <section className="space-y-2" aria-label={t("agents.skill.contains")}>
        <h3 className="text-sm font-semibold text-ink">
          {t("agents.skill.contains")}
        </h3>
        {groups.length === 0 ? (
          <p className="text-sm text-ink-muted">
            {t("agents.skill.onlySkillMd")}
          </p>
        ) : (
          <ul className="space-y-2 text-sm" data-testid="contents">
            {groups.map((group) => (
              <GroupLine
                key={`${group.kind}-${group.folder ?? ""}`}
                group={group}
                onOpen={onOpen}
              />
            ))}
          </ul>
        )}
        {paths.length > 1 && (
          <Disclosure
            title={t("agents.skill.allFiles")}
            summary={count(paths.length)}
          >
            <FileTree paths={paths} onSelect={onOpen} />
          </Disclosure>
        )}
      </section>
      <section className="space-y-2" aria-label={t("agents.skill.instructions")}>
        <h3 className="text-sm font-semibold text-ink">
          {t("agents.skill.instructions")}
        </h3>
        {parsed ? (
          <div data-verbatim>
            <MarkdownView text={parsed.body} />
          </div>
        ) : (
          <p className="text-sm text-ink-muted">{t("agents.skill.noSkillMd")}</p>
        )}
      </section>
    </div>
  );
}

/** The Raw view: the tree, and the file picked exactly as stored (a binary says its size). */
export function SkillRaw({
  files,
  selected,
  onSelect,
}: {
  files: Record<string, string>;
  selected: string | null;
  onSelect: (path: string) => void;
}) {
  const paths = Object.keys(files).sort();
  const shown =
    selected && selected in files
      ? selected
      : (paths.find((f) => f === "SKILL.md") ?? paths[0] ?? null);
  return (
    <div
      className="grid gap-4 md:grid-cols-[16rem_1fr]"
      data-testid="files"
    >
      <FileTree paths={paths} selected={shown} onSelect={onSelect} />
      {shown && (
        <div className="min-w-0 space-y-1">
          <p className="break-all font-mono text-xs text-ink-muted">{shown}</p>
          <pre
            aria-label={shown}
            className="max-h-[70vh] overflow-auto whitespace-pre-wrap break-words rounded bg-surface-muted p-3 text-xs"
          >
            {skillFileLabel(shown, files[shown]) ?? files[shown]}
          </pre>
        </div>
      )}
    </div>
  );
}
