// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useState } from "react";
import { ProjectOperations } from "@/components/project-operations";
import {
  SettingsSection,
  useSectionWrites,
} from "@/components/project-settings/section";
import {
  RuleBuilder,
  RuleSentences,
  type ShownRule,
  TryCall,
  useRuleInYaml,
} from "@/components/permissions-panel";
import { Alert, Button, Disclosure } from "@/components/ui";
import { api } from "@/lib/api";
import type { Effect, PermissionsIn } from "@/lib/permission-rules";
import { useSession } from "@/lib/session";
import { rich } from "@/components/project/rich";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

function EditorLoading() {
  const { t } = useMessages();
  return (
    <p className="text-sm text-ink-muted">
      {t("project.guardrails.loadingEditor")}
    </p>
  );
}

const YamlEditor = dynamic(
  () => import("@/components/yaml-editor").then((m) => m.YamlEditor),
  {
    ssr: false,
    loading: () => <EditorLoading />,
  },
);

/** A sentence about a policy, read from its JSON: what a person looks for before opening the YAML. */
export function policySummary(json: unknown, t: Translate = english): string {
  const policy = (json ?? {}) as {
    budgets?: Record<string, unknown>;
    delivery?: { release_train?: Record<string, { mode?: string }> } | null;
  };
  const parts: string[] = [];
  const budget = policy.budgets?.per_ticket_usd;
  if (typeof budget === "number")
    parts.push(t("project.guardrails.budget", { amount: budget }));
  const trains = Object.entries(policy.delivery?.release_train ?? {}).map(
    ([env, value]) => `${env}: ${value?.mode ?? "direct"}`,
  );
  if (trains.length > 0)
    parts.push(t("project.guardrails.release", { trains: trains.join(", ") }));
  return parts.join(" · ") || t("project.guardrails.defaults");
}

const EFFECTS: Effect[] = ["deny", "ask", "allow"];

/** The rules of the organisation's ceiling (locked) and of the project's policy, as the panel shows them. */
export function shownRules(ceiling: PermissionsIn, project: PermissionsIn) {
  const shown: ShownRule[] = [];
  const defaults: Array<{ level: "ceiling" | "project"; value: Effect }> = [];
  for (const [level, block] of [
    ["ceiling", ceiling],
    ["project", project],
  ] as const) {
    if (!block) continue;
    for (const effect of EFFECTS)
      for (const rule of block[effect] ?? [])
        shown.push({ effect, rule, level, locked: level === "ceiling" });
    if (block.default) defaults.push({ level, value: block.default });
  }
  return { shown, defaults };
}

function permissionsSummary(rules: ShownRule[], t: (key: MessageKey, values?: Record<string, string | number>) => string): string {
  if (rules.length === 0) return t("project.guardrails.noRule");
  const n = (e: Effect) => rules.filter((r) => r.effect === e).length;
  return t("project.guardrails.rulesSummary", { deny: n("deny"), ask: n("ask"), allow: n("allow") });
}

/** What bounds the agents: the policy of the project, and what each connector operation may do. */
export function GuardrailsSection({ slug }: { slug: string }) {
  const { org } = useSession();
  const policy = useQuery({
    queryKey: ["policy", slug],
    queryFn: () => api.policy(slug),
  });
  const ceiling = useQuery({
    queryKey: ["policy-ceiling"],
    queryFn: () => api.policyCeiling(org),
  });
  const { faire, notice } = useSectionWrites(slug);
  const { shown, defaults } = shownRules(
    ceiling.data?.ceiling?.permissions,
    (policy.data?.json as { permissions?: PermissionsIn } | undefined)
      ?.permissions,
  );
  const { t } = useMessages();
  return (
    <SettingsSection
      id="guardrails"
      title={t("project.guardrails.title")}
      lead={t("project.guardrails.lead")}
    >
      {notice}
      {(policy.data?.clamps ?? []).length > 0 && (
        <div className="text-sm" data-testid="policy-clamps">
          <p>{t("project.guardrails.clamps")}</p>
          <ul className="list-disc pl-5 text-xs">
            {(policy.data?.clamps ?? []).map((clamp) => (
              <li key={clamp}>{clamp}</li>
            ))}
          </ul>
        </div>
      )}
      <Disclosure
        id="policy"
        title={t("project.guardrails.policy")}
        summary={policySummary(policy.data?.json, t)}
      >
        <div className="p-4 pt-0">
          <PolicyEditor
            yaml={policy.data?.yaml ?? ""}
            onSave={(yaml) =>
              faire(
                () => api.putPolicy(slug, yaml),
                t("project.guardrails.saved"),
                ["policy"],
              )
            }
          />
        </div>
      </Disclosure>
      <Disclosure
        id="permissions"
        title={t("project.guardrails.permissions")}
        summary={permissionsSummary(shown, t)}
      >
        <div className="space-y-6 p-4 pt-0" data-testid="permissions-panel">
          <RuleSentences rules={shown} defaults={defaults} />
          <div>
            <h4 className="mb-2 text-sm font-semibold">
              {t("agents.guardrails.tryCall")}
            </h4>
            <p className="mb-2 text-xs text-ink-muted">
              {t("project.guardrails.tryLead")}
            </p>
            <TryCall org={org} project={slug} />
          </div>
        </div>
      </Disclosure>
      <ProjectOperations slug={slug} />
    </SettingsSection>
  );
}

function PolicyEditor({
  yaml,
  onSave,
}: {
  yaml: string;
  onSave: (yaml: string) => Promise<void>;
}) {
  const { t } = useMessages();
  const [texte, setTexte] = useState("");
  const [seeded, setSeeded] = useState<string | null>(null);
  if (yaml && yaml !== seeded) {
    setSeeded(yaml);
    setTexte(yaml);
  }
  const { paste, add } = useRuleInYaml(texte, setTexte);
  return (
    <div className="space-y-2">
      <details
        className="rounded border border-line p-3"
        data-testid="rule-builder-box"
      >
        <summary className="cursor-pointer text-sm font-medium">
          {t("project.guardrails.addRule")}
        </summary>
        <div className="mt-3">
          <RuleBuilder onAdd={add} />
          {paste && (
            <Alert tone="warn" title={t("project.guardrails.pasteRule")}>
              <code data-testid="rule-paste">{paste}</code>
            </Alert>
          )}
        </div>
      </details>
      <YamlEditor
        label={t("project.guardrails.yamlLabel")}
        value={texte}
        onChange={setTexte}
        issues={[]}
      />
      <div className="flex justify-end">
        <Button
          tone="primary"
          onClick={() => void onSave(texte)}
          disabled={!texte || texte === yaml}
        >
          {t("project.guardrails.save")}
        </Button>
      </div>
      <p className="text-xs text-ink-muted">
        {t("project.guardrails.explained")}
      </p>
      {/* `approvals.*` and `review.require_human_for_risk` pass validation but guard nothing
          (ADR 0044): the screen does not list them among what applies, it says where to declare the human. */}
      <p className="text-xs text-ink-muted" data-testid="policy-without-guards">
        {rich(t("project.guardrails.withoutGuards"), {
          approvals: <code>approvals</code>,
          risk: <code>review.require_human_for_risk</code>,
          train: <code>train.approval</code>,
          release: <code>delivery.release_train.&lt;env&gt;.approval</code>,
        })}
      </p>
    </div>
  );
}
