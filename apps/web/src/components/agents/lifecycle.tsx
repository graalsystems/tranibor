// SPDX-License-Identifier: Apache-2.0
"use client";

import { MemberPicker } from "@/components/pickers/directory";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Badge,
  Button,
  ErrorNote,
  Field,
  type Tone,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Agent, AgentLifecycleResult } from "@/lib/types";
import { english, type Translate } from "./registry";

/**
 * The life of an agent (S32-04): draft → active → deprecated → retired. Apart from its operational
 * status (suspended, revoked): this says what the organisation intends for it. A self-contained
 * panel, so it slots into whichever tab of the agent page holds access and lifecycle.
 */

export type Lifecycle = "draft" | "active" | "deprecated" | "retired";

const TONE: Record<Lifecycle, Tone> = {
  draft: "neutral",
  active: "ok",
  deprecated: "warn",
  retired: "danger",
};

/** The word for a state of the life of an agent. */
const STATE: Record<Lifecycle, MessageKey> = {
  draft: "agents.lifecycle.draft",
  active: "agents.lifecycle.active",
  deprecated: "agents.lifecycle.deprecated",
  retired: "agents.lifecycle.retired",
};
const stateWord = (lifecycle: string, t: Translate): string =>
  lifecycle in STATE ? t(STATE[lifecycle as Lifecycle]) : lifecycle;

/** The moves a person may ask for from a state; `retired` is final. */
export function nextMoves(
  lifecycle: Lifecycle,
): Array<"active" | "deprecated" | "retired"> {
  switch (lifecycle) {
    case "draft":
      return ["active", "retired"];
    case "active":
      return ["deprecated", "retired"];
    case "deprecated":
      return ["active", "retired"];
    default:
      return [];
  }
}

const LIBELLE: Record<
  "active" | "deprecated" | "retired",
  (from: Lifecycle) => MessageKey
> = {
  active: (from) =>
    from === "draft"
      ? "agents.lifecycle.activate"
      : "agents.lifecycle.reactivate",
  deprecated: () => "agents.lifecycle.deprecate",
  retired: () => "agents.lifecycle.retireEllipsis",
};

export function LifecycleBadges({
  agent,
}: {
  agent: Pick<Agent, "lifecycle" | "unused" | "last_run_at">;
}) {
  const { t } = useMessages();
  const lifecycle = (agent.lifecycle ?? "active") as Lifecycle;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {lifecycle !== "active" && (
        <Badge tone={TONE[lifecycle]} data-testid="cycle">
          {stateWord(lifecycle, t)}
        </Badge>
      )}
      {agent.unused && (
        <Badge
          tone="warn"
          data-testid="unused"
          title={
            agent.last_run_at
              ? t("agents.lifecycle.lastRun", {
                  when: relative(agent.last_run_at),
                })
              : t("agents.lifecycle.neverRan")
          }
        >
          {t("agents.lifecycle.unused")}
        </Badge>
      )}
    </span>
  );
}

/** What retiring did, in one sentence. */
export function checklistSentence(
  result: AgentLifecycleResult,
  t: Translate = english,
): string {
  const parts = [
    result.revoked_credentials === 1
      ? t("agents.lifecycle.revokedOne")
      : t("agents.lifecycle.revokedMany", {
          count: result.revoked_credentials ?? 0,
        }),
    (result.unpinned_projects ?? []).length
      ? t("agents.lifecycle.unpinnedFrom", {
          projects: (result.unpinned_projects ?? []).join(", "),
        })
      : t("agents.lifecycle.pinnedByNone"),
    t("agents.lifecycle.newRunsRefused"),
  ];
  if (result.forced)
    parts.push(
      t("agents.lifecycle.forcedPast", {
        items: (result.running_work_items ?? []).join(", "),
      }),
    );
  return t("agents.lifecycle.retiredSentence", { parts: parts.join(", ") });
}

/** `disabled`: the server says the caller may not manage this agent (`can.manage`, ADR 0061). */
export function LifecyclePanel({
  org,
  agent,
  disabled = false,
}: {
  org: string;
  agent: Agent;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const lifecycle = (agent.lifecycle ?? "active") as Lifecycle;
  const [confirming, setConfirming] = useState(false);
  const [inFlight, setInFlight] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [owner, setOwner] = useState("");

  async function refresh() {
    await client.invalidateQueries({ queryKey: ["agent", org, agent.slug] });
    await client.invalidateQueries({ queryKey: ["agents", org] });
  }

  async function move(to: "active" | "deprecated" | "retired", force = false) {
    setError(null);
    setDone(null);
    try {
      const result = await api.changeAgentLifecycle(org, agent.slug, {
        to,
        force,
      });
      setDone(
        to === "retired"
          ? checklistSentence(result, t)
          : t("agents.lifecycle.now", {
              state: stateWord(result.agent.lifecycle ?? to, t),
            }),
      );
      setConfirming(false);
      setInFlight(null);
      await refresh();
    } catch (cause) {
      if (
        to === "retired" &&
        cause instanceof ApiError &&
        cause.status === 409 &&
        /in flight/.test(cause.message)
      ) {
        setInFlight(cause.message);
      } else {
        setError(
          cause instanceof Error
            ? cause.message
            : t("agents.common.refusedLower"),
        );
      }
    }
  }

  async function transfer() {
    setError(null);
    setDone(null);
    try {
      const moved = await api.transferAgentOwnership(org, agent.slug, owner);
      setDone(t("agents.lifecycle.nowOwned", { owner: moved.owner ?? owner }));
      setOwner("");
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    }
  }

  return (
    <div className="space-y-3 text-sm" data-testid="lifecycle">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={TONE[lifecycle]}>{stateWord(lifecycle, t)}</Badge>
        <span className="text-xs text-ink-muted">
          {agent.last_run_at
            ? t("agents.lifecycle.lastRun", {
                when: relative(agent.last_run_at),
              })
            : t("agents.lifecycle.neverRan")}
          {agent.unused ? t("agents.lifecycle.retirementCandidate") : ""}
        </span>
      </div>
      {lifecycle === "deprecated" && (
        <p className="text-xs text-ink-muted">
          {t("agents.lifecycle.deprecatedNote")}
        </p>
      )}
      {lifecycle === "draft" && (
        <p className="text-xs text-ink-muted">
          {t("agents.lifecycle.draftNote")}
        </p>
      )}
      {lifecycle === "retired" ? (
        <p className="text-xs text-ink-muted">
          {agent.retired_at
            ? t("agents.lifecycle.retiredWhen", {
                when: relative(agent.retired_at),
              })
            : t("agents.lifecycle.retiredFinal")}
        </p>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {nextMoves(lifecycle)
            .filter((to) => to !== "retired")
            .map((to) => (
              <Button
                key={to}
                size="sm"
                disabled={disabled}
                onClick={() => void move(to)}
              >
                {t(LIBELLE[to](lifecycle))}
              </Button>
            ))}
          {confirming ? (
            <span className="inline-flex flex-wrap items-center gap-2">
              {t("agents.lifecycle.retireWarning")}
              <Button
                size="sm"
                tone="danger"
                onClick={() => void move("retired")}
              >
                {t("agents.lifecycle.retire")}
              </Button>
              <Button size="sm" onClick={() => setConfirming(false)}>
                {t("agents.common.cancel")}
              </Button>
            </span>
          ) : (
            <Button
              size="sm"
              tone="danger"
              disabled={disabled}
              onClick={() => setConfirming(true)}
            >
              {t(LIBELLE.retired(lifecycle))}
            </Button>
          )}
        </div>
      )}
      {inFlight && (
        <div className="space-y-1" role="alert">
          <p className="text-xs">{inFlight}</p>
          <Button
            size="sm"
            tone="danger"
            onClick={() => void move("retired", true)}
          >
            {t("agents.lifecycle.retireAnyway")}
          </Button>
        </div>
      )}
      {lifecycle !== "retired" && (
        <div className="flex flex-wrap items-end gap-2">
          <Field
            label={t("agents.lifecycle.transferTo")}
            className="min-w-0 flex-1"
          >
            {(props) => (
              <MemberPicker
                {...props}
                org={org}
                by="email"
                free
                placeholder="member@org"
                value={owner}
                onChange={setOwner}
                disabled={disabled}
              />
            )}
          </Field>
          <Button
            size="sm"
            onClick={() => void transfer()}
            disabled={disabled || !owner.includes("@")}
          >
            {t("agents.lifecycle.transfer")}
          </Button>
        </div>
      )}
      {done && <p role="status">{done}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/**
 * Delete an agent that never served (no pin, no run outside its trials, named by no active
 * workflow). The server decides and says why not — retire it instead — so the button is offered to
 * whoever may manage the agent, and a refusal stays on screen with its reasons.
 */
export function DeleteAgent({
  org,
  agent,
  onDeleted,
}: {
  org: string;
  agent: Agent;
  onDeleted: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  if (agent.can?.manage !== true || agent.scope === "platform") return null;
  return (
    <div
      className="flex flex-wrap items-center gap-2 text-sm"
      data-testid="delete-agent"
    >
      <ConfirmedGesture
        tonDuBouton="danger"
        question={t("agents.lifecycle.deleteQuestion", { slug: agent.slug })}
        confirmer={t("agents.lifecycle.deleteConfirm", { slug: agent.slug })}
        action={async () => {
          await api.deleteAgent(org, agent.slug);
          client.removeQueries({ queryKey: ["agent", org, agent.slug] });
          await client.invalidateQueries({ queryKey: ["agents", org] });
          onDeleted();
        }}
      >
        {t("agents.lifecycle.delete")}
      </ConfirmedGesture>
    </div>
  );
}
