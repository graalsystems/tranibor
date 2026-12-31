// SPDX-License-Identifier: Apache-2.0
/**
 * The organisation's policy of spaces (ADR 0348 §6) as a form holds it: lists as one entry per line, amounts and
 * durations as text, an empty amount meaning "none". The API replaces the policy whole: the form sends every field.
 */
import type { SpacePolicy } from "./types";

/** The defaults the contract gives a policy nobody set (`SpacePolicy`). */
export const SPACE_POLICY_DEFAULTS: Required<SpacePolicy> = {
  audience_groups: ["@members"],
  month_cap_usd: 50,
  run_cap_usd: null,
  // The default project policy's hosts: a space reaches what any new project reaches.
  network: {
    allow_domains: ["github.com", "pypi.org", "files.pythonhosted.org", "githubusercontent.com", "registry.npmjs.org"],
    deny_domains: [],
  },
  memory_enabled: true,
  personal_runner_allowed: true,
  lent_subscription_allowed: true,
  // Off unless the administrator says so: a space's search refuses an engine that may reuse queries.
  search_query_reuse_allowed: false,
  run_retention_days: 90,
  discussion_retention_days: null,
  frozen_retention_days: 30,
};

export type SpacePolicyForm = {
  audience: string[];
  monthCap: string;
  runCap: string;
  allow: string;
  deny: string;
  memory: boolean;
  runner: boolean;
  lent: boolean;
  searchReuse: boolean;
  runRetention: string;
  discussionRetention: string;
  frozenRetention: string;
};

/** Why a form does not make a policy: the field and what is wrong with it. */
export type SpacePolicyFormError = { field: keyof SpacePolicyForm; problem: "amount" | "days" };

const lines = (list: readonly string[] | undefined) => (list ?? []).join("\n");
const listOf = (text: string) =>
  text
    .split(/[\n,]/)
    .map((entry) => entry.trim())
    .filter(Boolean);
const amountText = (value: number | null | undefined) => (value === null || value === undefined ? "" : String(value));

export function formOf(policy: SpacePolicy): SpacePolicyForm {
  const full = { ...SPACE_POLICY_DEFAULTS, ...policy };
  return {
    audience: [...full.audience_groups],
    monthCap: amountText(full.month_cap_usd),
    runCap: amountText(full.run_cap_usd),
    allow: lines(full.network.allow_domains),
    deny: lines(full.network.deny_domains),
    memory: full.memory_enabled,
    runner: full.personal_runner_allowed,
    lent: full.lent_subscription_allowed,
    searchReuse: full.search_query_reuse_allowed,
    runRetention: String(full.run_retention_days),
    discussionRetention: amountText(full.discussion_retention_days),
    frozenRetention: String(full.frozen_retention_days),
  };
}

/** An amount in USD, or null for none; undefined when the text is not one. */
function amountOf(text: string): number | null | undefined {
  const trimmed = text.trim().replace(",", ".");
  if (!trimmed) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? value : undefined;
}

/** A whole number of days of at least one, or null when `empty` allows none; undefined when the text is not one. */
function daysOf(text: string, empty: boolean): number | null | undefined {
  const trimmed = text.trim();
  if (!trimmed) return empty ? null : undefined;
  const value = Number(trimmed);
  return Number.isInteger(value) && value >= 1 ? value : undefined;
}

export function policyOf(form: SpacePolicyForm): SpacePolicy | SpacePolicyFormError {
  const monthCap = amountOf(form.monthCap);
  if (monthCap === undefined) return { field: "monthCap", problem: "amount" };
  const runCap = amountOf(form.runCap);
  if (runCap === undefined) return { field: "runCap", problem: "amount" };
  const runRetention = daysOf(form.runRetention, false);
  if (runRetention == null) return { field: "runRetention", problem: "days" };
  const discussionRetention = daysOf(form.discussionRetention, true);
  if (discussionRetention === undefined) return { field: "discussionRetention", problem: "days" };
  const frozenRetention = daysOf(form.frozenRetention, false);
  if (frozenRetention == null) return { field: "frozenRetention", problem: "days" };
  return {
    audience_groups: form.audience,
    month_cap_usd: monthCap,
    run_cap_usd: runCap,
    network: { allow_domains: listOf(form.allow), deny_domains: listOf(form.deny) },
    memory_enabled: form.memory,
    personal_runner_allowed: form.runner,
    lent_subscription_allowed: form.lent,
    search_query_reuse_allowed: form.searchReuse,
    run_retention_days: runRetention,
    discussion_retention_days: discussionRetention,
    frozen_retention_days: frozenRetention,
  };
}

export function isFormError(value: SpacePolicy | SpacePolicyFormError): value is SpacePolicyFormError {
  return "problem" in value;
}
