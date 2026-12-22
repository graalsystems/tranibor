// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  GUARDRAIL_ROW,
  GuardrailHead,
  LevelBadge,
  RuleSentences,
  type ShownRule,
} from "@/components/permissions-panel";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { Effect, Level } from "@/lib/permission-rules";
import type { AgentSpec } from "@/lib/types";

/**
 * The guardrails a version carries itself, read from its spec alone (owner review of 2026-12-05: "the agent
 * has guardrails by default, and a project's add to them"). They hold in every project: its permission rules
 * (`spec.permissions`), its content floors (`spec.content`, ADR 0257 §7) and its network (`spec.network`,
 * ADR 0070). The organisation and the project only add to them, the strictest wins; that resolution is the
 * API's (`GET /agents/{slug}/access`), shown under these on the Guardrails tab.
 */

const EFFECTS: Effect[] = ["deny", "ask", "allow"];

export const CONTENT_NAME: Record<string, MessageKey> = {
  injection: "agents.guardrails.content.injection",
  secrets: "agents.guardrails.content.secrets",
  pii: "agents.guardrails.content.pii",
  moderation: "agents.guardrails.content.moderation",
  denied_topics: "agents.guardrails.content.deniedTopics",
  grounding: "agents.guardrails.content.grounding",
};

export type OwnGuardrails = {
  rules: ShownRule[];
  /** The version's `default` when it is not `allow` ("no opinion"). */
  fallback: Effect | null;
  /** Each content check the version switches on, as the API says it (`mode (detail)`). */
  content: Array<{ name: string; value: string }>;
  /** `null`: the project's list; `[]`: no internet; otherwise only these hosts. */
  hosts: string[] | null;
};

/** A content block in one short phrase, as `services/guardrails.py::_guard` says it; null while it is off. */
function said(value: unknown): string | null {
  if (value == null || value === false || value === "off") return null;
  if (typeof value === "string") return value;
  if (typeof value !== "object") return String(value);
  const block = value as Record<string, unknown>;
  const mode = block.mode;
  if (mode == null || mode === false || mode === "off") return null;
  const detail = [block.types, block.categories, block.topics].find(
    (list): list is string[] => Array.isArray(list) && list.length > 0,
  );
  return detail ? `${String(mode)} (${detail.join(", ")})` : String(mode);
}

export function ownGuardrails(spec: AgentSpec): OwnGuardrails {
  const permissions = spec.permissions ?? {};
  const rules: ShownRule[] = EFFECTS.flatMap((effect) =>
    (permissions[effect] ?? []).map((rule) => ({
      effect,
      rule,
      level: "agent" as const,
    })),
  );
  const fallback =
    permissions.default && permissions.default !== "allow"
      ? permissions.default
      : null;
  const content = Object.entries(spec.content ?? {}).flatMap(
    ([name, value]) => {
      const phrase = said(value);
      return phrase == null ? [] : [{ name, value: phrase }];
    },
  );
  const domains = spec.network?.domains;
  return {
    rules,
    fallback,
    content,
    hosts: domains == null ? null : domains.map(String),
  };
}

export const writesNone = (own: OwnGuardrails) =>
  own.rules.length === 0 &&
  own.fallback == null &&
  own.content.length === 0 &&
  own.hosts == null;

/** What a content check does, in words; another mode shows as the API sends it. */
const MODE: Record<string, MessageKey> = {
  block: "agents.guardrails.mode.block",
  mask: "agents.guardrails.mode.mask",
  warn: "agents.guardrails.mode.warn",
  ignore: "agents.guardrails.mode.ignore",
  off: "agents.guardrails.mode.off",
};

const LIMIT_CALLS = "tool calls per run";
const LIMIT_TICKET = /^budget per ticket \(size (\w+)\)$/;

/** A content check's or a limit's name and value in the reader's language, from what the API writes in English. */
function inWords(
  kind: "content" | "limits",
  row: { name: string; value: string },
  t: ReturnType<typeof useMessages>["t"],
): { name: string; value: string } {
  if (kind === "limits") {
    const size = LIMIT_TICKET.exec(row.name)?.[1];
    return {
      name:
        row.name === LIMIT_CALLS
          ? t("agents.guardrails.limit.calls")
          : size
            ? t("agents.guardrails.limit.ticket", { size })
            : row.name,
      value:
        row.value === "no limit"
          ? t("agents.guardrails.limit.none")
          : row.value,
    };
  }
  // `mask (email, phone)`: the mode, then what it looks for.
  const [mode = "", ...detail] = row.value.split(" ");
  return {
    name: row.name in CONTENT_NAME ? t(CONTENT_NAME[row.name]!) : row.name,
    value: [mode in MODE ? t(MODE[mode]!) : mode, ...detail].join(" "),
  };
}

/** The content checks or the limits, in the same three columns as the rules. */
export function GuardrailSettings({
  kind,
  rows,
  testid,
}: {
  kind: "content" | "limits";
  rows: Array<{
    name: string;
    value: string;
    level: Level | "platform";
    locked?: boolean;
  }>;
  testid: string;
}) {
  const { t } = useMessages();
  if (rows.length === 0) return null;
  return (
    <section data-testid={testid}>
      <GuardrailHead>
        <h3 className="text-sm font-semibold">
          {t(
            kind === "content"
              ? "agents.guardrails.contentChecks"
              : "agents.guardrails.limits",
          )}
        </h3>
      </GuardrailHead>
      <ul className="divide-y divide-line">
        {rows.map((row) => {
          const { name, value } = inWords(kind, row, t);
          return (
            <li key={`${row.name}:${row.level}`} className={GUARDRAIL_ROW}>
              <span className="font-medium">{name}</span>
              <span>{value}</span>
              <span>
                <LevelBadge level={row.level} locked={row.locked} />
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** The version's own guardrails in full: the Guardrails tab, above what a project adds. */
export function AgentOwnGuardrails({ spec }: { spec: AgentSpec }) {
  const { t } = useMessages();
  const own = ownGuardrails(spec);
  if (writesNone(own))
    return (
      <p className="text-sm text-ink-muted" data-testid="own-guardrails-none">
        {t("agents.guardrails.own.none")}
      </p>
    );
  return (
    <div className="space-y-6" data-testid="own-guardrails">
      {(own.rules.length > 0 || own.fallback) && (
        <section className="space-y-3">
          <h3 className="text-sm font-semibold">
            {t("agents.guardrails.rules")}
          </h3>
          <RuleSentences
            rules={own.rules}
            defaults={
              own.fallback ? [{ level: "agent", value: own.fallback }] : []
            }
          />
        </section>
      )}
      <GuardrailSettings
        kind="content"
        testid="own-guardrails-content"
        rows={own.content.map((row) => ({ ...row, level: "agent" as const }))}
      />
      {own.hosts != null && (
        <section className="space-y-1.5" data-testid="own-guardrails-network">
          <p className="text-sm">
            {own.hosts.length === 0
              ? t("agents.guardrails.own.noInternet")
              : t("agents.guardrails.own.onlyHosts", {
                  hosts: own.hosts.join(", "),
                })}
          </p>
        </section>
      )}
    </div>
  );
}
