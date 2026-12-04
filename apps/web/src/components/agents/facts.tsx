// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Badge, type Tone } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Agent } from "@/lib/types";
import { LifecycleBadges } from "./lifecycle";
import { scopeHint, scopeLabel, type AgentScope } from "./registry";

/**
 * The facts of the agent's header (OR-1204-07, owner review of 2026-12-04: "I see 'Internal Common active
 * In production v4' above the tags. These are not editable and I don't know where they come from"). Each
 * chip names what it is (kind, scope, status, lifecycle, version), says in its tooltip where the value comes
 * from, and opens the place where it changes when there is one. Words, never colour alone.
 */

const SCOPE_TONE: Record<AgentScope, Tone> = {
  platform: "accent",
  org: "neutral",
  project: "agent",
  personal: "warn",
};

const KIND: Record<string, { word: MessageKey; hint: MessageKey }> = {
  internal: {
    word: "agents.agentPage.internal",
    hint: "agents.facts.kindInternal",
  },
  external: { word: "agents.page.external", hint: "agents.facts.kindExternal" },
  remote: { word: "agents.page.remote", hint: "agents.facts.kindRemote" },
};

const STATUS: Record<string, MessageKey> = {
  active: "agents.lifecycle.active",
  suspended: "agents.page.suspended",
  revoked: "agents.page.revoked",
};

function Fact({
  label,
  hint,
  href,
  testid,
  children,
}: {
  label: string;
  /** Where the value comes from and where it changes: the tooltip, and read by a screen reader. */
  hint: string;
  href?: string;
  testid: string;
  children: ReactNode;
}) {
  const body = (
    <>
      <span className="text-ink-muted">{label}</span>
      {children}
      <span className="sr-only">. {hint}</span>
    </>
  );
  const classes = "inline-flex items-center gap-1 text-xs";
  return (
    <li title={hint} data-testid={testid}>
      {href ? (
        <Link
          href={href}
          className={`${classes} rounded-pill hover:underline focus-visible:underline`}
        >
          {body}
        </Link>
      ) : (
        <span className={classes}>{body}</span>
      )}
    </li>
  );
}

export function AgentFacts({
  agent,
  pathname,
}: {
  agent: Agent;
  /** The agent page's path, for the links to its tabs. */
  pathname: string;
}) {
  const { t } = useMessages();
  const kind = KIND[agent.kind] ?? KIND.internal!;
  const scope = (agent.scope ?? "org") as AgentScope;
  const scopeMoves =
    agent.can?.manage === true && scope !== "platform"
      ? t("agents.facts.scopeChange")
      : scope === "platform"
        ? t("agents.facts.scopeFork")
        : t("agents.facts.scopeLocked");
  const lifecycleTab = `${pathname}?tab=lifecycle`;
  const lifecycle = agent.lifecycle ?? "active";
  const percent = agent.candidate_percent ?? 0;
  return (
    <ul
      className="flex flex-wrap items-center gap-x-4 gap-y-1.5"
      aria-label={t("agents.facts.label")}
      data-testid="agent-facts"
    >
      <Fact
        label={t("agents.facts.kind")}
        hint={t(kind.hint)}
        testid="fact-kind"
      >
        <Badge tone={agent.kind === "internal" ? "neutral" : "accent"}>
          {t(kind.word)}
        </Badge>
      </Fact>
      <Fact
        label={t("agents.facts.scope")}
        hint={`${scopeHint(scope, t)} ${scopeMoves}`}
        href={
          agent.can?.manage === true && scope !== "platform"
            ? "#agent-scope"
            : undefined
        }
        testid="fact-scope"
      >
        <Badge tone={SCOPE_TONE[scope]} data-testid="scope">
          {scopeLabel(scope, agent.project, t)}
        </Badge>
      </Fact>
      <Fact
        label={t("agents.facts.status")}
        hint={t("agents.facts.statusHint")}
        testid="fact-status"
      >
        <Badge tone={agent.status === "active" ? "ok" : "danger"}>
          {agent.status in STATUS ? t(STATUS[agent.status]!) : agent.status}
        </Badge>
      </Fact>
      {(lifecycle !== "active" || agent.unused) && (
        <Fact
          label={t("agents.facts.lifecycle")}
          hint={t("agents.facts.lifecycleHint")}
          href={lifecycleTab}
          testid="fact-lifecycle"
        >
          <LifecycleBadges agent={agent} />
        </Fact>
      )}
      <Fact
        label={t("agents.facts.version")}
        hint={t("agents.facts.productionHint", {
          version: agent.stable_version ?? agent.latest_version,
          latest: agent.latest_version,
        })}
        href={lifecycleTab}
        testid="fact-production"
      >
        <Badge tone="ok" data-testid="channel-production">
          {agent.stable_version != null
            ? t("agents.channels.production", {
                version: agent.stable_version,
              })
            : t("agents.channels.productionLatest")}
        </Badge>
      </Fact>
      {agent.candidate_version != null && (
        <Fact
          label={t("agents.facts.testing")}
          hint={t("agents.facts.testingHint")}
          href={lifecycleTab}
          testid="fact-testing"
        >
          <Badge tone="agent" data-testid="channel-testing">
            {percent > 0
              ? t("agents.channels.testingShare", {
                  version: agent.candidate_version,
                  percent,
                })
              : t("agents.channels.testing", {
                  version: agent.candidate_version,
                })}
          </Badge>
        </Fact>
      )}
      {agent.pending_release != null && (
        <Fact
          label={t("agents.facts.release")}
          hint={t("agents.facts.pendingHint")}
          href={lifecycleTab}
          testid="fact-pending"
        >
          <Badge tone="warn" data-testid="channel-pending">
            {t("agents.channels.pending")}
          </Badge>
        </Fact>
      )}
    </ul>
  );
}
