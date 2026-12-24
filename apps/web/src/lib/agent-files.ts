// SPDX-License-Identifier: Apache-2.0
import type { AgentSpec, HostedRuntime } from "@/lib/types";
import { skillFileLabel } from "@/lib/skill-files";
import { toYaml } from "@/lib/yaml-dump";

/**
 * An agent version as the files it is made of (S90-24), the model behind the Contents tab's explorer: the spec
 * as `agent.yaml`, its instructions as `instructions.md`, a hosted zip's files under `source/`, each bound
 * skill's files under `skills/<slug>/`, a remote agent's pinned card as `card.json`. What cannot be read from
 * the console (an image's files, a skill the reader may not read) is a note in the tree, never a gap.
 */

/** Why a node of the tree holds a sentence rather than a file. */
export type AgentFileNote =
  | { kind: "image"; image: string }
  | { kind: "code"; image: string; command: string }
  | { kind: "sourceUnreadable"; reason: string }
  | { kind: "skillUnreadable"; slug: string; reason: string };

export type AgentFile =
  /** Text the console holds already: the spec, the instructions, the card, a skill's file. */
  | { path: string; kind: "text"; text: string }
  /** A file of the hosted zip, read through `getAgentSourceFile` when it is opened. */
  | { path: string; kind: "source"; sourcePath: string }
  /** A file the console holds as bytes only (a skill's image or font): its size is shown, never its base64. */
  | { path: string; kind: "binary"; label: string; content: string }
  | { path: string; kind: "note"; note: AgentFileNote };

/** What the explorer knows of the version's zip: its file list once read, or why it could not be. */
export type SourceListing = { files?: readonly string[]; error?: string };

/** One skill the version binds: its files at the version shown, or why they cannot be read. */
export type SkillListing = { slug: string; files?: Record<string, string>; error?: string };

export const SPEC_FILE = "agent.yaml";
export const INSTRUCTIONS_FILE = "instructions.md";
export const CARD_FILE = "card.json";
export const SOURCE_DIR = "source";

function hostedOf(spec: AgentSpec): HostedRuntime | undefined {
  return spec.runtime?.kind === "hosted" ? (spec.runtime as HostedRuntime) : undefined;
}

/** The sha256 of the zip a hosted version names; none for an image, or for any other runtime. */
export function zipDigest(spec: AgentSpec): string | null {
  const source = hostedOf(spec)?.source;
  return source?.type === "zip" ? source.sha256 : null;
}

/**
 * The zip file the entry point runs, as the platform reads it: the first word of `entry_point` that is one of
 * the zip's files (`python main.py`, `node dist/index.js`, `./start.sh`). `python -m pkg` names none.
 */
export function entryFile(spec: AgentSpec, files: readonly string[]): string | null {
  const source = hostedOf(spec)?.source;
  if (source?.type !== "zip") return null;
  const present = new Set(files);
  for (const word of source.entry_point) {
    const path = word.replace(/^\.\//, "");
    if (present.has(path)) return path;
  }
  return null;
}

/** Every node of the explorer's tree, in the order the tree sorts them (folders first, then by name). */
export function agentFiles({
  spec,
  remote,
  source,
  skills,
}: {
  spec: AgentSpec;
  remote: boolean;
  source?: SourceListing;
  skills: readonly SkillListing[];
}): AgentFile[] {
  const out: AgentFile[] = [{ path: SPEC_FILE, kind: "text", text: toYaml(spec) }];
  const runtime = spec.runtime;
  if (remote) {
    const a2a = runtime?.kind === "a2a" ? runtime : undefined;
    const card = a2a?.pinned_card ?? { url: a2a?.card_url ?? "" };
    out.push({ path: CARD_FILE, kind: "text", text: `${JSON.stringify(card, null, 2)}\n` });
    return out;
  }
  if (spec.instructions) out.push({ path: INSTRUCTIONS_FILE, kind: "text", text: spec.instructions });
  const hosted = hostedOf(spec);
  if (hosted?.source.type === "image") {
    const image = hosted.source.digest
      ? `${hosted.source.ref.split("@")[0]}@${hosted.source.digest}`
      : hosted.source.ref;
    out.push({ path: SOURCE_DIR, kind: "note", note: { kind: "image", image } });
  } else if (hosted?.source.type === "zip") {
    if (source?.error)
      out.push({ path: SOURCE_DIR, kind: "note", note: { kind: "sourceUnreadable", reason: source.error } });
    for (const file of source?.files ?? [])
      out.push({ path: `${SOURCE_DIR}/${file}`, kind: "source", sourcePath: file });
  } else if (runtime?.kind === "code") {
    out.push({
      path: SOURCE_DIR,
      kind: "note",
      note: { kind: "code", image: runtime.image, command: runtime.command.join(" ") },
    });
  }
  for (const skill of skills) {
    const at = `skills/${skill.slug}`;
    if (skill.error) {
      out.push({ path: at, kind: "note", note: { kind: "skillUnreadable", slug: skill.slug, reason: skill.error } });
      continue;
    }
    for (const [file, content] of Object.entries(skill.files ?? {})) {
      const label = skillFileLabel(file, content);
      out.push(
        label === null
          ? { path: `${at}/${file}`, kind: "text", text: content }
          : { path: `${at}/${file}`, kind: "binary", label, content },
      );
    }
  }
  return out;
}

/** The file opened when the address names none: the entry point of a zip, else the instructions, else the spec. */
export function defaultFile(spec: AgentSpec, files: readonly AgentFile[]): string {
  const sources = files.flatMap((f) => (f.kind === "source" ? [f.sourcePath] : []));
  const entry = entryFile(spec, sources);
  if (entry) return `${SOURCE_DIR}/${entry}`;
  return files.some((f) => f.path === INSTRUCTIONS_FILE) ? INSTRUCTIONS_FILE : SPEC_FILE;
}

/** The languages the viewer highlights; anything else is shown as plain text. */
export type CodeLanguage =
  | "python"
  | "yaml"
  | "markdown"
  | "json"
  | "javascript"
  | "typescript"
  | "toml"
  | "shell"
  | "dockerfile"
  | "text";

const BY_EXTENSION: Record<string, CodeLanguage> = {
  py: "python",
  pyi: "python",
  yaml: "yaml",
  yml: "yaml",
  md: "markdown",
  markdown: "markdown",
  json: "json",
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  jsx: "javascript",
  ts: "typescript",
  tsx: "typescript",
  mts: "typescript",
  cts: "typescript",
  toml: "toml",
  sh: "shell",
  bash: "shell",
};

/** A file's language, from its extension (a `Dockerfile` by its name). */
export function languageOf(path: string): CodeLanguage {
  const name = path.slice(path.lastIndexOf("/") + 1);
  if (/^dockerfile$/i.test(name) || /\.dockerfile$/i.test(name)) return "dockerfile";
  const dot = name.lastIndexOf(".");
  return dot > 0 ? (BY_EXTENSION[name.slice(dot + 1).toLowerCase()] ?? "text") : "text";
}

/**
 * The paths a quick-open query matches, best first (S90-24): the query's characters in order, anywhere in the
 * path (`rul` finds `source/triager/rules.py`). A match in the file's name, at the start of a segment or in a
 * run of consecutive characters ranks higher; an empty query keeps every path in its order.
 */
export function fuzzyFilter(paths: readonly string[], query: string, limit = 50): string[] {
  const wanted = query.toLowerCase().replace(/\s+/g, "");
  if (!wanted) return paths.slice(0, limit);
  const scored: { path: string; score: number }[] = [];
  for (const path of paths) {
    const lower = path.toLowerCase();
    const nameStart = lower.lastIndexOf("/") + 1;
    let at = -1;
    let score = 0;
    let run = 0;
    let matched = true;
    for (const char of wanted) {
      const next = lower.indexOf(char, at + 1);
      if (next < 0) {
        matched = false;
        break;
      }
      run = next === at + 1 ? run + 1 : 0;
      score += 1 + run * 2 + (next >= nameStart ? 2 : 0) + (next === 0 || "/._-".includes(lower[next - 1]!) ? 3 : 0);
      at = next;
    }
    if (matched) scored.push({ path, score: score - path.length / 100 });
  }
  return scored
    .sort((a, b) => b.score - a.score || a.path.localeCompare(b.path))
    .slice(0, limit)
    .map((s) => s.path);
}

/** The module a Python file of a zip is (`triager/rules.py` is `triager.rules`, a package's `__init__.py` the package). */
export function pythonModule(path: string): string | null {
  if (!path.endsWith(".py")) return null;
  const parts = path.slice(0, -3).split("/");
  if (parts[parts.length - 1] === "__init__") parts.pop();
  return parts.length ? parts.join(".") : null;
}

/**
 * The modules a Python file imports, read with a regular expression, not a parser: `import a.b, c`,
 * `from a.b import c` (which may name the module `a.b.c`), and the relative forms resolved from the file's
 * package (`from .rules import x` in `triager/main.py` is `triager.rules`).
 */
export function pythonImports(path: string, text: string): Set<string> {
  const out = new Set<string>();
  const here = path.split("/").slice(0, -1);
  const resolve = (dots: number, name: string): string | null => {
    if (dots === 0) return name;
    if (dots - 1 > here.length) return null;
    return [...here.slice(0, here.length - (dots - 1)), ...(name ? [name] : [])].join(".");
  };
  for (const line of text.split("\n")) {
    const plain = /^\s*import\s+([\w.,\s]+?)\s*(?:#.*)?$/.exec(line);
    if (plain) {
      for (const part of plain[1]!.split(",")) {
        const name = part.trim().split(/\s+as\s+/)[0]!.trim();
        if (name) out.add(name);
      }
      continue;
    }
    const from = /^\s*from\s+(\.*)([\w.]*)\s+import\s+\(?([\w,\s*]+)/.exec(line);
    if (!from) continue;
    const parent = resolve(from[1]!.length, from[2]!);
    if (parent === null) continue;
    if (parent) out.add(parent);
    for (const part of from[3]!.split(",")) {
      const name = part.trim().split(/\s+as\s+/)[0]!.trim();
      if (name && name !== "*") out.add(parent ? `${parent}.${name}` : name);
    }
  }
  return out;
}

/** Which of the given Python files import the module `path` is (their paths, sorted). */
export function importedBy(path: string, texts: ReadonlyMap<string, string>): string[] {
  const target = pythonModule(path);
  if (!target) return [];
  return [...texts]
    .filter(([other, text]) => other !== path && pythonImports(other, text).has(target))
    .map(([other]) => other)
    .sort();
}

/** The requirement lines of a `requirements.txt`, comments and blank lines left out; `pinned` when `==` fixes it. */
export function requirementLines(text: string): { line: string; pinned: boolean }[] {
  return text
    .split("\n")
    .map((line) => line.replace(/(^|\s)#.*$/, "").trim())
    .filter((line) => line && !line.startsWith("-"))
    .map((line) => ({ line, pinned: /===?/.test(line) || line.includes(" @ ") }));
}
