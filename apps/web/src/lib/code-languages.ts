// SPDX-License-Identifier: Apache-2.0
import type { StreamParser } from "@codemirror/language";
import type { Extension } from "@codemirror/state";
import type { CodeLanguage } from "@/lib/agent-files";

/**
 * The grammar of each language the read-only viewer highlights (S90-24), each loaded when a file of it is
 * first opened: the page itself ships none of them. Most are CodeMirror's stream modes
 * (`@codemirror/legacy-modes`), a few kilobytes each where a Lezer grammar weighs 40 to 80 kB (measured on
 * 2026-12-22: Python 40 kB, JavaScript with TypeScript 80 kB); a read-only view needs their tokens, not a
 * syntax tree. YAML is the editor's own grammar; Markdown a stream mode of this file (`@lezer/markdown` weighs
 * 36 kB, and `@codemirror/lang-markdown` pulls in the HTML, CSS and JavaScript grammars besides).
 */
type MarkdownState = { fence: string | null };

/**
 * Markdown's lines as a stream mode, written here: headings, fenced code, quotes, list markers, inline code,
 * emphasis and links — what a reader's eye needs, at a few hundred bytes where `@lezer/markdown` weighs 36 kB.
 */
const MARKDOWN: StreamParser<MarkdownState> = {
  name: "markdown",
  startState: () => ({ fence: null }),
  copyState: (state) => ({ ...state }),
  token(stream, state) {
    if (stream.sol()) {
      const fence = stream.match(/^\s*(`{3,}|~{3,})/, false) as RegExpMatchArray | null;
      if (fence) {
        const mark = fence[1]!.slice(0, 3);
        if (state.fence === null || state.fence === mark) state.fence = state.fence === null ? mark : null;
        stream.skipToEnd();
        return "meta";
      }
      if (state.fence !== null) {
        stream.skipToEnd();
        return "string";
      }
      if (stream.match(/^#{1,6}\s.*$/)) return "heading";
      if (stream.match(/^\s*>/)) return "comment";
      if (stream.match(/^\s*(?:[-*+]|\d+[.)])\s/)) return "keyword";
      if (stream.match(/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/)) return "meta";
    }
    if (state.fence !== null) {
      stream.skipToEnd();
      return "string";
    }
    if (stream.match(/^`[^`]*`/)) return "string";
    if (stream.match(/^(\*\*|__)(?=\S)[^]*?\S\1/)) return "strong";
    if (stream.match(/^(\*|_)(?=\S)[^*_]*?\S\1/)) return "emphasis";
    if (stream.match(/^!?\[[^\]]*\]\([^)]*\)/)) return "link";
    stream.next();
    stream.eatWhile(/[^`*_![\s]/);
    return null;
  },
};

/** A CodeMirror 5 stream mode of `@codemirror/legacy-modes`, as a CodeMirror 6 language. */
async function stream<S>(mode: Promise<StreamParser<S>>): Promise<Extension> {
  const [{ StreamLanguage }, parser] = await Promise.all([import("@codemirror/language"), mode]);
  return StreamLanguage.define(parser);
}

const LOADERS: Record<Exclude<CodeLanguage, "text">, () => Promise<Extension>> = {
  python: () => stream(import("@codemirror/legacy-modes/mode/python").then((m) => m.python)),
  yaml: async () => (await import("@codemirror/lang-yaml")).yaml(),
  json: () => stream(import("@codemirror/legacy-modes/mode/javascript").then((m) => m.json)),
  javascript: () => stream(import("@codemirror/legacy-modes/mode/javascript").then((m) => m.javascript)),
  typescript: () => stream(import("@codemirror/legacy-modes/mode/javascript").then((m) => m.typescript)),
  markdown: () => stream(Promise.resolve(MARKDOWN)),
  toml: () => stream(import("@codemirror/legacy-modes/mode/toml").then((m) => m.toml)),
  shell: () => stream(import("@codemirror/legacy-modes/mode/shell").then((m) => m.shell)),
  dockerfile: () => stream(import("@codemirror/legacy-modes/mode/dockerfile").then((m) => m.dockerFile)),
};

const loaded = new Map<CodeLanguage, Promise<Extension | null>>();

/** The grammar of a language, loaded once; `null` for plain text or a grammar that failed to load. */
export function loadLanguage(language: CodeLanguage): Promise<Extension | null> {
  if (language === "text") return Promise.resolve(null);
  let pending = loaded.get(language);
  if (!pending) {
    pending = LOADERS[language]().catch(() => {
      loaded.delete(language);
      return null;
    });
    loaded.set(language, pending);
  }
  return pending;
}
