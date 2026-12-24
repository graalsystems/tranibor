// SPDX-License-Identifier: Apache-2.0
/**
 * What a skill holds, read for a person (OR-1204-09): its `SKILL.md` split into the frontmatter and
 * the instructions, its files grouped by what they are (an Office template's 33 parts are one
 * PowerPoint template, not 33 lines), the tree of its folders, and the gate's findings grouped by
 * kind. Pure functions: the skill page renders them.
 */
import type { SkillFinding } from "./types";

export interface SkillMd {
  /** The frontmatter's top-level keys, in their order (`name`, `description`, `license`…). */
  meta: [string, string][];
  /** The instructions, without the frontmatter. */
  body: string;
}

/**
 * Splits a `SKILL.md`: a frontmatter between two `---` lines, whose top-level `key: value` lines are
 * kept (a folded `>` or literal `|` value, an indented block, or a value that goes on below is joined), then the markdown body.
 */
export function parseSkillMd(text: string): SkillMd {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  if (lines[0]?.trim() !== "---") return { meta: [], body: text };
  const end = lines.findIndex((line, index) => index > 0 && line.trim() === "---");
  if (end < 0) return { meta: [], body: text };
  const meta: [string, string][] = [];
  let style: "folded" | "literal" | "block" | "plain" | null = null;
  let parts: string[] = [];
  const close = () => {
    const last = meta[meta.length - 1];
    if (last && style) {
      const joined = parts.join(style === "literal" ? "\n" : " ");
      last[1] = style === "plain" ? unquote(joined) : joined;
    }
    style = null;
    parts = [];
  };
  for (const line of lines.slice(1, end)) {
    const top = /^([A-Za-z_][\w-]*):\s*(.*)$/.exec(line);
    if (top) {
      close();
      const raw = top[2]!.trim();
      if (/^[>|][-+]?$/.test(raw)) {
        style = raw.startsWith("|") ? "literal" : "folded";
        meta.push([top[1]!, ""]);
      } else if (raw === "") {
        style = "block";
        meta.push([top[1]!, ""]);
      } else {
        style = "plain";
        parts.push(raw);
        meta.push([top[1]!, ""]);
      }
    } else if (style && /^\s+\S/.test(line)) {
      parts.push(line.trim());
    }
  }
  close();
  return {
    meta,
    body: lines
      .slice(end + 1)
      .join("\n")
      .replace(/^\n+/, ""),
  };
}

function unquote(value: string): string {
  const quoted = /^(["'])(.*)\1$/.exec(value);
  if (!quoted) return value;
  if (quoted[1] === "'") return quoted[2]!.replaceAll("''", "'");
  // A double-quoted YAML scalar reads as a JSON string; the rare escape JSON lacks is shown as written.
  try {
    return JSON.parse(value) as string;
  } catch {
    return quoted[2]!;
  }
}

export interface TreeNode {
  name: string;
  /** The full path: a file's, or a folder's without its trailing slash. */
  path: string;
  /** A folder's entries, folders first; absent for a file. */
  children?: TreeNode[];
  /** The files under a folder, at any depth; 1 for a file. */
  count: number;
}

/** The folders and files of a version, as a tree: folders first, then files, each by name. */
export function fileTree(paths: readonly string[]): TreeNode[] {
  const root: TreeNode = { name: "", path: "", children: [], count: 0 };
  for (const path of paths) {
    const segments = path.split("/");
    let node = root;
    node.count += 1;
    segments.forEach((segment, index) => {
      const last = index === segments.length - 1;
      const at = segments.slice(0, index + 1).join("/");
      let child = node.children!.find((c) => c.name === segment && !!c.children === !last);
      if (!child) {
        child = last
          ? { name: segment, path: at, count: 1 }
          : { name: segment, path: at, children: [], count: 0 };
        node.children!.push(child);
      }
      if (!last) child.count += 1;
      node = child;
    });
  }
  const order = (nodes: TreeNode[]) => {
    nodes.sort((a, b) =>
      !!a.children !== !!b.children
        ? a.children
          ? -1
          : 1
        : a.name.localeCompare(b.name, undefined, { numeric: true }),
    );
    nodes.forEach((n) => n.children && order(n.children));
  };
  order(root.children!);
  return root.children!;
}

export type ContentKind =
  | "powerpoint"
  | "word"
  | "excel"
  | "script"
  | "reference"
  | "image"
  | "font"
  | "data"
  | "other";

export interface ContentGroup {
  kind: ContentKind;
  /** The folder of an Office template (`skeleton/ppt`); absent for the other kinds. */
  folder?: string;
  files: string[];
  /** For a PowerPoint template: how many slide layouts, masters, themes and media files. */
  parts?: { layouts: number; masters: number; themes: number; media: number };
}

/** The folder of an Office Open XML package, by its part folder: `ppt/`, `word/` or `xl/`. */
const OFFICE: Record<string, ContentKind> = {
  ppt: "powerpoint",
  word: "word",
  xl: "excel",
};
const SCRIPT = /\.(sh|bash|zsh|py|js|mjs|cjs|ts|rb|pl|php|ps1|bat|cmd|lua|go|rs|java)$/i;
const IMAGE = /\.(png|jpe?g|gif|webp|ico|svg|bmp)$/i;
const FONT = /\.(ttf|otf|woff2?)$/i;
const DATA = /\.(json|ya?ml|csv|tsv|toml|xml|ini)$/i;
const REFERENCE = /\.(md|markdown|txt|rst|html?)$/i;

function officeFolder(path: string): [string, ContentKind] | null {
  const segments = path.split("/");
  for (let index = 0; index < segments.length - 1; index += 1) {
    const kind = OFFICE[segments[index]!];
    if (kind) return [segments.slice(0, index + 1).join("/"), kind];
  }
  return null;
}

function kindOf(path: string): ContentKind {
  const folders = path.split("/").slice(0, -1);
  if (SCRIPT.test(path) || folders.includes("scripts")) return "script";
  if (IMAGE.test(path)) return "image";
  if (FONT.test(path)) return "font";
  if (REFERENCE.test(path)) return "reference";
  if (DATA.test(path)) return "data";
  return "other";
}

const ORDER: ContentKind[] = [
  "powerpoint",
  "word",
  "excel",
  "script",
  "reference",
  "data",
  "image",
  "font",
  "other",
];

/**
 * What the files of a version are, besides its `SKILL.md`: one group per Office template (its part
 * folder, and the package's `[Content_Types].xml`, `_rels/` and `docProps/` beside it), then the
 * scripts, references, data, images, fonts and anything else.
 */
export function summariseContents(paths: readonly string[]): ContentGroup[] {
  const templates = new Map<string, ContentGroup>();
  for (const path of paths) {
    const office = officeFolder(path);
    if (office && !templates.has(office[0]))
      templates.set(office[0], { kind: office[1], folder: office[0], files: [] });
  }
  const packageOf = (path: string): ContentGroup | undefined => {
    for (const [folder, group] of templates) {
      const base = folder.includes("/") ? folder.slice(0, folder.lastIndexOf("/") + 1) : "";
      if (path.startsWith(`${folder}/`)) return group;
      const rest = path.slice(base.length);
      if (
        path.startsWith(base) &&
        (rest === "[Content_Types].xml" || rest.startsWith("_rels/") || rest.startsWith("docProps/"))
      )
        return group;
    }
    return undefined;
  };
  const others = new Map<ContentKind, ContentGroup>();
  for (const path of [...paths].sort()) {
    if (path === "SKILL.md") continue;
    const template = packageOf(path);
    if (template) {
      template.files.push(path);
      continue;
    }
    const kind = kindOf(path);
    const group = others.get(kind) ?? { kind, files: [] };
    group.files.push(path);
    others.set(kind, group);
  }
  for (const group of templates.values()) {
    if (group.kind !== "powerpoint") continue;
    const under = (folder: string, file: RegExp) =>
      group.files.filter((f) => f.startsWith(`${group.folder}/${folder}/`) && file.test(f)).length;
    group.parts = {
      layouts: under("slideLayouts", /\/slideLayout[^/]*\.xml$/),
      masters: under("slideMasters", /\/slideMaster[^/]*\.xml$/),
      themes: under("theme", /\.xml$/),
      media: under("media", /./),
    };
  }
  return [...templates.values(), ...others.values()]
    .filter((g) => g.files.length > 0)
    .sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
}

export interface FindingGroup {
  code: string;
  /** The most severe of the group. */
  severity: string;
  count: number;
  /** One entry per distinct detail (`an outbound URL to schemas.openxmlformats.org`), with where. */
  details: { detail: string; places: { file: string | null; line: number | null }[] }[];
}

const RANK: Record<string, number> = { critical: 0, warning: 1, info: 2 };

/** The findings of a version, one group per kind: the most severe kind first, then the most frequent. */
export function groupFindings(findings: readonly SkillFinding[]): FindingGroup[] {
  const groups = new Map<string, FindingGroup>();
  for (const finding of findings) {
    const group = groups.get(finding.code) ?? {
      code: finding.code,
      severity: finding.severity,
      count: 0,
      details: [],
    };
    if ((RANK[finding.severity] ?? 3) < (RANK[group.severity] ?? 3)) group.severity = finding.severity;
    group.count += 1;
    let entry = group.details.find((d) => d.detail === finding.detail);
    if (!entry) {
      entry = { detail: finding.detail, places: [] };
      group.details.push(entry);
    }
    entry.places.push({ file: finding.file ?? null, line: finding.line ?? null });
    groups.set(finding.code, group);
  }
  for (const group of groups.values()) group.details.sort((a, b) => b.places.length - a.places.length);
  return [...groups.values()].sort(
    (a, b) => (RANK[a.severity] ?? 3) - (RANK[b.severity] ?? 3) || b.count - a.count,
  );
}
