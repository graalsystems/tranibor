// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { ReactNode } from "react";
import { Badge, Card, ReadState } from "@/components/ui";
import { assistantsApi, type Assistant } from "@/lib/assistants-api";
import { orgConnectorHref } from "@/lib/connector-link";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { pluginHref } from "@/lib/plugins";

/** Where each part of an installed assistant is changed (S63-88). */
type Where = "plugin" | "here" | "policy";

const WHERE_LABELS: Record<Where, MessageKey> = {
  plugin: "assistants.madeOf.wherePlugin",
  here: "assistants.madeOf.whereHere",
  policy: "assistants.madeOf.wherePolicy",
};

function Row({
  label,
  where,
  children,
}: {
  label: string;
  where: Where;
  children: ReactNode;
}) {
  const { t } = useMessages();
  return (
    <div className="grid gap-1 border-b border-line py-2 last:border-b-0 md:grid-cols-[10rem_1fr_14rem]">
      <span className="text-sm font-medium">{label}</span>
      <div className="min-w-0 space-y-1 text-sm">{children}</div>
      <span className="text-xs text-ink-muted">
        {where === "policy" ? (
          <Link href="/admin" className="underline">
            {t(WHERE_LABELS[where])}
          </Link>
        ) : (
          t(WHERE_LABELS[where])
        )}
      </span>
    </div>
  );
}

/** A `{key: value}` map of the manifest's policy as `key value` pairs, in the order given. */
function Pairs({
  values,
  unit,
}: {
  values: Record<string, number>;
  unit?: string;
}) {
  const entries = Object.entries(values);
  if (entries.length === 0) return <span className="text-ink-muted">—</span>;
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1">
      {entries.map(([key, value]) => (
        <li key={key}>
          <span className="text-ink-muted">{key.replaceAll("_", " ")}</span>{" "}
          <span className="font-medium">
            {unit}
            {value}
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * What an installed assistant is made of, and where each part is changed (S63-88): the agent the plugin
 * ships (its version and the model resolved where the reader's own conversations run), the plugin, the
 * connectors the needs are bound to, the caps and conversation limits in force, and the guardrails.
 */
export function InstallationMadeOf({
  org,
  slug,
  assistant,
}: {
  org: string;
  slug: string;
  assistant: Assistant;
}) {
  const { t } = useMessages();
  const made = useQuery({
    queryKey: ["installation-made-of", org, slug],
    queryFn: () => assistantsApi.madeOf(org, slug),
  });
  const data = made.data;
  const agent = data?.agent;
  return (
    <Card title={t("assistants.madeOf.title")}>
      <ReadState lecture={made} quoi={t("assistants.madeOf.reading")} />
      {data && (
        <div>
          <Row label={t("assistants.madeOf.agent")} where="plugin">
            {agent ? (
              <>
                <p>
                  <Link
                    href={`/agents/${encodeURIComponent(agent.slug)}`}
                    className="font-medium underline"
                    data-verbatim
                  >
                    {agent.slug}
                  </Link>
                  {agent.version != null && (
                    <span className="text-ink-muted"> v{agent.version}</span>
                  )}
                </p>
                {agent.model && (
                  <p>
                    <span className="text-ink-muted">
                      {t("assistants.madeOf.model")}{" "}
                    </span>
                    <code className="font-mono text-xs">
                      {agent.model.requested}
                    </code>
                    {agent.model.resolved && (
                      <>
                        {" → "}
                        <code className="font-mono text-xs">
                          {agent.model.resolved}
                        </code>
                      </>
                    )}
                  </p>
                )}
                {agent.run_budget_usd != null && (
                  <p>
                    {t("assistants.madeOf.runBudget", {
                      usd: agent.run_budget_usd,
                    })}
                  </p>
                )}
                {agent.refused && (
                  <p className="text-ink-muted">{agent.refused}</p>
                )}
              </>
            ) : (
              <span className="text-ink-muted">—</span>
            )}
          </Row>
          <Row label={t("assistants.madeOf.plugin")} where="plugin">
            <Link
              href={pluginHref(data.plugin)}
              className="underline"
              data-verbatim
            >
              {data.plugin} {data.plugin_version}
            </Link>
          </Row>
          <Row label={t("assistants.madeOf.connectors")} where="here">
            {assistant.bindings.length === 0 ? (
              <span className="text-ink-muted">
                {t("assistants.madeOf.noConnector")}
              </span>
            ) : (
              <ul className="space-y-0.5">
                {assistant.bindings.map((b) => (
                  <li key={b.need}>
                    <span className="text-ink-muted">{b.need} → </span>
                    <Link
                      href={orgConnectorHref(b.connector)}
                      className="underline"
                      data-verbatim
                    >
                      {b.connector}
                    </Link>{" "}
                    <Badge tone="info">
                      {b.identity.replaceAll("_", " ")}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
          </Row>
          <Row label={t("assistants.madeOf.caps")} where="here">
            <Pairs values={data.caps ?? {}} unit="$" />
          </Row>
          <Row label={t("assistants.madeOf.conversation")} where="here">
            <Pairs values={data.conversation ?? {}} />
          </Row>
          <Row label={t("assistants.madeOf.guardrails")} where="policy">
            {data.guardrails ? (
              <ul className="flex flex-wrap gap-x-4 gap-y-1">
                {[
                  ...(data.guardrails.content ?? []),
                  ...(data.guardrails.limits ?? []),
                ].map((s) => (
                  <li key={`${s.name}-${s.level}`}>
                    <span className="text-ink-muted">{s.name}</span>{" "}
                    <span className="font-medium">{s.value}</span>
                    {s.locked && (
                      <span className="text-xs text-ink-muted">
                        {" "}
                        ({t("assistants.madeOf.locked")})
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-ink-muted">
                {t("assistants.madeOf.noSpace")}
              </span>
            )}
          </Row>
          {data.space && (
            <p className="pt-2 text-xs text-ink-muted">
              {t("assistants.madeOf.readIn")}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
