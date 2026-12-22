// SPDX-License-Identifier: Apache-2.0
"use client";

import { useId, useState, type KeyboardEvent } from "react";
import { Input } from "@/components/ui";
import { fuzzyFilter } from "@/lib/agent-files";
import { useMessages } from "@/lib/i18n";

/**
 * Go to a file of the agent by typing part of its path (S90-24), as an editor's Ctrl+P / Cmd+P does: the
 * explorer opens it on that shortcut while the focus is inside it, and from a visible button. A combobox over a
 * listbox: up and down move, Enter opens, Escape closes and gives the focus back to where it was.
 */
export function QuickOpen({
  paths,
  onPick,
  onClose,
}: {
  paths: readonly string[];
  onPick: (path: string) => void;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const id = useId();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const matches = fuzzyFilter(paths, query);
  const at = Math.min(active, Math.max(matches.length - 1, 0));

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    switch (event.key) {
      case "ArrowDown":
        setActive(Math.min(at + 1, matches.length - 1));
        break;
      case "ArrowUp":
        setActive(Math.max(at - 1, 0));
        break;
      case "Enter":
        if (matches[at]) onPick(matches[at]);
        break;
      case "Escape":
        onClose();
        break;
      default:
        return;
    }
    event.preventDefault();
    event.stopPropagation();
  }

  return (
    <div
      role="dialog"
      aria-modal="false"
      aria-label={t("agents.contents.quickOpen")}
      className="raised absolute inset-x-4 top-2 z-20 mx-auto max-w-xl rounded border border-line-strong bg-surface p-2 shadow-lg"
      data-testid="quick-open"
    >
      <Input
        // The dialog opens on a gesture of the reader's: the focus goes to its field.
        // eslint-disable-next-line jsx-a11y/no-autofocus
        autoFocus
        role="combobox"
        aria-expanded
        aria-controls={`${id}-list`}
        aria-activedescendant={matches[at] ? `${id}-${at}` : undefined}
        aria-label={t("agents.contents.quickOpenField")}
        placeholder={t("agents.contents.quickOpenPlaceholder")}
        className="font-mono"
        value={query}
        onChange={(event) => {
          setQuery(event.target.value);
          setActive(0);
        }}
        onKeyDown={onKeyDown}
        onBlur={(event) => {
          if (!event.currentTarget.closest("[data-testid=quick-open]")?.contains(event.relatedTarget)) onClose();
        }}
      />
      <div id={`${id}-list`} role="listbox" aria-label={t("agents.contents.quickOpen")} className="mt-1 max-h-72 overflow-auto text-xs">
        {matches.map((path, n) => (
          <div
            key={path}
            id={`${id}-${n}`}
            role="option"
            tabIndex={-1}
            aria-selected={n === at}
            className={`cursor-pointer rounded px-2 py-1 font-mono ${n === at ? "bg-primary-subtle text-ink" : "text-ink-muted"}`}
            // A press keeps the focus in the field, so the dialog is not closed by its blur first.
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => onPick(path)}
            onKeyDown={(event) => event.key === "Enter" && onPick(path)}
          >
            <span className="font-semibold text-ink">{path.slice(path.lastIndexOf("/") + 1)}</span>{" "}
            <span>{path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : ""}</span>
          </div>
        ))}
      </div>
      {matches.length === 0 && <p className="px-2 py-1 text-xs text-ink-muted">{t("agents.contents.quickOpenNone")}</p>}
    </div>
  );
}
