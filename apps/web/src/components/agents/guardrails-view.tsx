// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ReactNode } from "react";
import {
  LevelBadge,
  RuleSentences,
  type ShownRule,
  TryCall,
} from "@/components/permissions-panel";
import { settingsHref } from "@/components/project-settings/groups";
import {
  Card,
  Empty,
  ErrorNote,
  Field,
  LEGENDE,
  ReadState,
  Select,
} from "@/components/ui";
import { canEdit, currentVersion, versionOf } from "@/lib/agent-versions";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Agent, AgentAccess, AgentGuardrails } from "@/lib/types";
import { AgentOwnGuardrails } from "./own-guardrails";

/**
 * The agent's Guardrails tab (OR-1204-01, owner review of 2026-12-04: "where are the guardrails?"). They
 * exist (ADR 0084, ADR 0257) and are resolved per version and per project by `GET /agents/{slug}/access`;
 * until now they sat, untitled in the reader's language, at the foot of the Access tab. Here they are
 * said once: the rules as sentences, the content checks, the limits, each with the level that wrote it,
 * and where each level is changed. Nothing here decides: the API's `decide` does.
 */

/** A content check's name in words; another name shows as the API sends it. */
const CONTENT: Record<string, MessageKey> = {
  injection: "agents.guardrails.content.injection",
  secrets: "agents.guardrails.content.secrets",
  pii: "agents.guardrails.content.pii",
  moderation: "agents.guardrails.content.moderation",
  denied_topics: "agents.guardrails.content.deniedTopics",
  grounding: "agents.guardrails.content.grounding",
};

/** The rules, the content checks and the limits of one resolved access, with the tester. */
export function GuardrailsCard({
  guardrails,
  access,
  org,
  addedOnly = false,
}: {
  guardrails: AgentGuardrails;
  access: AgentAccess;
  org?: string;
  /** Leave out the version's own (level `agent`): the tab shows them above, project-independent. */
  addedOnly?: boolean;
}) {
  const { t } = useMessages();
  const kept = <T extends { level: string }>(rows: T[] | undefined) =>
    (rows ?? []).filter((r) => !addedOnly || r.level !== "agent");
  const rules: ShownRule[] = kept(guardrails.rules).map((r) => ({
    effect: r.effect,
    rule: r.rule,
    level: r.level,
    locked: r.locked,
    legacy: r.source === "legacy",
  }));
  const defaults = kept(guardrails.defaults)
    .filter((d) => d.level !== "platform")
    .map((d) => ({
      level: d.level as "ceiling" | "project" | "agent",
      value: d.value as "deny" | "ask" | "allow",
    }));
  return (
    <div className="space-y-4" data-testid="access-guardrails">
      <section className="space-y-1.5">
        <h3 className={LEGENDE}>{t("agents.guardrails.rules")}</h3>
        <RuleSentences rules={rules} defaults={defaults} />
      </section>
      {[
        {
          title: t("agents.guardrails.contentChecks"),
          rows: kept(guardrails.content),
          testid: "guardrails-content",
          named: true,
        },
        {
          title: t("agents.guardrails.limits"),
          rows: kept(guardrails.limits),
          testid: "guardrails-limits",
          named: false,
        },
      ].map(({ title, rows, testid, named }) =>
        rows.length === 0 ? null : (
          <section key={testid} data-testid={testid} className="space-y-1.5">
            <h3 className={LEGENDE}>{title}</h3>
            <ul className="space-y-1 text-sm">
              {rows.map((row) => (
                <li
                  key={row.name}
                  className="flex flex-wrap items-baseline gap-x-2"
                >
                  <span>
                    {named && row.name in CONTENT
                      ? t(CONTENT[row.name]!)
                      : row.name}
                  </span>
                  <span className="font-mono text-xs">{row.value}</span>
                  <LevelBadge level={row.level} locked={row.locked} />
                </li>
              ))}
            </ul>
          </section>
        ),
      )}
      {org && (
        <section className="space-y-1.5">
          <h3 className={LEGENDE}>{t("agents.guardrails.tryCall")}</h3>
          <TryCall
            org={org}
            project={access.project}
            agent={access.agent}
            version={access.version}
          />
        </section>
      )}
    </div>
  );
}

function Where({
  title,
  body,
  links,
  testid,
}: {
  title: string;
  body: string;
  links: ReactNode;
  testid: string;
}) {
  return (
    <li className="space-y-0.5" data-testid={testid}>
      <p className="text-sm font-medium">{title}</p>
      <p className="text-sm text-ink-muted">{body}</p>
      <p className="flex flex-wrap gap-x-3 text-sm">{links}</p>
    </li>
  );
}

/** The tab: pick a project (`?project=`, else the first one), read its guardrails, then where each level changes. */
export function AgentGuardrailsTab({
  org,
  agent,
  project,
  version,
}: {
  org: string;
  agent: Agent;
  project: string | null;
  version?: number;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const pathname = usePathname();
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const slugs = (projects.data?.items ?? []).map((p) => p.slug);
  const chosen =
    project && slugs.includes(project) ? project : (slugs[0] ?? null);
  // The same request, and the same cache, as the Access tab.
  const access = useQuery({
    queryKey: ["agent-access", org, agent.slug, chosen, version ?? null],
    queryFn: () => api.agentAccess(org, agent.slug, chosen!, version),
    enabled: chosen != null,
    retry: false,
  });
  function choose(next: string) {
    const query = new URLSearchParams({ tab: "guardrails", project: next });
    if (version != null) query.set("version", String(version));
    router.replace(`${pathname}?${query}`);
  }
  const link = (href: string, label: string) => (
    <Link key={href} href={href} className="underline">
      {label}
    </Link>
  );
  const here = `/agents/${encodeURIComponent(agent.slug)}`;
  const shown = version ?? currentVersion(agent);
  const spec = versionOf(agent, shown)?.spec;
  return (
    <div className="space-y-4" data-testid="agent-guardrails">
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("agents.guardrails.lead")}
      </p>
      {spec && (
        <Card title={t("agents.guardrails.own.title", { version: shown })}>
          <div className="space-y-3">
            <p className="max-w-3xl text-sm text-ink-muted">
              {t("agents.guardrails.own.lead")}
            </p>
            <AgentOwnGuardrails spec={spec} />
          </div>
        </Card>
      )}
      <Card title={t("agents.guardrails.added.title")}>
        <div className="space-y-4">
          <Field
            label={t("agents.trial.project")}
            hint={t("agents.guardrails.projectHint")}
          >
            {(props) => (
              <Select
                {...props}
                value={chosen ?? ""}
                disabled={slugs.length === 0}
                onChange={(e) => choose(e.target.value)}
              >
                {slugs.length === 0 && <option value="">—</option>}
                {(projects.data?.items ?? []).map((p) => (
                  <option key={p.slug} value={p.slug}>
                    {p.name ? `${p.name} (${p.slug})` : p.slug}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          {projects.error ? (
            <ErrorNote>{String(projects.error)}</ErrorNote>
          ) : projects.data && chosen == null ? (
            <Empty>{t("agents.access.noProject")}</Empty>
          ) : (
            <>
              <ReadState
                lecture={access}
                quoi={t("agents.guardrails.reading")}
              />
              {access.data &&
                (access.data.guardrails ? (
                  <GuardrailsCard
                    guardrails={access.data.guardrails}
                    access={access.data}
                    org={org}
                    addedOnly
                  />
                ) : (
                  <p className="text-sm text-ink-muted">
                    {t("agents.guardrails.notSent")}
                  </p>
                ))}
            </>
          )}
        </div>
      </Card>
      <Card title={t("agents.guardrails.whereTitle")}>
        <ul className="space-y-4" data-testid="guardrails-where">
          <Where
            testid="where-ceiling"
            title={t("agents.guardrails.where.ceiling")}
            body={t("agents.guardrails.where.ceilingBody")}
            links={link(
              "/admin#policy-ceiling",
              t("agents.guardrails.where.ceilingLink"),
            )}
          />
          {chosen && (
            <Where
              testid="where-project"
              title={t("agents.guardrails.where.project", { project: chosen })}
              body={t("agents.guardrails.where.projectBody")}
              links={[
                link(
                  settingsHref(chosen, "guardrails"),
                  t("agents.guardrails.where.projectLink"),
                ),
                link(
                  settingsHref(chosen, "network"),
                  t("agents.guardrails.where.networkLink"),
                ),
              ]}
            />
          )}
          <Where
            testid="where-agent"
            title={t("agents.guardrails.where.agent")}
            body={t("agents.guardrails.where.agentBody")}
            links={[
              link(
                canEdit(agent)
                  ? `${here}?tab=definition&edit=1`
                  : `${here}?tab=definition`,
                t("agents.guardrails.where.agentLink"),
              ),
              link(
                chosen
                  ? `${here}?tab=access&project=${encodeURIComponent(chosen)}`
                  : `${here}?tab=access`,
                t("agents.guardrails.where.accessLink"),
              ),
            ]}
          />
          <Where
            testid="where-network"
            title={t("agents.guardrails.where.egress")}
            body={t("agents.guardrails.where.egressBody")}
            links={link(
              "/admin/egress",
              t("agents.guardrails.where.egressLink"),
            )}
          />
        </ul>
      </Card>
    </div>
  );
}
