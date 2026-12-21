// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Alert, Badge, Button, Card, Empty, Field, Input, Lead, ReadState, Select, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { EventRule, EventRuleCreate } from "@/lib/types";

type Action = EventRule["action"];

const ACTIONS: { value: Action; label: MessageKey }[] = [
  { value: "notify", label: "shell.eventRules.actionNotify" },
  { value: "propose", label: "shell.eventRules.actionPropose" },
  { value: "task", label: "shell.eventRules.actionTask" },
  { value: "start", label: "shell.eventRules.actionStart" },
];

/** What an event from someone else may do: notify, or propose. `task` and `start` follow the person's own gesture only. */
export function mayAnswerAnyone(action: Action): boolean {
  return action === "notify" || action === "propose";
}

/** The fields a rule's `target` takes, per action (the contract's `EventRuleCreate.target`). */
const TARGET_FIELDS: Record<Action, { key: string; label: MessageKey }[]> = {
  notify: [],
  propose: [
    { key: "project", label: "shell.eventRules.project" },
    { key: "workflow", label: "shell.eventRules.workflow" },
  ],
  task: [
    { key: "installation", label: "shell.eventRules.installation" },
    { key: "task", label: "shell.eventRules.task" },
  ],
  start: [{ key: "workflow", label: "shell.eventRules.workflow" }],
};

/** `name=/pointer` per line, into the `fields` a `propose` rule takes from the event; null when a line is not one. */
export function parseFields(text: string): Record<string, string> | null {
  const fields: Record<string, string> = {};
  for (const line of text.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const at = line.indexOf("=");
    const name = line.slice(0, at).trim();
    const pointer = line.slice(at + 1).trim();
    if (at < 1 || !name || !pointer.startsWith("/")) return null;
    fields[name] = pointer;
  }
  return fields;
}

const messageOf = (cause: unknown, fallback: string) => (cause instanceof Error ? cause.message : fallback);

/**
 * My event rules (S89-66, ADR 0273 §9), in the order they are tried, a page to write one, and the proposals my
 * `propose` rules filed (S89-67, §11), which only this session confirms or refuses. The form never offers a `task`
 * or a `start` rule for events from anyone; the API refuses it with a 422 all the same.
 */
export function EventRules() {
  const { t } = useMessages();
  return (
    <div className="space-y-6">
      <Lead>{t("shell.eventRules.lead")}</Lead>
      <p className="text-sm text-ink-muted">
        {t("shell.eventRules.accounts")}{" "}
        <Link href="/account#linked-accounts">{t("shell.eventRules.accountsLink")}</Link>
      </p>
      <Rules />
      <Proposals />
    </div>
  );
}

/** The page that writes a rule (ADR 0265 §4). */
export const NEW_EVENT_RULE_HREF = "/me/event-rules/new";

/**
 * My rules (OR-1204A-me-event-rules, ADR 0265), one row per rule in the order they are tried — its name, what it
 * does, whose events it answers, what they must contain, its hourly limit, whether it is on — searchable,
 * sortable, in pages. The ticked rules are deleted after a confirmation; writing one opens its own page. A rule
 * has no page of its own (the API offers no rule to read or change one): a row opens nothing.
 */
function Rules() {
  const { t } = useMessages();
  const { org } = useSession();
  const queryClient = useQueryClient();
  const rules = useQuery({ queryKey: ["my-event-rules", org], queryFn: () => api.myEventRules(org) });
  const items = rules.data?.items ?? [];
  const actionLabel = (rule: EventRule) => t(ACTIONS.find((a) => a.value === rule.action)!.label);
  const fromLabel = (rule: EventRule) =>
    t(rule.from === "me" ? "shell.eventRules.fromMe" : "shell.eventRules.fromAnyone");
  const columns: DataColumn<EventRule>[] = [
    {
      key: "order",
      header: t("shell.eventRules.col.order"),
      align: "right",
      cell: (rule) => <span className="tabular-nums">{rule.position + 1}</span>,
      sortValue: (rule) => rule.position,
    },
    {
      key: "name",
      header: t("shell.eventRules.name"),
      cell: (rule) => (
        <span data-testid={`event-rule-${rule.id}`} data-verbatim>
          {rule.name}
        </span>
      ),
      sortValue: (rule) => rule.name,
    },
    { key: "action", header: t("shell.eventRules.action"), cell: actionLabel, sortValue: actionLabel },
    { key: "from", header: t("shell.eventRules.from"), cell: fromLabel, sortValue: fromLabel },
    {
      key: "contains",
      header: t("shell.eventRules.contains"),
      cell: (rule) => (rule.contains ? <span data-verbatim>{rule.contains}</span> : <span className="text-ink-muted">—</span>),
      sortValue: (rule) => rule.contains,
    },
    {
      key: "limit",
      header: t("shell.eventRules.limit"),
      align: "right",
      cell: (rule) => rule.limit_per_hour,
      sortValue: (rule) => rule.limit_per_hour,
    },
    {
      key: "state",
      header: t("shell.eventRules.col.state"),
      cell: (rule) =>
        rule.enabled === false ? (
          <Badge tone="neutral">{t("shell.eventRules.disabled")}</Badge>
        ) : (
          <Badge tone="ok" variant="soft">
            {t("shell.eventRules.enabled")}
          </Badge>
        ),
      sortValue: (rule) => (rule.enabled === false ? 0 : 1),
    },
  ];
  return (
    <div className="space-y-4">
      {!rules.data ? (
        <ReadState lecture={rules} quoi={t("shell.eventRules.reading")} />
      ) : (
        <DataTable
          rows={items}
          columns={columns}
          rowKey={(rule) => rule.id}
          searchText={(rule) =>
            [rule.name, actionLabel(rule), fromLabel(rule), rule.contains, ...(rule.connectors ?? [])]
              .filter(Boolean)
              .join(" ")
          }
          searchPlaceholder={t("shell.eventRules.search")}
          bulkActions={[
            {
              key: "delete",
              label: t("shell.eventRules.delete"),
              tone: "danger",
              confirm: (rows) =>
                t("shell.eventRules.deleteQuestion", {
                  n: rows.length,
                  names: rows.map((rule) => rule.name).join(", "),
                }),
              run: async (rows) => {
                try {
                  for (const rule of rows) {
                    try {
                      await api.deleteMyEventRule(rule.id);
                    } catch (cause) {
                      throw new Error(messageOf(cause, t("shell.eventRules.notWritten")));
                    }
                  }
                } finally {
                  await queryClient.invalidateQueries({ queryKey: ["my-event-rules"] });
                }
              },
            },
          ]}
          createHref={NEW_EVENT_RULE_HREF}
          createLabel={t("shell.eventRules.add")}
          empty={t("shell.eventRules.empty")}
          caption={t("shell.eventRules.title")}
          initialSort={{ key: "order", direction: "asc" }}
        />
      )}
    </div>
  );
}

/**
 * Write a rule (ADR 0265 §4): the creation page of the rules' list. Once written, the page goes back to the list,
 * where the rule takes its place in the order.
 */
export function NewEventRule() {
  const { t } = useMessages();
  const { org } = useSession();
  return (
    <div className="space-y-4">
      <RuleForm org={org} />
      <p className="text-sm">
        <Link href="/me/event-rules">{t("shell.eventRules.back")}</Link>
      </p>
    </div>
  );
}

function RuleForm({ org }: { org: string }) {
  const { t } = useMessages();
  const queryClient = useQueryClient();
  const router = useRouter();
  const [name, setName] = useState("");
  const [action, setAction] = useState<Action>("notify");
  const [from, setFrom] = useState<"me" | "anyone">("me");
  const [contains, setContains] = useState("");
  const [limit, setLimit] = useState("10");
  const [target, setTarget] = useState<Record<string, string>>({});
  const [fieldsText, setFieldsText] = useState("");
  const [error, setError] = useState<string | null>(null);

  function chooseAction(next: Action) {
    setAction(next);
    setTarget({});
    setFieldsText("");
    // What someone else wrote cannot start work in my name: the choice goes back to my own events.
    if (!mayAnswerAnyone(next)) setFrom("me");
  }

  function chooseFrom(next: "me" | "anyone") {
    if (next === "anyone" && !mayAnswerAnyone(action)) return;
    setFrom(next);
  }

  async function submit() {
    setError(null);
    const given = Object.fromEntries(
      TARGET_FIELDS[action].flatMap(({ key }) => (target[key]?.trim() ? [[key, target[key]!.trim()]] : [])),
    );
    const fields = action === "propose" ? parseFields(fieldsText) : {};
    if (fields === null) {
      setError(t("shell.eventRules.fieldsInvalid"));
      return;
    }
    const written = { ...given, ...(Object.keys(fields).length ? { fields } : {}) };
    const body: EventRuleCreate = {
      org,
      name: name.trim(),
      action,
      from,
      limit_per_hour: Number(limit) || 10,
      ...(contains.trim() ? { contains: contains.trim() } : {}),
      ...(Object.keys(written).length ? { target: written } : {}),
    };
    try {
      await api.createMyEventRule(body);
      setName("");
      setContains("");
      setTarget({});
      setFieldsText("");
      await queryClient.invalidateQueries({ queryKey: ["my-event-rules"] });
      router.push("/me/event-rules");
    } catch (cause) {
      setError(messageOf(cause, t("shell.eventRules.notWritten")));
    }
  }

  return (
    <Card title={t("shell.eventRules.add")}>
      <form
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <Field label={t("shell.eventRules.name")}>
          {(props) => <Input {...props} value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label={t("shell.eventRules.action")}>
          {(props) => (
            <Select {...props} value={action} onChange={(e) => chooseAction(e.target.value as Action)}>
              {ACTIONS.map((a) => (
                <option key={a.value} value={a.value}>
                  {t(a.label)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field
          label={t("shell.eventRules.from")}
          hint={mayAnswerAnyone(action) ? t("shell.eventRules.fromAnyoneHint") : t("shell.eventRules.fromMeOnly")}
        >
          {(props) => (
            <Select {...props} value={from} onChange={(e) => chooseFrom(e.target.value as "me" | "anyone")}>
              <option value="me">{t("shell.eventRules.fromMe")}</option>
              <option value="anyone">{t("shell.eventRules.fromAnyone")}</option>
            </Select>
          )}
        </Field>
        <Field label={t("shell.eventRules.contains")}>
          {(props) => <Input {...props} value={contains} maxLength={200} onChange={(e) => setContains(e.target.value)} />}
        </Field>
        <Field label={t("shell.eventRules.limit")}>
          {(props) => (
            <Input {...props} type="number" min={1} max={60} value={limit} onChange={(e) => setLimit(e.target.value)} />
          )}
        </Field>
        {TARGET_FIELDS[action].map(({ key, label }) => (
          <Field key={key} label={t(label)}>
            {(props) => (
              <Input
                {...props}
                value={target[key] ?? ""}
                onChange={(e) => setTarget({ ...target, [key]: e.target.value })}
              />
            )}
          </Field>
        ))}
        {action === "propose" && (
          <Field label={t("shell.eventRules.fields")} hint={t("shell.eventRules.fieldsHint")}>
            {(props) => (
              <Textarea {...props} rows={2} value={fieldsText} onChange={(e) => setFieldsText(e.target.value)} />
            )}
          </Field>
        )}
        <div className="sm:col-span-2 space-y-2">
          {error && <Alert tone="danger">{error}</Alert>}
          <Button type="submit" tone="primary" disabled={!name.trim()}>
            {t("shell.eventRules.submit")}
          </Button>
        </div>
      </form>
    </Card>
  );
}

function Proposals() {
  const { t } = useMessages();
  const pending = useQuery({ queryKey: ["my-pending"], queryFn: () => api.myPending() });
  const proposals = (pending.data?.items ?? []).filter((item) => item.kind === "event_proposal");
  return (
    <div className="space-y-3" aria-label={t("shell.eventRules.proposals")}>
      <h2 className="text-base font-semibold">{t("shell.eventRules.proposals")}</h2>
      <ReadState lecture={pending} quoi={t("shell.eventRules.proposalsReading")} />
      {pending.data && proposals.length === 0 && <Empty>{t("shell.eventRules.noProposals")}</Empty>}
      {proposals.map((item) => (
        <ProposalCard key={item.id} id={item.id} title={item.what} />
      ))}
    </div>
  );
}

/** One proposal a rule filed, to confirm or refuse; My space's waiting band shows it too (ADR 0348). */
export function ProposalCard({ id, title }: { id: string; title: string }) {
  const { t } = useMessages();
  const queryClient = useQueryClient();
  const proposal = useQuery({ queryKey: ["my-event-proposal", id], queryFn: () => api.myEventProposal(id) });
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const found = proposal.data;

  async function decide(run: () => Promise<unknown>) {
    setError(null);
    try {
      await run();
      await queryClient.invalidateQueries({ queryKey: ["my-pending"] });
      // What waits for the person is counted in the header and in My space: a decided proposal leaves both.
      await queryClient.invalidateQueries({ queryKey: ["me-waiting"] });
    } catch (cause) {
      setError(messageOf(cause, t("shell.eventRules.notDecided")));
    }
  }

  return (
    <Card title={title} verbatimTitle data-testid={`event-proposal-${id}`}>
      {found && (
        <div className="space-y-2 text-sm">
          <p className="text-ink-muted">
            {t("shell.eventRules.proposalFor", { project: found.project_slug, workflow: found.workflow })} ·{" "}
            {t("shell.eventRules.expires", { when: relative(found.expires_at) })}
          </p>
          <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
            {Object.entries(found.fields).map(([key, value]) => (
              <div key={key} className="contents">
                <dt className="text-ink-muted">{key}</dt>
                <dd data-verbatim>{String(value)}</dd>
              </div>
            ))}
          </dl>
          {found.permalink && (
            <a href={found.permalink} target="_blank" rel="noreferrer noopener">
              {t("shell.eventRules.openMessage")}
            </a>
          )}
        </div>
      )}
      <p className="mt-2 text-xs text-ink-muted">{t("shell.eventRules.confirmNote")}</p>
      <div className="mt-2 space-y-2">
        <Field label={t("shell.eventRules.why")}>
          {(props) => <Textarea {...props} rows={2} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>
        {error && <Alert tone="danger">{error}</Alert>}
        <div className="flex gap-2">
          <Button tone="primary" onClick={() => decide(() => api.confirmMyEventProposal(id))}>
            {t("shell.eventRules.confirm")}
          </Button>
          <Button
            onClick={() =>
              reason.trim()
                ? decide(() => api.refuseMyEventProposal(id, reason.trim()))
                : setError(t("shell.eventRules.whyNeeded"))
            }
          >
            {t("shell.eventRules.refuse")}
          </Button>
        </div>
      </div>
    </Card>
  );
}
