// SPDX-License-Identifier: Apache-2.0
import { useState } from "react";
import { Badge } from "@/components/ui";
import {
  groupLabel,
  GROUP_ORDER,
  type LineChange,
  type SpecChange,
} from "@/lib/agent-diff";
import { useMessages } from "@/lib/i18n";

/**
 * The structured difference between two versions (S40-12), as words and signs, never colour alone: each
 * change says "Added", "Removed" or "Changed from … to …" and carries a `+`, a `−` or a `~`. Shared by
 * the compare view and the builder's Changes panel.
 */

const SIGN = { added: "+", removed: "−", changed: "~" } as const;
const WORD = {
  added: "agents.changes.added",
  removed: "agents.changes.removed",
  changed: "agents.changes.changed",
} as const;
const TONE = { added: "ok", removed: "danger", changed: "warn" } as const;

/** Context kept around a changed line; longer runs of unchanged lines fold. */
const CONTEXT = 2;

type Row = { line: LineChange } | { folded: number };

function rows(lines: LineChange[]): Row[] {
  const keep = lines.map(
    (line, i) =>
      line.kind !== "same" ||
      lines
        .slice(Math.max(0, i - CONTEXT), i + CONTEXT + 1)
        .some((near) => near.kind !== "same"),
  );
  const out: Row[] = [];
  let skipped = 0;
  lines.forEach((line, i) => {
    if (keep[i]) {
      if (skipped) out.push({ folded: skipped });
      skipped = 0;
      out.push({ line });
    } else skipped++;
  });
  if (skipped) out.push({ folded: skipped });
  return out;
}

function Lines({ lines }: { lines: LineChange[] }) {
  const { t } = useMessages();
  return (
    <pre
      className="whitespace-pre-wrap break-words rounded bg-surface-muted p-3 text-xs"
      aria-label={t("agents.changes.changedInstructions")}
    >
      {rows(lines).map((row, i) =>
        "folded" in row ? (
          <div key={i} className="text-ink-muted">
            {row.folded === 1
              ? t("agents.changes.unchangedOne")
              : t("agents.changes.unchangedMany", { count: row.folded })}
          </div>
        ) : (
          <div
            key={i}
            className={
              row.line.kind === "same"
                ? "text-ink-muted"
                : "font-medium text-ink"
            }
          >
            <span aria-hidden="true">
              {row.line.kind === "added"
                ? "+ "
                : row.line.kind === "removed"
                  ? "− "
                  : "  "}
            </span>
            {row.line.kind !== "same" && (
              <span className="sr-only">
                {row.line.kind === "added"
                  ? t("agents.changes.addedLine")
                  : t("agents.changes.removedLine")}
              </span>
            )}
            {row.line.text || " "}
          </div>
        ),
      )}
    </pre>
  );
}

function Change({ change }: { change: SpecChange }) {
  const { t } = useMessages();
  const [whole, setWhole] = useState(false);
  return (
    <li className="space-y-1.5 text-sm" data-testid={`change-${change.field}`}>
      <div className="flex flex-wrap items-baseline gap-2">
        <span aria-hidden="true" className="font-mono">
          {SIGN[change.kind]}
        </span>
        <Badge tone={TONE[change.kind]}>{t(WORD[change.kind])}</Badge>
        <span className="font-medium">{change.label}</span>
        {!change.lines && !change.tooLong && (
          <span className="text-ink-muted">
            {change.kind === "changed" ? (
              <>
                {t("agents.changes.from")} <code>{change.before}</code>{" "}
                {t("agents.changes.to")} <code>{change.after}</code>
              </>
            ) : (
              <code>
                {change.kind === "added" ? change.after : change.before}
              </code>
            )}
            {change.detail && (
              <span className="ml-2 font-mono text-xs">{change.detail}</span>
            )}
          </span>
        )}
      </div>
      {change.lines && <Lines lines={change.lines} />}
      {change.tooLong && (
        <div className="space-y-1.5">
          <p className="text-xs text-ink-muted">
            {t("agents.changes.tooLong")}
          </p>
          <button
            type="button"
            className="text-xs underline"
            aria-expanded={whole}
            onClick={() => setWhole(!whole)}
          >
            {whole
              ? t("agents.changes.hideBoth")
              : t("agents.changes.showBoth")}
          </button>
          {whole && (
            <div className="grid gap-2 md:grid-cols-2">
              {/* A long text scrolls: it must take the keyboard focus to be scrolled without a mouse. */}
              <pre
                className="max-h-96 overflow-auto rounded bg-surface-muted p-3 text-xs"
                aria-label={t("agents.changes.before")}
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
                tabIndex={0}
              >
                {change.before}
              </pre>
              <pre
                className="max-h-96 overflow-auto rounded bg-surface-muted p-3 text-xs"
                aria-label={t("agents.changes.after")}
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
                tabIndex={0}
              >
                {change.after}
              </pre>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

/** The changes, grouped as the read view groups a version; empty says so. */
export function ChangeList({
  changes,
  empty,
}: {
  changes: SpecChange[];
  empty?: string;
}) {
  const { t } = useMessages();
  if (changes.length === 0)
    return (
      <p className="text-sm text-ink-muted">
        {empty ?? t("agents.changes.none")}
      </p>
    );
  return (
    <div className="space-y-4" data-testid="changes">
      {GROUP_ORDER.map((group) => {
        const inGroup = changes.filter((c) => c.group === group);
        if (inGroup.length === 0) return null;
        return (
          <section
            key={group}
            aria-label={groupLabel(group)}
            className="space-y-2"
          >
            <h3 className="text-xs font-medium text-ink-muted">
              {groupLabel(group)}
            </h3>
            <ul className="space-y-3">
              {inGroup.map((change) => (
                <Change
                  key={`${change.field}-${change.label}-${change.kind}`}
                  change={change}
                />
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
