// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, ErrorNote, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  useProjectConfigPatch,
  type ProjectConfigValue,
} from "@/lib/project-config";
import type { Membership } from "@/lib/types";

export type ResponsibleRule = NonNullable<ProjectConfigValue["responsibility"]>;

/** What a project that never chose follows (ADR 0403), and the bounds of the delay. */
export const RULE_DEFAULTS = {
  rule: "tech_lead",
  accept_within_hours: 24,
  standing_acceptance: "maintainers",
} as const;
const ADVANCE = ["none", "mine", "maintainers", "members"] as const;
type Advance = (typeof ADVANCE)[number];
export const HOURS_CEILING = 720;

/** The addresses that may be the tech lead: the project's owners, then the organisation's administrators. */
export function techLeadChoices(members: Membership[], slug: string): string[] {
  const owners = members.filter(
    (m) => m.project_slug === slug && m.role === "project_owner",
  );
  const administrators = members.filter(
    (m) => !m.project_slug && m.role === "org_admin",
  );
  return [
    ...new Set([...owners, ...administrators].map((m) => m.email)),
  ].filter(Boolean) as string[];
}

/** What is written: only what differs from the defaults, and nothing at all when all of it does not. */
export function ruleToStore(
  techLead: string,
  rule: string,
  hours: number,
  advance: Advance = RULE_DEFAULTS.standing_acceptance,
): ResponsibleRule | undefined {
  const stored: ResponsibleRule = {
    ...(techLead ? { tech_lead: techLead } : {}),
    ...(rule === "maintainers_in_turn"
      ? { rule: "maintainers_in_turn" as const }
      : {}),
    ...(hours !== RULE_DEFAULTS.accept_within_hours
      ? { accept_within_hours: hours }
      : {}),
    ...(advance !== RULE_DEFAULTS.standing_acceptance
      ? { standing_acceptance: advance }
      : {}),
  };
  return Object.keys(stored).length > 0 ? stored : undefined;
}

/** Who answers for a work item nobody is named for: the project's tech lead, or its maintainers in turn. */
export function ResponsibleRuleCard({
  slug,
  members,
}: {
  slug: string;
  members: Membership[];
}) {
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  if (!project.data) return null;
  const stored = (project.data.config as ProjectConfigValue).responsibility;
  return (
    <RuleForm
      key={JSON.stringify(stored ?? {})}
      slug={slug}
      stored={stored ?? {}}
      choices={techLeadChoices(members, slug)}
    />
  );
}

function RuleForm({
  slug,
  stored,
  choices,
}: {
  slug: string;
  stored: ResponsibleRule;
  choices: string[];
}) {
  const { t } = useMessages();
  const { patch, pending, message, error } = useProjectConfigPatch(slug);
  const readiness = useQuery({
    queryKey: ["readiness", slug],
    queryFn: () => api.projectReadiness(slug),
  });
  const now = readiness.data?.items.find((i) => i.id === "people-tech-lead");
  const [techLead, setTechLead] = useState(stored.tech_lead ?? "");
  const [rule, setRule] = useState<string>(stored.rule ?? RULE_DEFAULTS.rule);
  const [text, setText] = useState(
    String(stored.accept_within_hours ?? RULE_DEFAULTS.accept_within_hours),
  );
  const [advance, setAdvance] = useState<Advance>(
    stored.standing_acceptance ?? RULE_DEFAULTS.standing_acceptance,
  );
  const hours = Number(text.trim());
  const valid =
    Number.isInteger(hours) && hours >= 1 && hours <= HOURS_CEILING;
  // Someone the settings name stays in the list even when they may no longer be chosen.
  const offered = [...new Set([...choices, ...(techLead ? [techLead] : [])])];
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (valid)
          void patch(
            { responsibility: ruleToStore(techLead, rule, hours, advance) },
            { saved: t("project.people.rule.saved") },
          );
      }}
    >
      <Card title={t("project.people.rule.title")}>
        <div className="space-y-3" data-testid="responsible-rule">
          <p className="text-sm text-ink-muted">
            {t("project.people.rule.lead")}
          </p>
          <Field
            label={t("project.people.rule.techLead")}
            hint={
              now
                ? t("project.people.rule.now", { detail: now.detail })
                : undefined
            }
          >
            {(p) => (
              <Select
                {...p}
                value={techLead}
                data-testid="tech-lead"
                onChange={(e) => setTechLead(e.target.value)}
              >
                <option value="">
                  {t("project.people.rule.techLeadAutomatic")}
                </option>
                {offered.map((email) => (
                  <option key={email} value={email}>
                    {email}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field
            label={t("project.people.rule.rule")}
            hint={t("project.people.rule.ruleHint")}
          >
            {(p) => (
              <Select
                {...p}
                value={rule}
                data-testid="responsible-default"
                onChange={(e) => setRule(e.target.value)}
              >
                <option value="tech_lead">
                  {t("project.people.rule.toTechLead")}
                </option>
                <option value="maintainers_in_turn">
                  {t("project.people.rule.inTurn")}
                </option>
              </Select>
            )}
          </Field>
          <Field
            label={t("project.people.rule.hours")}
            hint={t("project.people.rule.hoursHint")}
            error={
              valid
                ? undefined
                : t("project.people.rule.hoursWrong", { ceiling: HOURS_CEILING })
            }
          >
            {(p) => (
              <Input
                {...p}
                inputMode="numeric"
                value={text}
                data-testid="accept-within-hours"
                onChange={(e) => setText(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("project.people.rule.advance")}
            hint={t("project.people.rule.advanceHint")}
          >
            {(p) => (
              <Select
                {...p}
                value={advance}
                data-testid="standing-acceptance"
                onChange={(e) => setAdvance(e.target.value as Advance)}
              >
                {ADVANCE.map((each) => (
                  <option key={each} value={each}>
                    {t(`project.people.rule.advance.${each}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <div className="flex flex-wrap items-center justify-end gap-3">
            {message && (
              <p className="text-sm text-ok" role="status">
                {message}
              </p>
            )}
            {error && <ErrorNote>{error}</ErrorNote>}
            <Button tone="primary" type="submit" disabled={pending || !valid}>
              {t("project.people.rule.save")}
            </Button>
          </div>
        </div>
      </Card>
    </form>
  );
}
