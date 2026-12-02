// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useState } from "react";
import { ProjectOperations } from "@/components/project-operations";
import { SettingsSection, useSectionWrites } from "@/components/project-settings/section";
import { RuleBuilder, RuleSentences, type ShownRule, TryCall, useRuleInYaml } from "@/components/permissions-panel";
import { Alert, Button, Disclosure } from "@/components/ui";
import { api } from "@/lib/api";
import type { Effect, PermissionsIn } from "@/lib/permission-rules";
import { useSession } from "@/lib/session";

const YamlEditor = dynamic(() => import("@/components/yaml-editor").then((m) => m.YamlEditor), {
  ssr: false,
  loading: () => <p className="text-sm text-ink-muted">Loading the editor…</p>,
});

/** A sentence about a policy, read from its JSON: what a person looks for before opening the YAML. */
export function policySummary(json: unknown): string {
  const policy = (json ?? {}) as {
    budgets?: Record<string, unknown>;
    delivery?: { release_train?: Record<string, { mode?: string }> } | null;
  };
  const parts: string[] = [];
  const budget = policy.budgets?.per_ticket_usd;
  if (typeof budget === "number") parts.push(`budget $${budget} per ticket`);
  const trains = Object.entries(policy.delivery?.release_train ?? {}).map(([env, value]) => `${env}: ${value?.mode ?? "direct"}`);
  if (trains.length > 0) parts.push(`release ${trains.join(", ")}`);
  return parts.join(" · ") || "defaults of the organisation";
}

const EFFECTS: Effect[] = ["deny", "ask", "allow"];

/** The rules of the organisation's ceiling (locked) and of the project's policy, as the panel shows them. */
export function shownRules(ceiling: PermissionsIn, project: PermissionsIn) {
  const shown: ShownRule[] = [];
  const defaults: Array<{ level: "ceiling" | "project"; value: Effect }> = [];
  for (const [level, block] of [["ceiling", ceiling], ["project", project]] as const) {
    if (!block) continue;
    for (const effect of EFFECTS) for (const rule of block[effect] ?? []) shown.push({ effect, rule, level, locked: level === "ceiling" });
    if (block.default) defaults.push({ level, value: block.default });
  }
  return { shown, defaults };
}

function permissionsSummary(rules: ShownRule[]): string {
  if (rules.length === 0) return "no rule written";
  const n = (e: Effect) => rules.filter((r) => r.effect === e).length;
  return `${n("deny")} never · ${n("ask")} a person decides · ${n("allow")} allowed`;
}

/** What bounds the agents: the policy of the project, and what each connector operation may do. */
export function GuardrailsSection({ slug }: { slug: string }) {
  const { org } = useSession();
  const policy = useQuery({ queryKey: ["policy", slug], queryFn: () => api.policy(slug) });
  const ceiling = useQuery({ queryKey: ["policy-ceiling"], queryFn: () => api.policyCeiling(org) });
  const { faire, notice } = useSectionWrites(slug);
  const { shown, defaults } = shownRules(ceiling.data?.ceiling?.permissions, (policy.data?.json as { permissions?: PermissionsIn } | undefined)?.permissions);
  return (
    <SettingsSection
      id="guardrails"
      title="Guardrails"
      lead="The limits the orchestrator applies to this project's agents, and who must approve what a connector can do."
    >
      {notice}
      {(policy.data?.clamps ?? []).length > 0 && (
        <div className="text-sm" data-testid="policy-clamps">
          <p>The organisation&apos;s ceiling brings this policy down; what runs is clamped:</p>
          <ul className="list-disc pl-5 text-xs">
            {(policy.data?.clamps ?? []).map((clamp) => (
              <li key={clamp}>{clamp}</li>
            ))}
          </ul>
        </div>
      )}
      <Disclosure id="policy" title="Policy" summary={policySummary(policy.data?.json)}>
        <div className="p-4 pt-0">
          <PolicyEditor
            yaml={policy.data?.yaml ?? ""}
            onSave={(yaml) => faire(() => api.putPolicy(slug, yaml), "Policy saved", ["policy"])}
          />
        </div>
      </Disclosure>
      <Disclosure id="permissions" title="Permissions" summary={permissionsSummary(shown)}>
        <div className="space-y-6 p-4 pt-0" data-testid="permissions-panel">
          <RuleSentences rules={shown} defaults={defaults} />
          <div>
            <h4 className="mb-2 text-sm font-semibold">Try a call</h4>
            <p className="mb-2 text-xs text-ink-muted">
              Ask what the rules say of one call, before an agent makes it. Nothing is run.
            </p>
            <TryCall org={org} project={slug} />
          </div>
        </div>
      </Disclosure>
      <ProjectOperations slug={slug} />
    </SettingsSection>
  );
}

function PolicyEditor({ yaml, onSave }: { yaml: string; onSave: (yaml: string) => Promise<void> }) {
  const [texte, setTexte] = useState("");
  const [seeded, setSeeded] = useState<string | null>(null);
  if (yaml && yaml !== seeded) {
    setSeeded(yaml);
    setTexte(yaml);
  }
  const { paste, add } = useRuleInYaml(texte, setTexte);
  return (
    <div className="space-y-2">
      <details className="rounded border border-line p-3" data-testid="rule-builder-box">
        <summary className="cursor-pointer text-sm font-medium">Add a permission rule</summary>
        <div className="mt-3">
          <RuleBuilder onAdd={add} />
          {paste && (
            <Alert tone="warn" title="Paste this under permissions: in the YAML">
              <code data-testid="rule-paste">{paste}</code>
            </Alert>
          )}
        </div>
      </details>
      <YamlEditor label="Policy YAML" value={texte} onChange={setTexte} issues={[]} />
      <div className="flex justify-end">
        <Button tone="primary" onClick={() => void onSave(texte)} disabled={!texte || texte === yaml}>
          Save the policy
        </Button>
      </div>
      <p className="text-xs text-ink-muted">
        Budgets, attempts, scope, sandbox and release trains: the same policy the orchestrator applies. The server
        validates it on save.
      </p>
      {/* `approvals.*` and `review.require_human_for_risk` pass validation but guard nothing
          (ADR 0044): the screen does not list them among what applies, it says where to declare the human. */}
      <p className="text-xs text-ink-muted" data-testid="policy-without-guards">
        <code>approvals</code> and <code>review.require_human_for_risk</code> are accepted but not enforced: no one
        is asked. To make a person approve or review, declare a human transition in the workflow — a human actor, or{" "}
        <code>train.approval</code>. A release train&apos;s departure is approved through <code>delivery.release_train.&lt;env&gt;.approval</code>.
      </p>
    </div>
  );
}
