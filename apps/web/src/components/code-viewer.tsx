// SPDX-License-Identifier: Apache-2.0
"use client";

import { syntaxHighlighting } from "@codemirror/language";
import { Compartment, EditorState } from "@codemirror/state";
import { EditorView, highlightActiveLine, highlightActiveLineGutter, lineNumbers } from "@codemirror/view";
import { classHighlighter } from "@lezer/highlight";
import { useEffect, useRef, useState } from "react";
import type { CodeLanguage } from "@/lib/agent-files";
import { loadLanguage } from "@/lib/code-languages";

/**
 * A file as written, read-only, with line numbers and its language's colours (S90-24): the right pane of an
 * agent's Contents tab. CodeMirror 6, as the YAML editor; the grammar of the language is loaded when the file
 * opens. Tokens carry Lezer's stable classes (`tok-keyword`, `tok-string`…), coloured by the console's tokens,
 * so light and dark follow with no code. The text can be selected and copied, never changed.
 */
export function CodeViewer({
  value,
  language,
  label,
}: {
  value: string;
  language: CodeLanguage;
  label: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const grammar = useRef(new Compartment());
  const [active, setActive] = useState<CodeLanguage | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const instance = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: value,
        extensions: [
          lineNumbers(),
          highlightActiveLine(),
          highlightActiveLineGutter(),
          grammar.current.of([]),
          syntaxHighlighting(classHighlighter),
          THEME,
          EditorState.readOnly.of(true),
          // A long line wraps: a sideways scroller holding no focusable element fails axe.
          EditorView.lineWrapping,
          EditorView.contentAttributes.of({ "aria-label": label, "aria-readonly": "true" }),
        ],
      }),
    });
    view.current = instance;
    return () => {
      instance.destroy();
      view.current = null;
    };
    // One view per file: the parent keys this component by the file's path.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let current = true;
    void loadLanguage(language).then((extension) => {
      if (!current || !view.current) return;
      view.current.dispatch({ effects: grammar.current.reconfigure(extension ?? []) });
      setActive(extension ? language : "text");
    });
    return () => {
      current = false;
    };
  }, [language]);

  return (
    <div
      className="h-full min-h-[20rem] overflow-hidden"
      data-testid="code-viewer"
      data-language={active ?? undefined}
    >
      <div ref={host} className="h-full" />
    </div>
  );
}

/** The console's tokens (`--tranibor-*`), as in the YAML editor. */
const THEME = EditorView.theme({
  "&": {
    height: "100%",
    fontSize: "12px",
    color: "var(--tranibor-ink)",
    backgroundColor: "var(--tranibor-surface)",
  },
  ".cm-scroller": { fontFamily: "var(--tranibor-font-mono)", lineHeight: "1.6" },
  // `ink-muted`, not `ink-subtle`: the line numbers must pass the AA contrast (axe measures it).
  ".cm-gutters": {
    backgroundColor: "var(--tranibor-surface-muted)",
    color: "var(--tranibor-ink-muted)",
    borderRight: "1px solid var(--tranibor-line)",
  },
  ".cm-activeLine": { backgroundColor: "var(--tranibor-surface-muted)" },
  ".cm-activeLineGutter": { backgroundColor: "var(--tranibor-surface-sunken)", color: "var(--tranibor-ink)" },
  "&.cm-focused": { outline: "2px solid var(--tranibor-focus)", outlineOffset: "-2px" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground": {
    backgroundColor: "var(--tranibor-accent-soft)",
  },
  ".tok-keyword, .tok-operatorKeyword, .tok-controlKeyword, .tok-definitionKeyword, .tok-moduleKeyword": {
    color: "var(--tranibor-accent-strong)",
    fontWeight: "600",
  },
  ".tok-propertyName, .tok-heading, .tok-typeName, .tok-className": { color: "var(--tranibor-accent-strong)" },
  ".tok-string, .tok-string2, .tok-url, .tok-link": { color: "var(--tranibor-ok)" },
  ".tok-number, .tok-bool, .tok-atom, .tok-null": { color: "var(--tranibor-warn)" },
  ".tok-comment, .tok-meta": { color: "var(--tranibor-ink-muted)", fontStyle: "italic" },
  ".tok-heading": { fontWeight: "600" },
  ".tok-emphasis": { fontStyle: "italic" },
  ".tok-strong": { fontWeight: "600" },
});
