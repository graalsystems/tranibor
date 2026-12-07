// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import {
  Badge,
  Button,
  Card,
  ErrorNote,
  Field,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  type ProjectConfigValue,
  useProjectConfigPatch,
} from "@/lib/project-config";
import type { Trigger, TriggerAck, TriggerToken } from "@/lib/types";
import { rich } from "@/components/project/rich";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

/** What a manual firing did, in words (the received event's outcome). */
const OUTCOME: Record<string, MessageKey> = {
  created_work_item: "project.triggers.created_work_item",
  already_open: "project.triggers.already_open",
  ignored: "project.triggers.ignored",
  reopened: "project.triggers.reopened",
};

/**
 * A project's HTTP triggers (S56-02, ADR 0113): the URL another system calls, the workflow it opens,
 * a token minted once, and a firing by hand with a sample payload. The triggers themselves are
 * declared in the project's configuration (`triggers:`); this card never shows a token twice.
 */
export function Triggers({ slug }: { slug: string }) {
  const { t } = useMessages();
  // The server pages the list (ADR 0206): "More" asks for the next page by its cursor.
  const listed = useInfiniteQuery({
    queryKey: ["triggers", slug],
    queryFn: ({ pageParam }) =>
      api.triggersPage(slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) =>
      last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined,
  });
  const triggers = listed.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Card title={t("project.triggers.title")} data-testid="triggers">
      <p className="mb-3 text-sm text-ink-muted">
        {t("project.triggers.lead")}
      </p>
      {listed.error ? (
        <ErrorNote>{String(listed.error)}</ErrorNote>
      ) : !listed.data ? (
        <p className="text-sm text-ink-muted">
          {t("project.triggers.reading")}
        </p>
      ) : triggers.length === 0 ? (
        <p className="text-sm text-ink-muted" data-testid="triggers-none">
          {t("project.triggers.none")}
        </p>
      ) : (
        <ul className="space-y-4 text-sm">
          {triggers.map((trigger) => (
            <TriggerLine key={trigger.name} slug={slug} trigger={trigger} />
          ))}
        </ul>
      )}
      {listed.hasNextPage && (
        <div className="mt-3">
          <Button
            size="sm"
            disabled={listed.isFetchingNextPage}
            onClick={() => void listed.fetchNextPage()}
          >
            {listed.isFetchingNextPage
              ? t("project.triggers.reading")
              : t("project.triggers.more")}
          </Button>
        </div>
      )}
      <ConfigEditor slug={slug} />
    </Card>
  );
}

/** A JSON array as typed, or why it cannot be saved. */
export function parseList(
  text: string,
  t: Translate = english,
): { list: unknown[] } | { error: string } {
  let value: unknown;
  try {
    value = JSON.parse(text.trim() || "[]");
  } catch {
    return { error: t("project.triggers.notJson") };
  }
  if (!Array.isArray(value)) return { error: t("project.triggers.aList") };
  if (
    value.some(
      (entry) =>
        entry === null || typeof entry !== "object" || Array.isArray(entry),
    )
  ) {
    return { error: t("project.triggers.objects") };
  }
  return { list: value };
}

const pretty = (value: unknown) => JSON.stringify(value ?? [], null, 2);

/**
 * `triggers` and `start_rules` of the project's configuration, as JSON (S56-02, ADR 0113). The API
 * validates them (a pointer, a filter, a rule without a condition) and says what it refuses; the
 * write merges into the latest configuration, so another section's change is kept.
 */
function ConfigEditor({ slug }: { slug: string }) {
  const { t } = useMessages();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const config = (project.data?.config ?? {}) as {
    triggers?: unknown[];
    start_rules?: unknown[];
  };
  const loaded = project.data
    ? `${pretty(config.triggers)}\n${pretty(config.start_rules)}`
    : null;
  const [seen, setSeen] = useState<string | null>(null);
  const [triggersText, setTriggersText] = useState("[]");
  const [rulesText, setRulesText] = useState("[]");
  const client = useQueryClient();
  const { patch, pending, message, error } = useProjectConfigPatch(slug);
  if (loaded !== null && loaded !== seen) {
    // The configuration as read, until the person types: a save refreshes it from the API.
    setSeen(loaded);
    setTriggersText(pretty(config.triggers));
    setRulesText(pretty(config.start_rules));
  }
  const triggersParsed = parseList(triggersText, t);
  const rulesParsed = parseList(rulesText, t);
  const ready = "list" in triggersParsed && "list" in rulesParsed;
  if (!project.data) return null;
  return (
    <form
      className="mt-4 border-t border-line pt-3"
      data-testid="triggers-editor"
      onSubmit={(event) => {
        event.preventDefault();
        if (!("list" in triggersParsed) || !("list" in rulesParsed)) return;
        const triggers = triggersParsed.list;
        const rules = rulesParsed.list;
        void patch(
          () =>
            ({ triggers, start_rules: rules }) as Partial<ProjectConfigValue>,
          {
            saved: t("project.triggers.saved"),
          },
        ).then((saved) => {
          if (saved)
            void client.invalidateQueries({ queryKey: ["triggers", slug] });
        });
      }}
    >
      <Field
        label={t("project.triggers.triggersLabel")}
        hint={t("project.triggers.triggersHint")}
        error={"error" in triggersParsed ? triggersParsed.error : undefined}
      >
        {(props) => (
          <Textarea
            {...props}
            rows={6}
            value={triggersText}
            onChange={(e) => setTriggersText(e.target.value)}
            className="font-mono"
          />
        )}
      </Field>
      <Field
        className="mt-3"
        label={t("project.triggers.rulesLabel")}
        hint={t("project.triggers.rulesHint")}
        error={"error" in rulesParsed ? rulesParsed.error : undefined}
      >
        {(props) => (
          <Textarea
            {...props}
            rows={4}
            value={rulesText}
            onChange={(e) => setRulesText(e.target.value)}
            className="font-mono"
          />
        )}
      </Field>
      <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
        {message && <span className="text-sm text-ink-muted">{message}</span>}
        {error && <ErrorNote>{error}</ErrorNote>}
        <Button type="submit" size="sm" disabled={!ready || pending}>
          {t("project.triggers.save")}
        </Button>
      </div>
    </form>
  );
}

function TriggerLine({ slug, trigger }: { slug: string; trigger: Trigger }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const chat = Boolean(trigger.connector);
  const [minted, setMinted] = useState<TriggerToken | null>(null);
  const [payload, setPayload] = useState("{}");
  const [fired, setFired] = useState<TriggerAck | null>(null);
  const [invalid, setInvalid] = useState<MessageKey | null>(null);
  const mint = useMutation({
    mutationFn: () => api.rotateTriggerToken(slug, trigger.name),
    onSuccess: (token) => {
      setMinted(token);
      void client.invalidateQueries({ queryKey: ["triggers", slug] });
    },
  });
  const fire = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api.fireTrigger(slug, trigger.name, body),
    onSuccess: (ack) => {
      setFired(ack);
      void client.invalidateQueries({ queryKey: ["received-events", slug] });
    },
  });
  const firedOutcome: MessageKey | undefined = fired
    ? OUTCOME[fired.outcome ?? ""]
    : undefined;
  const onFire = () => {
    let body: unknown;
    try {
      body = JSON.parse(payload);
    } catch {
      setInvalid("project.triggers.payloadNotJson");
      return;
    }
    if (body === null || typeof body !== "object" || Array.isArray(body)) {
      setInvalid("project.triggers.payloadObject");
      return;
    }
    setInvalid(null);
    fire.mutate(body as Record<string, unknown>);
  };
  return (
    <li
      className="border-t border-line pt-3"
      data-testid={`trigger-${trigger.name}`}
    >
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="font-medium">{trigger.name}</span>
        <span className="text-ink-muted">
          →{" "}
          {trigger.workflow
            ? t("project.triggers.workflow", { name: trigger.workflow })
            : t("project.triggers.routing")}
        </span>
        {trigger.auth === "signature" && (
          <Badge tone="neutral">{t("project.triggers.signed")}</Badge>
        )}
        {!chat && (
          <Badge tone={trigger.has_token ? "ok" : "warn"}>
            {trigger.has_token
              ? t("project.triggers.tokenSet")
              : t("project.triggers.noToken")}
          </Badge>
        )}
      </div>
      {chat ? (
        <p
          className="mt-1 text-xs text-ink-muted"
          data-testid={`trigger-connector-${trigger.name}`}
        >
          {t("project.triggers.chatDoor", { connector: trigger.connector! })}
        </p>
      ) : (
        <code
          className="mt-1 block break-all text-xs"
          data-testid={`trigger-url-${trigger.name}`}
        >
          POST {trigger.url}
        </code>
      )}
      {chat ? null : (
        <div className="mt-2 flex flex-wrap gap-2">
          <Button
            size="sm"
            onClick={() => mint.mutate()}
            disabled={mint.isPending}
          >
            {trigger.has_token
              ? t("project.triggers.mintNew")
              : t("project.triggers.mint")}
          </Button>
        </div>
      )}
      {mint.error && <ErrorNote>{String(mint.error)}</ErrorNote>}
      {minted && (
        <div
          className="mt-2 rounded bg-surface-sunken p-2 text-xs"
          data-testid={`trigger-token-${trigger.name}`}
        >
          <p className="mb-1 text-ink-muted">
            {t("project.triggers.shownOnce")}
          </p>
          <p className="break-all">
            {rich(t("project.triggers.token"), {
              token: <code>{minted.token}</code>,
            })}
          </p>
          {trigger.auth === "signature" && (
            <p className="break-all">
              {rich(t("project.triggers.signingSecret"), {
                header: <code>X-Tranibor-Signature: sha256=…</code>,
                secret: <code>{minted.signing_secret}</code>,
              })}
            </p>
          )}
        </div>
      )}
      {chat ? null : (
        <div className="mt-3">
          <Field
            label={t("project.triggers.fireLabel")}
            error={
              invalid
                ? t("project.triggers.payloadMust", { what: t(invalid) })
                : undefined
            }
          >
            {(props) => (
              <Textarea
                {...props}
                rows={3}
                value={payload}
                onChange={(e) => setPayload(e.target.value)}
                className="font-mono"
              />
            )}
          </Field>
          <div className="mt-2">
            <Button
              size="sm"
              tone="accent"
              onClick={onFire}
              disabled={fire.isPending}
            >
              {t("project.triggers.fire")}
            </Button>
          </div>
          {fire.error && <ErrorNote>{String(fire.error)}</ErrorNote>}
          {fired && (
            <p
              className="mt-1 text-xs"
              data-testid={`trigger-fired-${trigger.name}`}
            >
              {firedOutcome
                ? t(firedOutcome)
                : fired.duplicate
                  ? t("project.triggers.alreadyReceived")
                  : fired.outcome}
              {fired.work_item_key ? ` — ${fired.work_item_key}` : ""}
              {fired.workflow
                ? t("project.triggers.in", { workflow: fired.workflow })
                : ""}
            </p>
          )}
        </div>
      )}
    </li>
  );
}
