// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Drawer,
  Empty,
  ErrorNote,
  Field,
  Textarea,
} from "@/components/ui";
import { diffSpecs } from "@/lib/agent-diff";
import {
  canEdit,
  currentVersion,
  previousVersion,
  sortedVersions,
  versionOf,
} from "@/lib/agent-versions";
import { ApiError, api } from "@/lib/api";
import { relative, someOf } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { Agent } from "@/lib/types";
import { RevisionChannels } from "./channels";
import { english, type Translate } from "./registry";
import { ChangeList } from "./spec-changes";

/**
 * An agent's history (S40-12, ADR 0076): a revision per line with its message, who and when, what it
 * is (current, restored from, pinned by), what changed since the one before, any two compared field by
 * field, and the way back: restoring appends a copy as the next revision and never rewrites one.
 */

/** The sentence a refused publication or restore deserves, from the problem's `code`. */
export function refusalSentence(
  cause: unknown,
  t: Translate = english,
): string {
  if (cause instanceof ApiError) {
    const {
      code,
      latest_version: latest,
      latest_author: author,
    } = cause.problem;
    if (code === "stale_base")
      return author
        ? t("agents.history.staleBy", {
            version: String(latest),
            author: String(author),
          })
        : t("agents.history.stale", { version: String(latest) });
    if (code === "no_change")
      return t("agents.history.noChange", { version: String(latest) });
  }
  return cause instanceof Error ? cause.message : t("agents.common.refused");
}

export const MAX_MESSAGE = 500;

/** Restore an older revision as the next one, with a message of one's own or the default. */
export function RestoreDialog({
  org,
  agent,
  version,
  open,
  onClose,
}: {
  org: string;
  agent: Agent;
  version: number;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = currentVersion(agent) + 1;

  async function restore() {
    setError(null);
    setBusy(true);
    try {
      await api.restoreAgentVersion(org, agent.slug, version, {
        message: message.trim() || null,
        base_version: agent.latest_version,
      });
      await client.invalidateQueries({ queryKey: ["agent", org, agent.slug] });
      await client.invalidateQueries({ queryKey: ["agents", org] });
      onClose();
      router.push(`/agents/${agent.slug}?tab=history`);
    } catch (cause) {
      setError(refusalSentence(cause, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={t("agents.history.restoreAs", { version, next })}
    >
      <form
        className="space-y-4"
        aria-label={t("agents.history.restore")}
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) void restore();
        }}
      >
        <p className="text-sm text-ink-muted">
          {t("agents.history.restoreBody", { version, next })}
        </p>
        <Field
          label={t("agents.history.message")}
          hint={t("agents.history.messageHint", { version })}
        >
          {(props) => (
            <Textarea
              {...props}
              rows={3}
              maxLength={MAX_MESSAGE}
              value={message}
              placeholder={t("agents.history.restoreVersion", { version })}
              onChange={(e) => setMessage(e.target.value)}
            />
          )}
        </Field>
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex gap-2">
          <Button type="submit" tone="primary" disabled={busy}>
            {t("agents.history.restoreAsNext", { next })}
          </Button>
          <Button onClick={onClose} disabled={busy}>
            {t("agents.common.cancel")}
          </Button>
        </div>
      </form>
    </Drawer>
  );
}

/** Two revisions compared, field by field. */
export function CompareView({
  agent,
  from,
  to,
}: {
  agent: Agent;
  from: number;
  to: number;
}) {
  const { t } = useMessages();
  const [older, newer] = from < to ? [from, to] : [to, from];
  const a = versionOf(agent, older);
  const b = versionOf(agent, newer);
  if (!a || !b)
    return (
      <Empty title={t("agents.history.unknown")}>
        {t("agents.history.noSuch", { version: !a ? older : newer })}
      </Empty>
    );
  return (
    <Card
      title={t("agents.history.changesFrom", { older, newer })}
      data-testid="compare"
    >
      <div className="space-y-3">
        <p className="text-xs text-ink-muted">
          {`v${newer}`}
          {b.message ? ` — “${b.message}”` : ""}
          {b.created_by ? ` · ${b.created_by}` : ""}
        </p>
        <ChangeList
          changes={diffSpecs(a.spec, b.spec)}
          empty={t("agents.history.same", { older, newer })}
        />
      </div>
    </Card>
  );
}

export function History({
  org,
  agent,
  compare,
}: {
  org: string;
  agent: Agent;
  compare: [number, number] | null;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const versions = sortedVersions(agent);
  const current = currentVersion(agent);
  const [picked, setPicked] = useState<number[]>([]);
  const [restoring, setRestoring] = useState<number | null>(null);
  const may = canEdit(agent);
  if (versions.length === 0)
    return <Empty>{t("agents.history.noVersion")}</Empty>;
  const toggle = (n: number) =>
    setPicked((now) =>
      now.includes(n) ? now.filter((x) => x !== n) : [...now.slice(-1), n],
    );
  const [low, high] = [...picked].sort((x, y) => x - y);
  const base = `/agents/${agent.slug}?tab=history`;
  return (
    <div className="space-y-4">
      {compare && (
        <CompareView agent={agent} from={compare[0]} to={compare[1]} />
      )}
      <Card
        title={t("agents.history.title")}
        padding="none"
        className="overflow-hidden"
      >
        <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2 text-xs text-ink-muted">
          <span>{t("agents.history.tickTwo")}</span>
          {picked.length === 2 && low !== undefined && high !== undefined && (
            <Button
              size="sm"
              onClick={() => router.push(`${base}&compare=${low}..${high}`)}
            >
              {t("agents.history.compareTwo", { low, high })}
            </Button>
          )}
        </div>
        <ol
          aria-label={t("agents.history.revisions")}
          className="divide-y divide-line"
          data-testid="history"
        >
          {versions.map((v) => {
            const before = previousVersion(agent, v.version);
            return (
              <li
                key={v.version}
                className="space-y-1.5 px-4 py-3 text-sm"
                data-testid={`revision-${v.version}`}
              >
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <label className="inline-flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={picked.includes(v.version)}
                      onChange={() => toggle(v.version)}
                    />
                    <span className="font-mono font-medium">v{v.version}</span>
                    <span className="sr-only">
                      {t("agents.history.compare")}
                    </span>
                  </label>
                  {v.version === current && (
                    <Badge tone="ok">{t("agents.history.current")}</Badge>
                  )}
                  <RevisionChannels channels={v.channels} />
                  {v.restored_from != null && (
                    <Badge tone="accent">
                      {t("agents.history.restoredFrom", {
                        version: v.restored_from,
                      })}
                    </Badge>
                  )}
                  {(v.pinned_by ?? []).length > 0 && (
                    <Badge
                      tone="neutral"
                      title={(v.pinned_by ?? []).join(", ")}
                    >
                      {t("agents.history.pinnedBy", {
                        projects: someOf(v.pinned_by ?? []),
                      })}
                    </Badge>
                  )}
                  <span className="text-xs text-ink-muted">
                    {v.created_by ?? t("agents.history.unknownAuthor")}{" "}
                    {v.created_at ? relative(v.created_at) : ""}
                  </span>
                </div>
                <p className={v.message ? "" : "text-ink-muted"}>
                  {v.message ?? t("agents.history.noMessage")}
                </p>
                <div className="flex flex-wrap items-center gap-3 text-xs">
                  <Link
                    href={`/agents/${agent.slug}?tab=definition&version=${v.version}`}
                    className="underline"
                  >
                    {t("agents.history.read")}
                    <span className="sr-only"> v{v.version}</span>
                  </Link>
                  {before && (
                    <Link
                      href={`${base}&compare=${before.version}..${v.version}`}
                      className="underline"
                    >
                      {t("agents.history.whatChanged")}
                      <span className="sr-only">
                        {t("agents.history.inVersion", { version: v.version })}
                      </span>
                    </Link>
                  )}
                  {v.version !== current && (
                    <Button
                      size="sm"
                      disabled={!may}
                      onClick={() => setRestoring(v.version)}
                    >
                      {t("agents.history.restoreVersion", {
                        version: v.version,
                      })}
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      </Card>
      {!may && (
        <Alert tone="warn">
          <span className="font-medium">
            {t("agents.history.notAvailable")}
          </span>
          {agent.cannot_reason ?? t("agents.common.mayNotChange")}
        </Alert>
      )}
      {restoring !== null && (
        <RestoreDialog
          org={org}
          agent={agent}
          version={restoring}
          open
          onClose={() => setRestoring(null)}
        />
      )}
    </div>
  );
}
