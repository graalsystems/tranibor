// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { CopyableValue } from "@/components/admin/copyable-value";
import { SchemaForm, defaultValues, missingFields, type JsonSchema } from "@/components/schema-form";
import { Button, Card, ErrorNote, Input, Select } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { NoticeDestinationTest, NoticeOptions, OrgNoticeRulesPut } from "@/lib/types";

type Connector = NoticeOptions["connectors"][number];
type NoticeEvent = NoticeOptions["events"][number];
type Declared = Required<Pick<OrgNoticeRulesPut, "destinations" | "rules">>;
type Rule = Declared["rules"][number];
type Severity = NonNullable<Rule["min_severity"]>;
/** What is saved: what is absent is left out, never null. */
type Routing = {
  destinations: ({ name: string } & ({ connector: string; target: Record<string, unknown> } | { webhook: string }))[];
  rules: (Omit<Rule, "min_severity"> & { min_severity?: Severity })[];
};

/** The API's rule for a destination's name (`Slug`). */
const NAME = /^[a-z0-9][a-z0-9-]{0,62}$/;
const EVERY = "*";
const FINDING = "finding.recorded";
const SEVERITIES: Record<Severity, MessageKey> = {
  low: "project.notices.severity.low",
  medium: "project.notices.severity.medium",
  high: "project.notices.severity.high",
  critical: "project.notices.severity.critical",
};
/** The platform's own events, in the reader's language; a plugin's keeps the label it declares. */
const EVENTS: Record<string, MessageKey> = {
  "work_item.decision_needed": "project.notices.event.decisionNeeded",
  "work_item.decision_reminder": "project.notices.event.decisionReminder",
  "finding.recorded": "project.notices.event.findingRecorded",
  "finding.false_positives": "project.notices.event.falsePositives",
  "agent.budget": "project.notices.event.agentBudget",
  "assistant.budget": "project.notices.event.assistantBudget",
  "memory.report": "project.notices.event.memoryReport",
  "model.zero_spend": "project.notices.event.modelZeroSpend",
};

/** The choice of a webhook among the connectors, whose names never hold this character. */
const OWN_WEBHOOK = "@webhook";

/** A project's own webhooks: the ones that have their signing key, and how to mint one (ADR 0294 §4). */
export type OwnWebhooks = { signed: string[]; mint: (destination: string) => Promise<string> };

/** What an event is called, from the list the API gives. */
export function useEventLabel(events: NoticeEvent[]) {
  const { t } = useMessages();
  return (name: string) => {
    if (name === EVERY) return t("project.notices.everyEvent");
    const key = EVENTS[name];
    return key ? t(key) : (events.find((e) => e.name === name)?.label ?? name);
  };
}

/** A rule names its destinations by identity while it is edited, so that a name may be retyped freely. */
type DestinationDraft = {
  id: number;
  name: string;
  connector: string;
  target: Record<string, unknown>;
  /** The URL of a webhook of the project's own, in place of a connector; null for a connector. */
  webhook: string | null;
};
type RuleDraft = { id: number; events: string[]; severity: Severity | ""; to: number[] };
type Draft = { destinations: DestinationDraft[]; rules: RuleDraft[]; next: number };

function draftOf(routing: Declared): Draft {
  const destinations = routing.destinations.map((d, id) => ({
    id,
    name: d.name,
    connector: d.connector ?? "",
    target: d.target ?? {},
    webhook: d.webhook ?? null,
  }));
  const base = destinations.length;
  const rules = routing.rules.map((rule, at) => ({
    id: base + at,
    events: rule.events,
    severity: rule.min_severity ?? ("" as const),
    to: destinations.filter((d) => rule.to.includes(d.name)).map((d) => d.id),
  }));
  return { destinations, rules, next: base + rules.length };
}

function routingOf(draft: Draft): Routing {
  return {
    destinations: draft.destinations.map(({ name, connector, target, webhook }) =>
      webhook === null ? { name, connector, target } : { name, webhook: webhook.trim() },
    ),
    rules: draft.rules.map((rule) => ({
      events: rule.events,
      ...(rule.severity ? { min_severity: rule.severity } : {}),
      to: draft.destinations.filter((d) => rule.to.includes(d.id)).map((d) => d.name),
    })),
  };
}

/** `team`, or the first free `team-2`. */
function freeName(taken: string[]): string {
  let name = "team";
  for (let n = 2; taken.includes(name); n += 1) name = `team-${n}`;
  return name;
}

/**
 * The destinations a project or an organisation declares, and the rules that choose between them (ADR 0294 §3).
 * The connectors, their targets and the events are the API's: none is named here. Everything is saved whole.
 */
export function NoticeRoutingEditor({
  initial,
  events,
  connectors,
  noConnector,
  webhooks,
  onSave,
  onTest,
}: {
  initial: Declared;
  events: NoticeEvent[];
  connectors: Connector[];
  /** What to read when nothing can carry a notice here. */
  noConnector: string;
  /** Absent for the organisation, which declares its webhook as a connector. */
  webhooks?: OwnWebhooks;
  /** Throws when the API refuses. */
  onSave: (routing: Routing) => Promise<void>;
  onTest: (destination: string) => Promise<NoticeDestinationTest>;
}) {
  const { t } = useMessages();
  const [saved, setSaved] = useState(() => draftOf(initial));
  const [draft, setDraft] = useState(saved);
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const change = (next: Partial<Draft>) => {
    setDone(false);
    setDraft({ ...draft, ...next });
  };
  const names = draft.destinations.map((d) => d.name);
  const schemaOf = (name: string) =>
    (connectors.find((c) => c.connector === name)?.target_schema ?? {}) as JsonSchema;
  const problemOf = (d: DestinationDraft): MessageKey | null => {
    if (!NAME.test(d.name)) return "project.notices.badName";
    if (names.filter((n) => n === d.name).length > 1) return "project.notices.nameTwice";
    if (d.webhook !== null)
      return /^https:\/\/\S+$/.test(d.webhook.trim()) ? null : "project.notices.webhookUrlMissing";
    if (!d.connector) return "project.notices.chooseConnector";
    return missingFields(schemaOf(d.connector), d.target).length > 0 ? "project.notices.targetMissing" : null;
  };
  const ruleProblem = (rule: RuleDraft): MessageKey | null => {
    if (rule.events.length === 0) return "project.notices.noEvent";
    return rule.to.length === 0 ? "project.notices.noTarget" : null;
  };
  const valid =
    draft.destinations.every((d) => problemOf(d) === null) && draft.rules.every((r) => ruleProblem(r) === null);
  const dirty = JSON.stringify(routingOf(draft)) !== JSON.stringify(routingOf(saved));

  function addDestination() {
    const id = draft.next;
    const ready = connectors.filter((c) => c.ready);
    const only = ready.length === 1 ? ready[0]!.connector : "";
    const added = { id, name: freeName(names), connector: only, target: defaultValues(schemaOf(only)), webhook: null };
    // Without a rule a destination receives nothing: the first one takes every event until somebody narrows it.
    const rules =
      draft.rules.length > 0
        ? draft.rules
        : [{ id: id + 1, events: [EVERY], severity: "" as const, to: [id] }];
    change({ destinations: [...draft.destinations, added], rules, next: id + 2 });
  }
  const removeDestination = (id: number) =>
    change({
      destinations: draft.destinations.filter((d) => d.id !== id),
      // A rule that told this destination alone goes with it.
      rules: draft.rules
        .map((r) => ({ ...r, to: r.to.filter((to) => to !== id) }))
        .filter((r) => r.to.length > 0),
    });

  async function save() {
    setPending(true);
    setError(null);
    try {
      await onSave(routingOf(draft));
      setSaved(draft);
      setDone(true);
    } catch (cause) {
      setError(cause instanceof Error && cause.message ? cause.message : t("project.section.refused"));
    } finally {
      setPending(false);
    }
  }

  return (
    <form
      className="space-y-4"
      data-testid="notice-routing"
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <Card title={t("project.notices.destinations")}>
        <div className="space-y-4 text-sm">
          {connectors.length === 0 && draft.destinations.length === 0 && <p className="text-ink-muted">{noConnector}</p>}
          {connectors.length > 0 && draft.destinations.length === 0 && (
            <p className="text-ink-muted">{t("project.notices.noDestination")}</p>
          )}
          {draft.destinations.map((d) => (
            <DestinationRow
              key={d.id}
              value={d}
              connectors={connectors}
              schema={schemaOf(d.connector)}
              webhooks={webhooks}
              problem={problemOf(d)}
              // A test goes to what is saved: an edited destination is saved first.
              tries={
                JSON.stringify(saved.destinations.find((s) => s.id === d.id)) === JSON.stringify(d)
                  ? () => onTest(d.name)
                  : null
              }
              onChange={(next) =>
                change({ destinations: draft.destinations.map((other) => (other.id === d.id ? next : other)) })
              }
              onRemove={() => removeDestination(d.id)}
            />
          ))}
          {(connectors.length > 0 || webhooks) && (
            <Button type="button" size="sm" onClick={addDestination}>
              {t("project.notices.addDestination")}
            </Button>
          )}
        </div>
      </Card>
      {draft.destinations.length > 0 && (
        <Card title={t("project.notices.rules")}>
          <div className="space-y-4 text-sm">
            <p className="text-ink-muted">{t("project.notices.rulesLead")}</p>
            {draft.rules.map((rule, at) => (
              <RuleRow
                key={rule.id}
                number={at + 1}
                value={rule}
                events={events}
                destinations={draft.destinations}
                problem={ruleProblem(rule)}
                onChange={(next) =>
                  change({ rules: draft.rules.map((other) => (other.id === rule.id ? next : other)) })
                }
                onRemove={() => change({ rules: draft.rules.filter((other) => other.id !== rule.id) })}
              />
            ))}
            {draft.rules.length === 0 && <p>{t("project.notices.noRule")}</p>}
            <Button
              type="button"
              size="sm"
              onClick={() =>
                change({
                  rules: [...draft.rules, { id: draft.next, events: [], severity: "", to: [] }],
                  next: draft.next + 1,
                })
              }
            >
              {t("project.notices.addRule")}
            </Button>
          </div>
        </Card>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      {(dirty || done || draft.destinations.length > 0) && (
        <div className="flex flex-wrap items-center justify-end gap-3">
          {done && (
            <p className="text-sm text-ok" role="status">
              {t("project.notices.saved")}
            </p>
          )}
          <Button tone="primary" type="submit" disabled={pending || !dirty || !valid}>
            {t("project.notices.save")}
          </Button>
        </div>
      )}
    </form>
  );
}

function DestinationRow({
  value,
  connectors,
  schema,
  webhooks,
  problem,
  tries,
  onChange,
  onRemove,
}: {
  value: DestinationDraft;
  connectors: Connector[];
  schema: JsonSchema;
  webhooks?: OwnWebhooks;
  problem: MessageKey | null;
  tries: (() => Promise<NoticeDestinationTest>) | null;
  onChange: (next: DestinationDraft) => void;
  onRemove: () => void;
}) {
  const { t } = useMessages();
  const [trying, setTrying] = useState(false);
  const [tried, setTried] = useState<string | null>(null);
  const known = connectors.find((c) => c.connector === value.connector);

  async function tryIt() {
    setTrying(true);
    setTried(null);
    try {
      const { outcome, detail } = (await tries?.()) ?? { outcome: "failed", detail: "" };
      setTried(
        outcome === "sent" ? t("project.notices.test.sent") : t("project.notices.test.failed", { reason: detail ?? "" }),
      );
    } catch (cause) {
      setTried(t("project.notices.test.failed", { reason: cause instanceof Error ? cause.message : "" }));
    } finally {
      setTrying(false);
    }
  }

  return (
    <fieldset
      className="space-y-3 rounded-control border border-line p-3"
      aria-label={t("project.notices.destinationNamed", { name: value.name })}
      data-testid={`notice-destination-${value.name}`}
    >
      <div className="grid gap-3 md:grid-cols-2">
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">{t("project.notices.name")}</span>
          <Input
            className="w-full"
            value={value.name}
            aria-invalid={!NAME.test(value.name)}
            onChange={(event) => onChange({ ...value, name: event.target.value })}
          />
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">{t("project.notices.connector")}</span>
          <Select
            className="w-full"
            value={value.webhook === null ? value.connector : OWN_WEBHOOK}
            onChange={(event) => {
              const connector = event.target.value;
              if (connector === OWN_WEBHOOK) {
                onChange({ ...value, connector: "", target: {}, webhook: "" });
                return;
              }
              const next = connectors.find((c) => c.connector === connector);
              // Two connectors of one type take the same target: it is kept.
              const target =
                next?.connector_type === known?.connector_type
                  ? value.target
                  : defaultValues((next?.target_schema ?? {}) as JsonSchema);
              onChange({ ...value, connector, target, webhook: null });
            }}
          >
            <option value="">{t("project.notices.choose")}</option>
            {value.connector && !known && (
              <option value={value.connector}>
                {t("project.notices.withdrawn", { name: value.connector })}
              </option>
            )}
            {connectors.map((c) => (
              <option key={c.connector} value={c.connector} disabled={!c.ready}>
                {t(c.ready ? "project.notices.connectorNamed" : "project.notices.connectorNotReady", {
                  label: c.label,
                  name: c.connector,
                })}
              </option>
            ))}
            {webhooks && <option value={OWN_WEBHOOK}>{t("project.notices.ownWebhook")}</option>}
          </Select>
        </label>
      </div>
      {value.webhook !== null && (
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">{t("project.notices.webhookUrl")}</span>
          <Input
            className="w-full"
            type="url"
            value={value.webhook}
            onChange={(event) => onChange({ ...value, webhook: event.target.value })}
          />
          <span className="block text-xs text-ink-muted">{t("project.notices.webhookHint")}</span>
        </label>
      )}
      {value.webhook !== null && webhooks && tries && <SigningKey destination={value.name} webhooks={webhooks} />}
      <SchemaForm schema={schema} value={value.target} onChange={(target) => onChange({ ...value, target })} />
      {known && Object.keys(schema.properties ?? {}).length === 0 && (
        <p className="text-xs text-ink-muted">{t("project.notices.noTargetNeeded")}</p>
      )}
      {value.connector && !known && (
        <p className="text-failed-ink">{t("project.notices.withdrawnWhy")}</p>
      )}
      {problem && <p className="text-xs text-ink-muted">{t(problem)}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          disabled={!tries || !(known || value.webhook !== null) || trying}
          title={tries ? undefined : t("project.notices.saveFirst")}
          onClick={() => void tryIt()}
        >
          {t("project.notices.test")}
        </Button>
        <Button type="button" size="sm" onClick={onRemove}>
          {t("project.notices.remove")}
        </Button>
        {tried && <span role="status">{tried}</span>}
      </div>
    </fieldset>
  );
}

/** The key a project's webhook is signed with: minted here, and shown by that answer alone. */
function SigningKey({ destination, webhooks }: { destination: string; webhooks: OwnWebhooks }) {
  const { t } = useMessages();
  const [minted, setMinted] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const signed = webhooks.signed.includes(destination);

  async function mint() {
    setPending(true);
    setError(null);
    try {
      setMinted(await webhooks.mint(destination));
    } catch (cause) {
      setError(cause instanceof Error && cause.message ? cause.message : t("project.section.refused"));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="space-y-2" data-testid={`notice-key-${destination}`}>
      {!signed && !minted && <p className="text-waiting-ink">{t("project.notices.keyMissing")}</p>}
      {minted && (
        <p role="status">
          {t("project.notices.keyOnce")}{" "}
          <CopyableValue value={minted} label={t("project.notices.key")} />
        </p>
      )}
      <Button type="button" size="sm" disabled={pending} onClick={() => void mint()}>
        {t(signed || minted ? "project.notices.keyReplace" : "project.notices.keyCreate")}
      </Button>
      {signed && !minted && <p className="text-xs text-ink-muted">{t("project.notices.keyReplaceWhy")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

function RuleRow({
  number,
  value,
  events,
  destinations,
  problem,
  onChange,
  onRemove,
}: {
  number: number;
  value: RuleDraft;
  events: NoticeEvent[];
  destinations: DestinationDraft[];
  problem: MessageKey | null;
  onChange: (next: RuleDraft) => void;
  onRemove: () => void;
}) {
  const { t } = useMessages();
  const labelOf = useEventLabel(events);
  const every = value.events.includes(EVERY);
  // A family (`finding.*`), or an event of a plugin that is gone, is written elsewhere: shown, and kept.
  const others = value.events.filter((e) => e !== EVERY && !events.some((known) => known.name === e));
  const takesFindings = value.events.some((e) => e === EVERY || e === FINDING || e === "finding.*");
  const toggled = <T,>(list: T[], item: T) =>
    list.includes(item) ? list.filter((other) => other !== item) : [...list, item];
  const setEvents = (next: string[]) => {
    const findings = next.some((e) => e === EVERY || e === FINDING || e === "finding.*");
    onChange({ ...value, events: next, severity: findings ? value.severity : "" });
  };

  return (
    <fieldset
      className="space-y-3 rounded-control border border-line p-3"
      aria-label={t("project.notices.ruleNumber", { n: number })}
      data-testid={`notice-rule-${number}`}
    >
      <div className="grid gap-4 md:grid-cols-2">
        <div role="group" aria-label={t("project.notices.when")} className="space-y-1">
          <span className="block text-xs text-ink-muted">{t("project.notices.when")}</span>
          <Tick
            checked={every}
            label={labelOf(EVERY)}
            onChange={() => setEvents(every ? [] : [EVERY])}
          />
          {!every &&
            [...events.map((e) => e.name), ...others].map((name) => (
              <Tick
                key={name}
                checked={value.events.includes(name)}
                label={labelOf(name)}
                onChange={() => setEvents(toggled(value.events, name))}
              />
            ))}
        </div>
        <div className="space-y-3">
          <div role="group" aria-label={t("project.notices.tell")} className="space-y-1">
            <span className="block text-xs text-ink-muted">{t("project.notices.tell")}</span>
            {destinations.map((d) => (
              <Tick
                key={d.id}
                checked={value.to.includes(d.id)}
                label={d.name}
                onChange={() => onChange({ ...value, to: toggled(value.to, d.id) })}
              />
            ))}
          </div>
          {takesFindings && events.some((e) => e.name === FINDING) && (
            <label className="block space-y-1">
              <span className="block text-xs text-ink-muted">{t("project.notices.severity")}</span>
              <Select
                value={value.severity}
                onChange={(event) => onChange({ ...value, severity: event.target.value as Severity | "" })}
              >
                <option value="">{t("project.notices.severity.any")}</option>
                {(Object.keys(SEVERITIES) as Severity[]).map((level) => (
                  <option key={level} value={level}>
                    {t(SEVERITIES[level])}
                  </option>
                ))}
              </Select>
            </label>
          )}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" size="sm" onClick={onRemove}>
          {t("project.notices.removeRule")}
        </Button>
        {problem && <span className="text-xs text-ink-muted">{t(problem)}</span>}
      </div>
    </fieldset>
  );
}

function Tick({ checked, label, onChange }: { checked: boolean; label: string; onChange: () => void }) {
  return (
    <label className="flex items-center gap-2">
      <input type="checkbox" checked={checked} onChange={onChange} />
      {label}
    </label>
  );
}
