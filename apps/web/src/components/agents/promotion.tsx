// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProjectPicker } from "@/components/pickers/directory";
import { useLiveProjects } from "@/lib/all-projects";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Alert, Button, Card, Field, Select, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { Agent, AgentPromotionRequest } from "@/lib/types";

/**
 * A personal agent's promotion (ADR 0348 §13, S105-18): its owner asks for it to go to the organisation or
 * to a project, and whoever that needs decides (an org_admin; a project_owner for their project). The
 * console never guesses who may: the agent's `can.ask_promotion` and `can.decide_promotion` say it, and
 * the server refuses the rest.
 */

type Target = AgentPromotionRequest["scope"];

/** The requests the caller may read, newest first (the API's order). */
export function usePromotionRequests(org: string, enabled = true) {
  return useQuery({
    queryKey: ["agent-promotions", org],
    queryFn: () => api.agentPromotionRequests(org),
    enabled: enabled && Boolean(org),
  });
}

function failure(cause: unknown, fallback: string): string {
  return cause instanceof Error ? cause.message : fallback;
}

function useTargetLabel() {
  const { t } = useMessages();
  return (request: Pick<AgentPromotionRequest, "scope" | "project">) =>
    request.scope === "project"
      ? t("agents.promotion.toProject", { project: request.project ?? "" })
      : t("agents.promotion.toOrg");
}

/** On a personal agent's page: ask, see what was asked and how it was decided, withdraw, or decide. */
export function PromotionPanel({ org, agent }: { org: string; agent: Agent }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const target = useTargetLabel();
  const requests = usePromotionRequests(org, agent.scope === "personal");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (agent.scope !== "personal") return null;
  const mine = (requests.data?.items ?? []).filter(
    (r) => r.agent === agent.slug,
  );
  const pending = mine.find((r) => r.status === "pending");
  const last = mine[0];
  const canAsk = agent.can?.ask_promotion === true;
  const canDecide = agent.can?.decide_promotion === true;
  if (!canAsk && !canDecide && !last) return null;

  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    setBusy(true);
    try {
      await gesture();
      await client.invalidateQueries({ queryKey: ["agent-promotions", org] });
      await client.invalidateQueries({ queryKey: ["agent", org, agent.slug] });
      await client.invalidateQueries({ queryKey: ["agents", org] });
    } catch (cause) {
      setError(failure(cause, t("agents.common.refusedLower")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div id="agent-promotion" className="scroll-mt-4">
      <Card title={t("agents.promotion.title")}>
        <div className="space-y-3 text-sm" data-testid="promotion-panel">
          <p className="text-xs text-ink-muted">
            {t("agents.promotion.intro")}
          </p>
          {pending && (
            <div className="space-y-2" data-testid="promotion-pending">
              <p>
                {canDecide && pending.owner
                  ? t("agents.promotion.asksFor", {
                      owner: pending.owner,
                      target: target(pending),
                      version: pending.version,
                    })
                  : t("agents.promotion.youAsked", {
                      target: target(pending),
                      version: pending.version,
                    })}
              </p>
              {pending.message && (
                <blockquote className="border-l-2 border-line pl-3 text-ink-muted">
                  {pending.message}
                </blockquote>
              )}
              {canDecide ? (
                <Decision
                  busy={busy}
                  onAccept={() =>
                    void act(() => api.acceptAgentPromotion(org, pending.id))
                  }
                  onRefuse={(reason) =>
                    void act(() =>
                      api.refuseAgentPromotion(org, pending.id, { reason }),
                    )
                  }
                />
              ) : (
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() =>
                    void act(() => api.withdrawAgentPromotion(org, pending.id))
                  }
                >
                  {t("agents.promotion.withdraw")}
                </Button>
              )}
            </div>
          )}
          {!pending && last && last.status !== "accepted" && (
            <p data-testid="promotion-last">
              {last.status === "refused"
                ? t("agents.promotion.refused", {
                    target: target(last),
                    by: last.decided_by ?? "",
                    reason: last.reason ?? "",
                  })
                : t("agents.promotion.withdrawn", { target: target(last) })}
            </p>
          )}
          {!pending && canAsk && (
            <AskForm
              org={org}
              busy={busy}
              onAsk={(body) =>
                void act(() => api.askAgentPromotion(org, agent.slug, body))
              }
            />
          )}
          {error && <Alert tone="danger">{error}</Alert>}
        </div>
      </Card>
    </div>
  );
}

function AskForm({
  org,
  busy,
  onAsk,
}: {
  org: string;
  busy: boolean;
  onAsk: (body: {
    scope: Target;
    project: string | null;
    message: string | null;
  }) => void;
}) {
  const { t } = useMessages();
  const [to, setTo] = useState<Target>("org");
  const [project, setProject] = useState("");
  const [message, setMessage] = useState("");
  const projects = useLiveProjects(org, to === "project");
  const projectSlug = project || (projects.data ?? [])[0]?.slug || "";
  return (
    <form
      className="space-y-3"
      aria-label={t("agents.promotion.ask")}
      onSubmit={(event) => {
        event.preventDefault();
        if (busy) return;
        onAsk({
          scope: to,
          project: to === "project" ? projectSlug : null,
          message: message.trim() || null,
        });
      }}
    >
      <div className="flex flex-wrap items-end gap-2">
        <Field label={t("agents.promotion.where")}>
          {(props) => (
            <Select
              {...props}
              value={to}
              onChange={(e) => setTo(e.target.value as Target)}
            >
              <option value="org">{t("agents.promotion.toOrg")}</option>
              <option value="project">
                {t("agents.promotion.toAProject")}
              </option>
            </Select>
          )}
        </Field>
        {to === "project" && (
          <Field label={t("agents.trial.project")}>
            {(props) => (
              <ProjectPicker
                {...props}
                org={org}
                always
                value={projectSlug}
                onChange={setProject}
              />
            )}
          </Field>
        )}
      </div>
      <Field
        label={t("agents.promotion.message")}
        hint={t("agents.promotion.messageHint")}
      >
        {(props) => (
          <Textarea
            {...props}
            rows={3}
            maxLength={2000}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
          />
        )}
      </Field>
      <Button
        type="submit"
        size="sm"
        tone="primary"
        disabled={busy || (to === "project" && !projectSlug)}
      >
        {t("agents.promotion.ask")}
      </Button>
    </form>
  );
}

function Decision({
  busy,
  onAccept,
  onRefuse,
}: {
  busy: boolean;
  onAccept: () => void;
  onRefuse: (reason: string) => void;
}) {
  const { t } = useMessages();
  const [reason, setReason] = useState("");
  return (
    <div className="space-y-2">
      <p className="text-xs text-ink-muted">
        {t("agents.promotion.decideHint")}
      </p>
      <Field label={t("agents.promotion.reason")}>
        {(props) => (
          <Textarea
            {...props}
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        )}
      </Field>
      <div className="flex gap-2">
        <Button size="sm" tone="primary" disabled={busy} onClick={onAccept}>
          {t("agents.promotion.accept")}
        </Button>
        <Button
          size="sm"
          disabled={busy || !reason.trim()}
          onClick={() => onRefuse(reason.trim())}
        >
          {t("agents.promotion.refuse")}
        </Button>
      </div>
    </div>
  );
}

/** In the registry: the promotions that wait for the caller's decision, each a link to its agent. */
export function PromotionsWaiting({ org }: { org: string }) {
  const { t } = useMessages();
  const { me } = useSession();
  const target = useTargetLabel();
  const requests = usePromotionRequests(org);
  const waiting = (requests.data?.items ?? []).filter(
    (r) => r.status === "pending" && r.owner !== me?.email,
  );
  if (waiting.length === 0) return null;
  return (
    <Alert tone="info">
      <div data-testid="promotions-waiting">
        <p>
          {waiting.length > 1
            ? t("agents.promotion.waitingMany", { count: waiting.length })
            : t("agents.promotion.waitingOne")}
        </p>
        <ul className="mt-1 list-disc pl-5">
          {waiting.map((r) => (
            <li key={r.id}>
              <Link
                href={`/agents/${r.agent}#agent-promotion`}
                className="underline"
              >
                {r.agent_name}
              </Link>{" "}
              {t("agents.promotion.waitingItem", {
                owner: r.owner ?? "",
                target: target(r),
              })}
            </li>
          ))}
        </ul>
      </div>
    </Alert>
  );
}
