// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { settingsHref } from "@/components/project-settings/groups";
import { Alert, Badge, Card, Code, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { rich } from "@/components/project/rich";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** `max_concurrent_calls` when the policy does not say (policy.schema.json). */
const DEFAULT_CONCURRENT_CALLS = 4;

/** How the project's card names the organisation's switch (S57-05b). */
const ORG_CHOICE_LABELS: Record<
  "enabled" | "disabled" | "default",
  MessageKey
> = {
  enabled: "project.toolScripts.enabled",
  disabled: "project.toolScripts.disabled",
  default: "project.toolScripts.default",
};

/**
 * Whether this project's agents may call their tools from a script (ADR 0122 §6, S57-10): the
 * organisation's switch (S57-05b), the policy's `tools` section and the organisation's ceiling,
 * read-only. The policy is edited as YAML in the guardrails; a form here would be a second editor of the
 * same document. The organisation's switch is its administrator's, in Administration.
 */
export function ToolScriptsCard({ slug }: { slug: string }) {
  const { org, orgs } = useSession();
  const { t } = useMessages();
  const orgChoice =
    (orgs ?? []).find((o) => o.slug === org)?.tool_scripts ?? null;
  const orgDisabled = orgChoice === "disabled";
  const policy = useQuery({
    queryKey: ["policy", slug],
    queryFn: () => api.policy(slug),
  });
  const ceiling = useQuery({
    queryKey: ["policy-ceiling", org],
    queryFn: () => api.policyCeiling(org),
    retry: false,
  });
  const tools = policy.data?.json?.tools;
  // Absent: the policy says nothing, and an agent whose catalogue entry offers them by default gets them (S57-15).
  const said = tools?.scripts ?? null;
  const scripts = said ?? "off";
  const concurrent = tools?.max_concurrent_calls;
  const roles = Object.entries(tools?.per_role ?? {});
  const forbidden = ceiling.data?.ceiling?.tools?.scripts === "off";
  const clamps = (policy.data?.clamps ?? []).filter((clamp) =>
    clamp.startsWith("tools."),
  );
  return (
    <Card title={t("project.toolScripts.title")}>
      {!policy.data ? (
        <ReadState
          lecture={policy}
          quoi={t("project.toolScripts.readPolicy")}
        />
      ) : (
        <div className="space-y-3 text-sm" data-testid="tool-scripts">
          <p className="text-ink-muted">
            {rich(t("project.toolScripts.intro"), {
              offer: <Code>offer</Code>,
            })}
          </p>
          {orgDisabled && (
            <Alert
              tone="warn"
              title={t("project.toolScripts.orgDisabledTitle")}
            >
              {t("project.toolScripts.orgDisabled")}
            </Alert>
          )}
          {forbidden && (
            <Alert tone="warn" title={t("project.toolScripts.forbiddenTitle")}>
              {t("project.toolScripts.forbidden")}
            </Alert>
          )}
          <dl className="grid grid-cols-[minmax(0,12rem)_minmax(0,1fr)] gap-x-4 gap-y-2">
            <dt className="text-ink-muted">
              {t("project.toolScripts.scripts")}
            </dt>
            <dd data-testid="tool-scripts-value">
              <Badge
                tone={
                  scripts === "offer" && !forbidden && !orgDisabled
                    ? "info"
                    : "neutral"
                }
              >
                {scripts}
              </Badge>
              {(forbidden || orgDisabled) && scripts === "offer" && (
                <span className="ml-2 text-xs text-ink-muted">
                  {t("project.toolScripts.runsGetOff")}
                </span>
              )}
              {said === null && !forbidden && !orgDisabled && (
                <span
                  className="block text-xs text-ink-muted"
                  data-testid="tool-scripts-agent-default"
                >
                  {t("project.toolScripts.notSet")}
                </span>
              )}
            </dd>
            <dt className="text-ink-muted">
              {t("project.toolScripts.organisation")}
            </dt>
            <dd data-testid="tool-scripts-org">
              {t(ORG_CHOICE_LABELS[orgChoice ?? "default"])}
              {orgChoice === null && (
                <span className="block text-xs text-ink-muted">
                  {t("project.toolScripts.operatorChoice")}
                </span>
              )}
            </dd>
            <dt className="text-ink-muted">
              {t("project.toolScripts.callsAtOnce")}
            </dt>
            <dd className="tabular-nums" data-testid="tool-scripts-concurrency">
              {concurrent ?? DEFAULT_CONCURRENT_CALLS}
              {concurrent === undefined && (
                <span className="text-xs text-ink-muted">
                  {t("project.toolScripts.theDefault")}
                </span>
              )}
              <span className="block text-xs text-ink-muted">
                {t("project.toolScripts.callsExplained")}
              </span>
            </dd>
            {roles.length > 0 && (
              <>
                <dt className="text-ink-muted">
                  {t("project.toolScripts.perRole")}
                </dt>
                <dd>
                  <ul
                    className="space-y-0.5 font-mono text-xs"
                    data-testid="tool-scripts-roles"
                  >
                    {roles.map(([role, override]) => (
                      <li key={role}>
                        {role}:{" "}
                        {[
                          override.scripts,
                          override.max_concurrent_calls &&
                            t("project.toolScripts.atOnce", {
                              count: override.max_concurrent_calls,
                            }),
                        ]
                          .filter(Boolean)
                          .join(", ") || t("project.toolScripts.asProject")}
                      </li>
                    ))}
                  </ul>
                </dd>
              </>
            )}
          </dl>
          {clamps.length > 0 && (
            <ul
              className="list-disc pl-5 text-xs"
              data-testid="tool-scripts-clamps"
            >
              {clamps.map((clamp) => (
                <li key={clamp}>{clamp}</li>
              ))}
            </ul>
          )}
          {ceiling.error ? (
            <p className="text-xs text-ink-muted">
              {t("project.toolScripts.ceilingUnread")}
            </p>
          ) : null}
          <p className="text-xs text-ink-muted" data-testid="tool-scripts-edit">
            {forbidden ? (
              <>{t("project.toolScripts.liftBan")}</>
            ) : orgDisabled ? (
              <>{t("project.toolScripts.switchOn")}</>
            ) : (
              <>
                {rich(t("project.toolScripts.setIn"), {
                  scripts: <Code>tools.scripts</Code>,
                  concurrent: <Code>tools.max_concurrent_calls</Code>,
                  perRole: <Code>tools.per_role</Code>,
                  edit: (
                    <Link
                      href={settingsHref(slug, "policy")}
                      className="underline"
                    >
                      {t("project.toolScripts.editPolicy")}
                    </Link>
                  ),
                })}
              </>
            )}{" "}
            {t("project.toolScripts.operatorBrake")}
          </p>
        </div>
      )}
    </Card>
  );
}
