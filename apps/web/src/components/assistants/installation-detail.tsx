// SPDX-License-Identifier: Apache-2.0
"use client";

import { GroupsPicker } from "@/components/pickers/directory";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  MEMBERS,
  audienceLabel,
} from "@/components/assistants/install-assistant";
import {
  TaskEventJournal,
  TaskEventKeyCard,
  TeamsDeliveryCard,
} from "@/components/assistants/installation-task-events";
import { AssertionFields, CandidateView, NO_ASSERTION, assertionsOf } from "@/components/assistants/candidate-assertions";
import { InstallationLaunches } from "@/components/assistants/installation-launches";
import { InstallationMadeOf } from "@/components/assistants/installation-made-of";
import { InstallationMemory } from "@/components/assistants/installation-memory";
import { NeedOperations } from "@/components/assistants/need-operations";
import {
  InstallationSpend,
  InstallationStop,
} from "@/components/assistants/installation-stop";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { OrgPageHeader } from "@/components/org-page-header";
import { SchemaForm, type JsonSchema } from "@/components/schema-form";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  Input,
  ReadState,
  Select,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Textarea,
  buttonClasses,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  assistantsApi,
  type Assistant,
  type ConversationCandidate,
  type KnowledgeUpdate,
  type SubjectErasure,
} from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import { nextCursor } from "@/lib/paging";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { rich } from "./rich";

const STATUS_TONE = {
  ready: "succeeded",
  incomplete: "waiting",
  suspended: "neutral",
} as const;

type Ref = { org: string; slug: string };

/** The reads journal's filters, as a person reads them. */
const FILTER_LABELS = {
  subject_type: "assistants.detail.filterSubjectType",
  subject_key: "assistants.detail.filterSubjectKey",
  user_id: "assistants.detail.filterUserId",
} as const;

/** Each need of the installation, the connector it is bound to, and what still blocks it. */
function Bindings({
  org,
  slug,
  assistant,
  needs,
  admin,
}: Ref & {
  assistant: Assistant;
  needs: {
    need: string;
    required: boolean;
    access: string;
    operations?: { name: string }[];
  }[];
  /** An organisation administrator: sets the rules of the connectors' operations (`tools:grant`). */
  admin: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const readiness = useQuery({
    queryKey: ["readiness", org, slug],
    queryFn: () => assistantsApi.readiness(org, slug),
  });
  const connectors = useQuery({
    queryKey: ["org-connectors", org, "picker"],
    queryFn: () => api.orgConnectors(org, { limit: 200 }),
    select: (page) => page.items,
  });
  const [error, setError] = useState<string | null>(null);
  /** OR-1210 (ADR 0281): what this assistant no longer calls on a bound need's connector. */
  async function narrow(need: string, disabled: string[]) {
    setError(null);
    try {
      await assistantsApi.setNeedOperations(org, slug, need, { disabled });
      await Promise.all([
        client.invalidateQueries({ queryKey: ["installation", org, slug] }),
        client.invalidateQueries({ queryKey: ["readiness", org, slug] }),
      ]);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.common.bindingRefused"),
      );
    }
  }
  async function bind(
    need: string,
    connector: string,
    approval?: "inline" | "console",
    enabled = true,
  ) {
    setError(null);
    try {
      await assistantsApi.bind(org, slug, need, {
        connector,
        enabled,
        approval: approval ?? null,
      });
      await Promise.all([
        client.invalidateQueries({ queryKey: ["installation", org, slug] }),
        client.invalidateQueries({ queryKey: ["readiness", org, slug] }),
      ]);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.common.bindingRefused"),
      );
    }
  }
  return (
    <Card
      id="sources"
      aria-label={t("assistants.detail.bindingsTitle")}
      title={t("assistants.detail.bindingsTitle")}
    >
      <div className="space-y-4">
        <p className="text-sm text-ink-muted">
          {t("assistants.sources.intro")}
        </p>
        <ReadState
          lecture={readiness}
          quoi={t("assistants.detail.readinessReading")}
        />
        {readiness.data && readiness.data.items.length === 0 && (
          <Badge tone="succeeded">
            {t("assistants.detail.nothingMissing")}
          </Badge>
        )}
        <ul className="space-y-1 text-sm">
          {readiness.data?.items.map((item, index) => (
            <li key={index} className="flex flex-wrap items-center gap-2">
              <Badge tone="waiting">{item.kind.replaceAll("_", " ")}</Badge>
              <span>{item.message}</span>
              <span className="text-xs text-ink-muted">
                {t("assistants.detail.toFix", {
                  who:
                    item.fix_by === "org_admin"
                      ? t("assistants.detail.anAdmin")
                      : t("assistants.detail.theOwners"),
                })}
              </span>
            </li>
          ))}
        </ul>
        {(readiness.data?.warnings ?? []).length > 0 && (
          <div className="space-y-1">
            <p className="text-sm font-medium">
              {t("assistants.detail.notOffered")}
            </p>
            <ul className="space-y-1 text-sm">
              {readiness.data?.warnings?.map((warning, index) => {
                // S63-89: a binding that does not lift its connector's restriction is fixed by the
                // administrator binding the need again to the same connector, which records the lift.
                const rebound = warning.rebind
                  ? assistant.bindings.find((b) => b.need === warning.need)
                  : undefined;
                return (
                  <li key={index} className="flex flex-wrap items-center gap-2">
                    <Badge tone="neutral">
                      {warning.kind.replaceAll("_", " ")}
                    </Badge>
                    <span>{warning.message}</span>
                    <span className="text-xs text-ink-muted">
                      {t("assistants.detail.toFix", {
                        who:
                          warning.fix_by === "org_admin"
                            ? t("assistants.detail.anAdmin")
                            : t("assistants.detail.theOwners"),
                      })}
                    </span>
                    {admin && rebound && (
                      <Button
                        size="sm"
                        onClick={() =>
                          void bind(
                            rebound.need,
                            rebound.connector,
                            rebound.approval === "inline"
                              ? "inline"
                              : rebound.approval === "console"
                                ? "console"
                                : undefined,
                            rebound.enabled,
                          )
                        }
                      >
                        {t("assistants.detail.giveConnector", {
                          connector: rebound.connector,
                        })}
                      </Button>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="space-y-4">
          {needs.map((n) => {
            const bound = assistant.bindings.find((b) => b.need === n.need);
            const approval =
              bound?.approval === "inline"
                ? "inline"
                : bound?.approval === "console"
                  ? "console"
                  : undefined;
            const operations =
              bound && bound.operations.length > 0
                ? bound.operations
                : (n.operations ?? []).map((o) => o.name);
            return (
              <div key={n.need} className="space-y-2">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="w-40 text-sm font-medium">
                    {n.need}{" "}
                    {!n.required && (
                      <span className="text-xs text-ink-muted">
                        {t("assistants.common.optional")}
                      </span>
                    )}
                  </span>
                  <Select
                    aria-label={t("assistants.detail.connectorFor", {
                      need: n.need,
                    })}
                    value={bound?.connector ?? ""}
                    onChange={(e) =>
                      e.target.value &&
                      void bind(
                        n.need,
                        e.target.value,
                        bound?.approval === "inline" ? "inline" : undefined,
                      )
                    }
                  >
                    <option value="">
                      {t("assistants.launches.notBound")}
                    </option>
                    {/* The bound connector is always offered, even past the first page of the list. */}
                    {[
                      ...(bound &&
                      !(connectors.data ?? []).some(
                        (c) => c.name === bound.connector,
                      )
                        ? [{ name: bound.connector }]
                        : []),
                      ...(connectors.data ?? []),
                    ].map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name}
                      </option>
                    ))}
                  </Select>
                  {bound && n.access === "write" && (
                    <Select
                      aria-label={t("assistants.detail.approvalFor", {
                        need: n.need,
                      })}
                      value={bound.approval === "inline" ? "inline" : "console"}
                      onChange={(e) =>
                        void bind(
                          n.need,
                          bound.connector,
                          e.target.value as "inline" | "console",
                        )
                      }
                    >
                      <option value="console">
                        {t("assistants.detail.approveConsole")}
                      </option>
                      <option value="inline">
                        {t("assistants.detail.approveInline")}
                      </option>
                    </Select>
                  )}
                  {bound && (
                    <Badge tone="info">
                      {bound.identity.replaceAll("_", " ")}
                    </Badge>
                  )}
                  {bound && !n.required && (
                    <label className="flex items-center gap-1 text-sm">
                      <input
                        type="checkbox"
                        checked={bound.enabled}
                        onChange={(e) =>
                          void bind(
                            n.need,
                            bound.connector,
                            approval,
                            e.target.checked,
                          )
                        }
                      />
                      {t("assistants.sources.switchedOn", { need: n.need })}
                    </label>
                  )}
                </div>
                {bound && bound.enabled && (
                  <NeedOperations
                    org={org}
                    need={n.need}
                    names={operations}
                    connector={(connectors.data ?? []).find(
                      (c) => c.name === bound.connector,
                    )}
                    admin={admin}
                    disabled={bound.disabled_operations ?? []}
                    onNarrow={(disabled) => void narrow(n.need, disabled)}
                  />
                )}
              </div>
            );
          })}
        </div>
      </div>
    </Card>
  );
}

type KnowledgeNeed = { name: string; description: string; required: boolean };

/**
 * The knowledge needs the organisation binds to its own bases, by reference (ADR 0159): nothing is copied.
 * The bases offered are those the owner may read (the knowledge list answers only those); a base another
 * owner bound stays listed so it can be kept or removed.
 */
function KnowledgeBindings({
  org,
  slug,
  assistant,
  needs,
}: Ref & { assistant: Assistant; needs: KnowledgeNeed[] }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const bases = useQuery({
    queryKey: ["knowledge-bases", org],
    queryFn: () => api.knowledgeBases(org),
  });
  const bound = (name: string) =>
    assistant.knowledge_bindings?.find((b) => b.name === name);
  const [chosen, setChosen] = useState<Record<string, string[]>>(() =>
    Object.fromEntries(
      needs.map((n) => [
        n.name,
        bound(n.name)?.enabled ? (bound(n.name)?.bases ?? []) : [],
      ]),
    ),
  );
  const [error, setError] = useState<string | null>(null);
  async function save(name: string) {
    setError(null);
    try {
      await assistantsApi.bindKnowledge(org, slug, name, {
        bases: chosen[name] ?? [],
      });
      await Promise.all([
        client.invalidateQueries({ queryKey: ["installation", org, slug] }),
        client.invalidateQueries({ queryKey: ["readiness", org, slug] }),
      ]);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.common.bindingRefused"),
      );
    }
  }
  function toggle(name: string, base: string, on: boolean) {
    setChosen((now) => {
      const list = (now[name] ?? []).filter((b) => b !== base);
      return { ...now, [name]: on ? [...list, base] : list };
    });
  }
  const readable = (bases.data ?? [])
    .filter((b) => b.status === "active")
    .map((b) => b.slug);
  return (
    <Card title={t("assistants.detail.knowledgeTitle")}>
      <div className="space-y-4">
        <p className="text-sm text-ink-muted">
          {t("assistants.detail.knowledgeIntro")}
        </p>
        <ReadState lecture={bases} quoi={t("assistants.detail.basesReading")} />
        {error && <ErrorNote>{error}</ErrorNote>}
        {needs.map((n) => {
          const options = [
            ...new Set([...readable, ...(bound(n.name)?.bases ?? [])]),
          ].sort();
          return (
            <fieldset key={n.name} className="space-y-2">
              <legend className="text-sm font-medium">
                {n.name}{" "}
                {!n.required && (
                  <span className="text-xs text-ink-muted">
                    {t("assistants.common.optional")}
                  </span>
                )}
              </legend>
              <p className="text-xs text-ink-muted">{n.description}</p>
              {options.length === 0 && (
                <Empty>{t("assistants.detail.noBase")}</Empty>
              )}
              <div className="flex flex-wrap gap-3">
                {options.map((base) => (
                  <label key={base} className="flex items-center gap-1 text-sm">
                    <input
                      type="checkbox"
                      aria-label={t("assistants.detail.baseFor", {
                        base,
                        need: n.name,
                      })}
                      checked={(chosen[n.name] ?? []).includes(base)}
                      onChange={(e) => toggle(n.name, base, e.target.checked)}
                    />
                    {base}
                  </label>
                ))}
              </div>
              <Button onClick={() => void save(n.name)}>
                {t("assistants.detail.bindNeed", { need: n.name })}
              </Button>
            </fieldset>
          );
        })}
      </div>
    </Card>
  );
}

/** Configuration, audience, owners, channel and budgets. */
function Settings({
  org,
  slug,
  assistant,
  schema,
}: Ref & { assistant: Assistant; schema: JsonSchema | null }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const budget = (assistant.policy_overrides?.budget ?? {}) as Record<
    string,
    number
  >;
  const [config, setConfig] = useState<Record<string, unknown>>(
    assistant.config,
  );
  const [audience, setAudience] = useState(assistant.audience_groups);
  const [owners, setOwners] = useState(assistant.owner_groups);
  const [channel, setChannel] = useState(assistant.channel);
  const [caps, setCaps] = useState({
    per_user_month_usd: budget.per_user_month_usd?.toString() ?? "",
    per_conversation_usd: budget.per_conversation_usd?.toString() ?? "",
    per_installation_month_usd:
      budget.per_installation_month_usd?.toString() ?? "",
  });
  const reducing = assistant.policy_overrides?.cheaper_model_near_cap === true;
  const [cheaper, setCheaper] = useState(reducing);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  async function save() {
    setError(null);
    setSaved(false);
    // A cap this page does not show (`per_task_run_usd`) is kept as it was: the server takes the budget whole.
    const limits = Object.fromEntries([
      ...Object.entries(budget).filter(([k]) => !(k in caps)),
      ...Object.entries(caps)
        .filter(([, v]) => v.trim() !== "")
        .map(([k, v]) => [k, Number(v)] as const),
    ]);
    try {
      await assistantsApi.update(org, slug, {
        config,
        audience_groups: audience,
        owner_groups: owners,
        channel,
        policy_overrides: {
          ...assistant.policy_overrides,
          budget: limits,
          // Written when it changes: an installation that never asked keeps no setting.
          ...(cheaper === reducing ? {} : { cheaper_model_near_cap: cheaper }),
        },
      });
      await client.invalidateQueries({ queryKey: ["installation", org, slug] });
      setSaved(true);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.detail.updateRefused"),
      );
    }
  }
  return (
    <Card title={t("assistants.detail.settingsTitle")}>
      <div className="space-y-4">
        {schema && (
          <SchemaForm
            schema={schema}
            value={config}
            onChange={setConfig}
            org={org}
            nestedObjects
          />
        )}
        <div className="grid gap-3 md:grid-cols-3">
          <Field
            label={t("assistants.install.audienceGroups")}
            hint={t("assistants.detail.audienceHint", {
              audience: audienceLabel(audience, t),
            })}
          >
            {(p) => (
              <GroupsPicker
                {...p}
                org={org}
                value={audience}
                onChange={setAudience}
                extra={[{ value: MEMBERS, label: t("assistants.audience.members") }]}
              />
            )}
          </Field>
          <Field
            label={t("assistants.install.ownerGroups")}
            hint={t("assistants.detail.ownerHint")}
          >
            {(p) => (
              <GroupsPicker
                {...p}
                org={org}
                value={owners}
                onChange={setOwners}
              />
            )}
          </Field>
          <Field label={t("assistants.install.channel")}>
            {(p) => (
              <Select
                {...p}
                value={channel}
                onChange={(e) => setChannel(e.target.value as typeof channel)}
              >
                <option value="stable">{t("assistants.install.stable")}</option>
                <option value="candidate">
                  {t("assistants.install.candidate")}
                </option>
              </Select>
            )}
          </Field>
        </div>
        <div className="grid gap-3 md:grid-cols-3">
          {(
            [
              ["per_user_month_usd", "assistants.detail.perUser"],
              ["per_conversation_usd", "assistants.detail.perConversation"],
              [
                "per_installation_month_usd",
                "assistants.detail.perInstallation",
              ],
            ] as const
          ).map(([key, label]) => (
            <Field key={key} label={t(label)}>
              {(p) => (
                <Input
                  {...p}
                  inputMode="decimal"
                  value={caps[key]}
                  onChange={(e) => setCaps({ ...caps, [key]: e.target.value })}
                />
              )}
            </Field>
          ))}
        </div>
        <label className="flex items-start gap-2 text-sm text-ink">
          <input
            type="checkbox"
            className="mt-1"
            checked={cheaper}
            onChange={(e) => setCheaper(e.target.checked)}
          />
          <span>
            {t("assistants.detail.cheaperNearCap")}
            <span className="block text-xs text-ink-muted">
              {t("assistants.detail.cheaperNearCapHint")}
            </span>
          </span>
        </label>
        {error && <ErrorNote>{error}</ErrorNote>}
        {saved && (
          <p className="text-sm text-ink-muted">
            {t("assistants.detail.saved")}
          </p>
        )}
        <Button tone="primary" onClick={() => void save()}>
          {t("assistants.detail.saveSettings")}
        </Button>
      </div>
    </Card>
  );
}

/** The key the task webhook is signed with: shown once; a second showing needs a rotation. */
function WebhookKey({ org, slug }: Ref) {
  const { t } = useMessages();
  const [shown, setShown] = useState<{
    secret: string;
    generation: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function reveal(rotate: boolean) {
    setError(null);
    try {
      const got = await assistantsApi.webhookSecret(org, slug, rotate);
      setShown({ secret: got.secret, generation: got.generation });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }
  return (
    <Card
      title={t("assistants.detail.webhookTitle")}
      eyebrow={t("assistants.detail.webhookEyebrow")}
    >
      <div className="space-y-3">
        <p className="text-sm text-ink-muted">
          {rich(t("assistants.detail.webhookIntro"), {
            header: <code>X-Tranibor-Signature</code>,
          })}
        </p>
        {shown && (
          <p className="text-sm">
            {rich(
              t("assistants.detail.keyShown", { generation: shown.generation }),
              {
                secret: <code data-verbatim>{shown.secret}</code>,
              },
            )}
          </p>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" tone="default" onClick={() => void reveal(false)}>
            {t("assistants.detail.showKey")}
          </Button>
          <Button size="sm" tone="danger" onClick={() => void reveal(true)}>
            {t("assistants.detail.rotateKey")}
          </Button>
        </div>
      </div>
    </Card>
  );
}

function DiffLines({ diff }: { diff: string }) {
  const { t } = useMessages();
  return (
    <pre
      className="overflow-x-auto rounded bg-surface-muted p-2 text-xs"
      aria-label={t("assistants.detail.diff")}
    >
      {diff.split("\n").map((line, index) => (
        <div
          key={index}
          className={
            line.startsWith("+")
              ? "bg-succeeded-soft"
              : line.startsWith("-")
                ? "bg-failed-soft"
                : ""
          }
        >
          {line || " "}
        </div>
      ))}
    </pre>
  );
}

function UpdateCard({ org, slug, update }: Ref & { update: KnowledgeUpdate }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [merged, setMerged] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function decide(decision: "accept" | "refuse" | "merge") {
    setError(null);
    try {
      await assistantsApi.decideKnowledgeUpdate(org, slug, update.id, {
        decision,
        content:
          decision === "merge"
            ? (merged ?? update.proposed_content ?? "")
            : null,
      });
      await client.invalidateQueries({
        queryKey: ["knowledge-updates", org, slug],
      });
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("assistants.detail.decisionRefused"),
      );
    }
  }
  return (
    <Card
      padding="sm"
      title={update.path}
      verbatimTitle
      eyebrow={t("assistants.detail.updateEyebrow", {
        kind: update.kind,
        base: update.base,
        version: update.plugin_version,
      })}
    >
      <div className="space-y-2">
        <DiffLines diff={update.diff} />
        {merged !== null && (
          <Textarea
            aria-label={t("assistants.detail.merged")}
            value={merged}
            onChange={(e) => setMerged(e.target.value)}
          />
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            tone="primary"
            onClick={() => void decide("accept")}
          >
            {t("assistants.detail.accept")}
          </Button>
          {merged === null ? (
            <Button
              size="sm"
              tone="default"
              onClick={() => setMerged(update.proposed_content ?? "")}
            >
              {t("assistants.detail.mergeEdits")}
            </Button>
          ) : (
            <Button
              size="sm"
              tone="default"
              onClick={() => void decide("merge")}
            >
              {t("assistants.detail.saveMerge")}
            </Button>
          )}
          <Button size="sm" tone="danger" onClick={() => void decide("refuse")}>
            {t("assistants.detail.refuse")}
          </Button>
        </div>
      </div>
    </Card>
  );
}

function KnowledgeUpdates({ org, slug }: Ref) {
  const { t } = useMessages();
  const updates = useQuery({
    queryKey: ["knowledge-updates", org, slug],
    queryFn: () => assistantsApi.knowledgeUpdates(org, slug, "proposed"),
  });
  const items = updates.data?.items ?? [];
  return (
    <Card
      title={t("assistants.detail.updatesTitle")}
      eyebrow={t("assistants.detail.updatesEyebrow")}
    >
      <div className="space-y-3">
        <ReadState
          lecture={updates}
          quoi={t("assistants.detail.updatesReading")}
        />
        {updates.data && items.length === 0 && (
          <Empty>{t("assistants.detail.noUpdate")}</Empty>
        )}
        {items.map((u) => (
          <UpdateCard key={u.id} org={org} slug={slug} update={u} />
        ))}
      </div>
    </Card>
  );
}

/** The reads journal, for auditors: one line per tool call of the assistant's conversations. */
function ReadsJournal({ org, slug }: Ref) {
  const { t } = useMessages();
  const [filter, setFilter] = useState({
    subject_type: "",
    subject_key: "",
    user_id: "",
  });
  const [applied, setApplied] = useState(filter);
  const reads = useQuery({
    queryKey: ["assistant-reads", org, slug, applied],
    queryFn: () => assistantsApi.reads(org, slug, applied),
  });
  return (
    <Card
      title={t("assistants.detail.readsTitle")}
      eyebrow={t("assistants.detail.auditors")}
    >
      <div className="space-y-3">
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setApplied(filter);
          }}
        >
          {(["subject_type", "subject_key", "user_id"] as const).map((key) => (
            <label key={key} className="space-y-1 text-xs text-ink-muted">
              {t(FILTER_LABELS[key])}
              <Input
                value={filter[key]}
                onChange={(e) =>
                  setFilter({ ...filter, [key]: e.target.value })
                }
              />
            </label>
          ))}
          <Button type="submit" size="sm">
            {t("assistants.detail.filter")}
          </Button>
        </form>
        <ReadState lecture={reads} quoi={t("assistants.detail.readsReading")} />
        {reads.data && reads.data.items.length === 0 && (
          <Empty>{t("assistants.detail.noRead")}</Empty>
        )}
        {reads.data && reads.data.items.length > 0 && (
          <Table>
            <THead>
              <TR>
                <TH>{t("assistants.common.when")}</TH>
                <TH>{t("assistants.detail.user")}</TH>
                <TH>{t("assistants.detail.need")}</TH>
                <TH>{t("assistants.detail.operation")}</TH>
                <TH>{t("assistants.detail.subject")}</TH>
              </TR>
            </THead>
            <TBody>
              {reads.data.items.map((line) => (
                <TR key={line.id}>
                  <TD>{shortDate(line.at)}</TD>
                  <TD>{line.user_id}</TD>
                  <TD>{line.need}</TD>
                  <TD>{line.operation}</TD>
                  <TD>
                    {line.subject_type
                      ? `${line.subject_type}: ${line.subject_key}`
                      : "—"}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </div>
    </Card>
  );
}

/** Export or erase what the assistant holds about one subject. */
function SubjectRights({ org, slug }: Ref) {
  const { t } = useMessages();
  const [type, setType] = useState("");
  const [key, setKey] = useState("");
  const [conversations, setConversations] = useState<"redact" | "delete">(
    "redact",
  );
  const [result, setResult] = useState<SubjectErasure | null>(null);
  const [error, setError] = useState<string | null>(null);
  const subject = { type: type.trim(), key: key.trim() };
  async function run(mode: "export" | "erase") {
    setError(null);
    try {
      setResult(
        await assistantsApi.eraseSubject(org, slug, {
          subject,
          mode,
          conversations,
        }),
      );
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
      throw cause;
    }
  }
  const ready = subject.type !== "" && subject.key !== "";
  return (
    <Card
      title={t("assistants.detail.rightsTitle")}
      eyebrow={t("assistants.detail.auditors")}
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-end gap-2">
          <label className="space-y-1 text-xs text-ink-muted">
            {t("assistants.detail.subjectType")}
            <Input
              value={type}
              onChange={(e) => setType(e.target.value)}
              placeholder="instrument"
            />
          </label>
          <label className="space-y-1 text-xs text-ink-muted">
            {t("assistants.detail.subjectKey")}
            <Input value={key} onChange={(e) => setKey(e.target.value)} />
          </label>
          <label className="space-y-1 text-xs text-ink-muted">
            {t("assistants.detail.onErasure")}
            <Select
              value={conversations}
              onChange={(e) =>
                setConversations(e.target.value as typeof conversations)
              }
            >
              <option value="redact">{t("assistants.detail.redact")}</option>
              <option value="delete">{t("assistants.common.delete")}</option>
            </Select>
          </label>
          <Button
            size="sm"
            disabled={!ready}
            onClick={() => void run("export").catch(() => undefined)}
          >
            {t("assistants.common.export")}
          </Button>
          {ready && (
            <ConfirmedGesture
              question={t("assistants.detail.eraseQuestion", {
                type: subject.type,
                key: subject.key,
              })}
              confirmer={t("assistants.detail.erase")}
              action={() => run("erase")}
            >
              {t("assistants.detail.erase")}
            </ConfirmedGesture>
          )}
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
        {result && (
          <div className="space-y-1 text-sm">
            {result.mode === "erase" ? (
              <p>
                {t("assistants.detail.erased", {
                  memories: result.memories_erased ?? 0,
                  redacted: result.conversations_redacted ?? 0,
                  deleted: result.conversations_deleted ?? 0,
                })}
              </p>
            ) : (
              <pre
                className="overflow-x-auto rounded bg-surface-muted p-2 text-xs"
                aria-label={t("assistants.common.export")}
              >
                {JSON.stringify(result, null, 2)}
              </pre>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

/**
 * One candidate: the owner writes its assertions (a case without any passes whatever the agent says) and
 * accepts it into the agent's conversation suites, or dismisses it (S63-17, ADR 0140).
 */
function CandidateCard({
  org,
  agent,
  candidate,
  onDecided,
}: {
  org: string;
  agent: string;
  candidate: ConversationCandidate;
  onDecided: () => void;
}) {
  const { t } = useMessages();
  const [assertions, setAssertions] = useState(NO_ASSERTION);
  const [error, setError] = useState<string | null>(null);
  async function decide(kind: "accept" | "dismiss") {
    setError(null);
    try {
      if (kind === "dismiss") {
        await assistantsApi.dismissCandidate(org, agent, candidate.id);
      } else {
        const read = assertionsOf(assertions);
        if ("error" in read) {
          setError(t(read.error));
          return;
        }
        await assistantsApi.acceptCandidate(org, agent, candidate.id, {
          assertions: read.value,
        });
      }
      onDecided();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }
  return (
    <Card
      padding="sm"
      eyebrow={t("assistants.detail.candidateEyebrow", {
        version: candidate.agent_version,
        date: shortDate(candidate.created_at),
      })}
    >
      <CandidateView candidate={candidate.candidate} />
      <div className="mt-2 space-y-2">
        <AssertionFields candidate={candidate.candidate} value={assertions} onChange={setAssertions} />
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex gap-2">
          <Button
            size="sm"
            tone="primary"
            onClick={() => void decide("accept")}
          >
            {t("assistants.detail.addToSuite")}
          </Button>
          <Button
            size="sm"
            tone="default"
            onClick={() => void decide("dismiss")}
          >
            {t("assistants.detail.dismiss")}
          </Button>
        </div>
      </div>
    </Card>
  );
}

/** The candidate cases that thumbs down proposed to an agent's owners. */
function FeedbackCandidates({ org }: { org: string }) {
  // The picker asks the server for the agents matching what is typed: the first page, never a filter in the browser.
  const { t } = useMessages();
  const [find, setFind] = useState("");
  const agents = useQuery({
    queryKey: ["agents", org, find],
    queryFn: () => api.agents(org, find.trim() || undefined),
  });
  const [agent, setAgent] = useState("");
  const candidates = useInfiniteQuery({
    queryKey: ["feedback-candidates", org, agent],
    queryFn: ({ pageParam }) =>
      assistantsApi.feedbackCandidates(org, agent, {
        cursor: pageParam,
        limit: 50,
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: agent !== "",
  });
  const proposed = candidates.data?.pages.flatMap((page) => page.items);
  return (
    <Card
      title={t("assistants.detail.candidatesTitle")}
      eyebrow={t("assistants.detail.thumbsDown")}
    >
      <div className="space-y-3">
        <Input
          type="search"
          aria-label={t("assistants.detail.findAgent")}
          placeholder={t("assistants.detail.findAgent")}
          value={find}
          onChange={(e) => setFind(e.target.value)}
        />
        <Select
          aria-label={t("assistants.detail.agent")}
          value={agent}
          onChange={(e) => setAgent(e.target.value)}
        >
          <option value="">{t("assistants.detail.chooseAgent")}</option>
          {(agents.data ?? []).map((a) => (
            <option key={a.slug} value={a.slug}>
              {a.slug}
            </option>
          ))}
        </Select>
        {proposed && proposed.length === 0 && (
          <Empty>{t("assistants.detail.noCandidate")}</Empty>
        )}
        {(proposed ?? []).map((c) => (
          <CandidateCard
            key={c.id}
            org={org}
            agent={agent}
            candidate={c}
            onDecided={() => void candidates.refetch()}
          />
        ))}
        {candidates.hasNextPage && (
          <Button
            size="sm"
            onClick={() => void candidates.fetchNextPage()}
            disabled={candidates.isFetchingNextPage}
          >
            {t("assistants.detail.more")}
          </Button>
        )}
      </div>
    </Card>
  );
}

/** The installation page of one assistant, for its owners. */
export function InstallationDetail({ slug }: { slug: string }) {
  const { t } = useMessages();
  const { org, me } = useSession();
  const router = useRouter();
  const client = useQueryClient();
  const assistant = useQuery({
    queryKey: ["installation", org, slug],
    queryFn: () => assistantsApi.installation(org, slug),
  });
  const data = assistant.data;
  const shipped = useQuery({
    queryKey: ["plugin-assistants", org, data?.plugin],
    queryFn: () => assistantsApi.pluginAssistants(org, data?.plugin ?? ""),
    enabled: !!data,
  });
  const manifest = shipped.data?.items.find(
    (a) => a.name === data?.assistant_name,
  );
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={data?.display_name ?? data?.assistant_name ?? slug}
        eyebrow={t("assistants.detail.eyebrow")}
        description={data ? `${data.plugin} ${data.plugin_version}` : undefined}
        actions={
          <>
            {data && (
              <Badge tone={STATUS_TONE[data.status]}>
                {t(`assistants.status.${data.status}`)}
              </Badge>
            )}
            <Link
              href={`/assistants/${encodeURIComponent(org)}/${encodeURIComponent(slug)}`}
              className={buttonClasses("secondary")}
            >
              {t("assistants.detail.assistantPage")}
            </Link>
            <Link
              href="/assistants/manage"
              className={buttonClasses("secondary")}
            >
              {t("assistants.detail.allInstallations")}
            </Link>
          </>
        }
      />
      <ReadState lecture={assistant} quoi={t("assistants.detail.reading")} />
      {data && (
        <>
          <InstallationStop org={org} assistant={data} />
          <InstallationMadeOf org={org} slug={slug} assistant={data} />
          <Settings
            key={data.created_at + JSON.stringify(data.config)}
            org={org}
            slug={slug}
            assistant={data}
            schema={(manifest?.config_schema ?? null) as JsonSchema | null}
          />
          <Bindings
            org={org}
            slug={slug}
            assistant={data}
            needs={manifest?.needs ?? []}
            admin={admin}
          />
          <InstallationSpend assistant={data} />
          <InstallationLaunches org={org} slug={slug} assistant={data} />
          {(manifest?.knowledge_needs ?? []).length > 0 && (
            <KnowledgeBindings
              key={JSON.stringify(data.knowledge_bindings ?? [])}
              org={org}
              slug={slug}
              assistant={data}
              needs={manifest?.knowledge_needs ?? []}
            />
          )}
          <InstallationMemory
            org={org}
            slug={slug}
            spaces={(manifest?.memory_spaces ?? [])
              .filter((s) => s.scope === "installation")
              .map((s) => s.name)}
          />
          <WebhookKey org={org} slug={slug} />
          <TaskEventKeyCard org={org} slug={slug} />
          <TaskEventJournal org={org} slug={slug} />
          <TeamsDeliveryCard org={org} slug={slug} />
          <KnowledgeUpdates org={org} slug={slug} />
          <ReadsJournal org={org} slug={slug} />
          <SubjectRights org={org} slug={slug} />
          <FeedbackCandidates org={org} />
          {admin && (
            <ConfirmedGesture
              question={t("assistants.detail.uninstallQuestion")}
              confirmer={t("assistants.detail.uninstall")}
              action={async () => {
                await assistantsApi.uninstall(org, slug);
                await client.invalidateQueries({
                  queryKey: ["installations", org],
                });
                router.push("/assistants/manage");
              }}
            >
              {t("assistants.detail.uninstall")}
            </ConfirmedGesture>
          )}
        </>
      )}
    </div>
  );
}
