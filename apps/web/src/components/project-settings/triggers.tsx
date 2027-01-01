// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { CopyButton, TipAlign } from "@/components/ask/message-actions";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { rich } from "@/components/project/rich";
import { StartRules } from "@/components/project-settings/start-rules";
import { TriggerForm } from "@/components/project-settings/trigger-form";
import {
  Badge,
  Button,
  Card,
  Disclosure,
  Drawer,
  Empty,
  ErrorNote,
  Field,
  Input,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { type ProjectConfigValue, useProjectConfigPatch } from "@/lib/project-config";
import { workflowInputs } from "@/lib/a2a-snippets";
import { messageOf, parseExample, placesRead, startsOf, type TriggerConfig } from "@/lib/triggers";
import type { Trigger, TriggerAck, TriggerToken } from "@/lib/types";

/** What a manual firing did, in words (the received event's outcome). */
const OUTCOME: Record<string, MessageKey> = {
  created_work_item: "project.triggers.created_work_item",
  already_open: "project.triggers.already_open",
  appended: "project.triggers.appended",
  ignored: "project.triggers.ignored",
  reopened: "project.triggers.reopened",
};

/**
 * What starts a work item without a person (S56-02, S56-06, ADR 0113): the project's triggers — the URL another
 * system calls, the workflow it opens, a token shown once, a try by hand — and the rules that start a tracker's
 * tickets. Both are part of the project's configuration; each is read in words and edited in a form, and a
 * write changes its own entry of the latest configuration only.
 */
export function Triggers({ slug }: { slug: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const project = useQuery({ queryKey: ["project", slug], queryFn: () => api.project(slug) });
  // The server pages the list (ADR 0206): "More" asks for the next page by its cursor.
  const listed = useInfiniteQuery({
    queryKey: ["triggers", slug],
    queryFn: ({ pageParam }) => api.triggersPage(slug, { cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.meta.has_more ? (last.meta.next_cursor ?? undefined) : undefined),
  });
  const triggers = listed.data?.pages.flatMap((page) => page.items) ?? [];
  const declared = startsOf(project.data?.config).triggers ?? [];
  // What the drawer holds: a new trigger, or the one being edited as the configuration declares it.
  const [editing, setEditing] = useState<{ trigger?: TriggerConfig } | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const { write } = useProjectConfigPatch(slug);
  const add = project.data && (
    <Button size="sm" onClick={() => setEditing({})}>
      {t("project.triggers.add")}
    </Button>
  );

  function done(message: string) {
    setEditing(null);
    setSaid(message);
    void client.invalidateQueries({ queryKey: ["triggers", slug] });
  }

  return (
    <div className="space-y-4">
      <Card
        title={t("project.triggers.title")}
        data-testid="triggers"
        action={triggers.length > 0 ? add : undefined}
      >
        <p className="mb-3 max-w-3xl text-sm text-ink-muted">{t("project.triggers.lead")}</p>
        {listed.error ? (
          <ErrorNote>{String(listed.error)}</ErrorNote>
        ) : !listed.data ? (
          <p className="text-sm text-ink-muted">{t("project.triggers.reading")}</p>
        ) : triggers.length === 0 ? (
          <div data-testid="triggers-none">
            <Empty title={t("project.triggers.noneTitle")} action={add}>
              {t("project.triggers.none")}
            </Empty>
          </div>
        ) : (
          // A copy button sits at the end of its line: a centred tip ran 24 px past a 360 px screen.
          <TipAlign.Provider value="end">
          <ul className="space-y-4 text-sm">
            {triggers.map((trigger) => {
              const config = declared.find((d) => d.name === trigger.name);
              return (
                <TriggerLine
                  key={trigger.name}
                  slug={slug}
                  trigger={trigger}
                  body={config?.body}
                  onEdit={config && (() => setEditing({ trigger: config }))}
                  onRemove={() => setRemoving(trigger.name)}
                />
              );
            })}
          </ul>
          </TipAlign.Provider>
        )}
        {listed.hasNextPage && (
          <div className="mt-3">
            <Button size="sm" disabled={listed.isFetchingNextPage} onClick={() => void listed.fetchNextPage()}>
              {listed.isFetchingNextPage ? t("project.triggers.reading") : t("project.triggers.more")}
            </Button>
          </div>
        )}
        <p role="status" className="mt-3 text-sm text-ok empty:hidden">
          {said}
        </p>
      </Card>
      {project.data && <StartRules slug={slug} rules={startsOf(project.data.config).start_rules ?? []} />}
      <Drawer
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={
          editing?.trigger
            ? t("project.triggers.form.editing", { name: editing.trigger.name })
            : t("project.triggers.form.new")
        }
      >
        {editing && project.data && (
          <TriggerForm
            slug={slug}
            org={project.data.org}
            trigger={editing.trigger}
            taken={declared.map((d) => d.name).filter((name) => name !== editing.trigger?.name)}
            onSaved={() => done(t("project.triggers.saved"))}
            onCancel={() => setEditing(null)}
          />
        )}
      </Drawer>
      <ConfirmDialog
        open={removing !== null}
        title={t("project.triggers.removeQuestion", { name: removing ?? "" })}
        confirm={t("project.triggers.remove")}
        cancel={t("project.triggers.form.cancel")}
        action={() =>
          write(
            (latest) =>
              ({
                triggers: (startsOf(latest).triggers ?? []).filter((d) => d.name !== removing),
              }) as Partial<ProjectConfigValue>,
          )
        }
        onClose={() => setRemoving(null)}
        onDone={() => done(t("project.triggers.removed"))}
      >
        {t("project.triggers.removeExplained")}
      </ConfirmDialog>
    </div>
  );
}

/** What a trigger does with a call, in words: the work item it opens, when, and how many per number. */
function Meaning({ trigger }: { trigger: Trigger }) {
  const { t, locale } = useMessages();
  const or = new Intl.ListFormat(locale, { type: "disjunction" });
  const and = new Intl.ListFormat(locale, { type: "conjunction" });
  const conditions = Object.entries(trigger.when ?? {}).map(([pointer, values]) =>
    t("project.triggers.condition", { pointer, values: or.format([values].flat().map(String)) }),
  );
  const said = [
    t("project.triggers.opens", { title: trigger.title }),
    ...(trigger.key ? [t("project.triggers.onePer", { key: trigger.key })] : []),
    ...(conditions.length ? [t("project.triggers.onlyIf", { conditions: and.format(conditions) })] : []),
  ];
  return <p className="mt-1 text-ink-muted">{said.join(" · ")}</p>;
}

function TriggerLine({
  slug,
  trigger,
  body,
  onEdit,
  onRemove,
}: {
  slug: string;
  trigger: Trigger;
  /** Its description's template, which the list of triggers does not carry. */
  body?: string;
  /** Absent while the configuration that declares it is not read. */
  onEdit?: () => void;
  onRemove: () => void;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const chat = Boolean(trigger.connector);
  const [minted, setMinted] = useState<TriggerToken | null>(null);
  const mint = useMutation({
    mutationFn: () => api.rotateTriggerToken(slug, trigger.name),
    onSuccess: (token) => {
      setMinted(token);
      void client.invalidateQueries({ queryKey: ["triggers", slug] });
    },
  });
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
      <Meaning trigger={trigger} />
      {chat ? (
        <p className="mt-1 text-xs text-ink-muted" data-testid={`trigger-connector-${trigger.name}`}>
          {t("project.triggers.chatDoor", { connector: trigger.connector! })}
        </p>
      ) : (
        <div className="mt-2 flex items-center gap-1">
          <code
            className="min-w-0 rounded bg-surface-sunken px-2 py-1 text-xs break-all"
            data-testid={`trigger-url-${trigger.name}`}
          >
            POST {trigger.url}
          </code>
          <CopyButton text={trigger.url ?? ""} label={t("project.triggers.copyUrl", { name: trigger.name })} />
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        {!chat && (
          <Button
            size="sm"
            tone={trigger.has_token ? "default" : "primary"}
            onClick={() => mint.mutate()}
            disabled={mint.isPending}
          >
            {trigger.has_token ? t("project.triggers.mintNew") : t("project.triggers.mint")}
          </Button>
        )}
        <Button
          size="sm"
          onClick={onEdit}
          disabled={!onEdit}
          aria-label={t("project.triggers.editNamed", { name: trigger.name })}
        >
          {t("project.triggers.edit")}
        </Button>
        <Button
          size="sm"
          onClick={onRemove}
          aria-label={t("project.triggers.removeNamed", { name: trigger.name })}
        >
          {t("project.triggers.remove")}
        </Button>
      </div>
      {mint.error && <ErrorNote>{String(mint.error)}</ErrorNote>}
      {minted && (
        <div
          className="mt-2 rounded bg-surface-sunken p-2 text-xs"
          data-testid={`trigger-token-${trigger.name}`}
        >
          <p className="mb-1 text-ink-muted">
            {t("project.triggers.shownOnce")}
          </p>
          <div className="flex items-center gap-1 break-all">
            <span>{rich(t("project.triggers.token"), { token: <code>{minted.token}</code> })}</span>
            <CopyButton text={minted.token} label={t("project.triggers.copyToken")} />
          </div>
          {trigger.auth === "signature" && (
            <div className="flex items-center gap-1 break-all">
              <span>
                {rich(t("project.triggers.signingSecret"), {
                  header: <code>X-Tranibor-Signature: sha256=…</code>,
                  secret: <code>{minted.signing_secret}</code>,
                })}
              </span>
              <CopyButton text={minted.signing_secret} label={t("project.triggers.copySecret")} />
            </div>
          )}
        </div>
      )}
      {!chat && <TryTrigger slug={slug} trigger={trigger} body={body} />}
    </li>
  );
}

/**
 * A try by hand (ADR 0113 §5), which opens a real work item: one field per value the trigger reads in the
 * message. A whole message may be pasted instead, when the sender gave one.
 */
function TryTrigger({ slug, trigger, body }: { slug: string; trigger: Trigger; body?: string }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  // A whole message, as pasted; null: the fields are used.
  const [pasted, setPasted] = useState<string | null>(null);
  const [invalid, setInvalid] = useState(false);
  const places = placesRead({ ...trigger, body, when: trigger.when as TriggerConfig["when"] });
  const definition = useQuery({
    queryKey: ["workflow", slug, trigger.workflow],
    queryFn: () => api.workflowNamed(slug, trigger.workflow!),
    enabled: open && Boolean(trigger.workflow),
  });
  const fire = useMutation({
    mutationFn: (message: Record<string, unknown>) => api.fireTrigger(slug, trigger.name, message),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["received-events", slug] }),
  });
  const fired: TriggerAck | undefined = fire.data;
  const outcome = fired ? OUTCOME[fired.outcome ?? ""] : undefined;

  /** What is typed is a text, unless the workflow declares the field it fills as a number or a yes/no. */
  function typed(place: string, text: string): unknown {
    const field = Object.entries(trigger.fields ?? {}).find(([, pointer]) => pointer === place)?.[0];
    const example = workflowInputs(definition.data).find((f) => f.name === field)?.example;
    if (typeof example === "number" && text.trim() && Number.isFinite(Number(text))) return Number(text);
    if (typeof example === "boolean" && (text === "true" || text === "false")) return text === "true";
    return text;
  }

  function send() {
    const message =
      pasted === null
        ? messageOf(
            Object.fromEntries(
              places.flatMap((place) => (values[place] ? [[place, typed(place, values[place])]] : [])),
            ),
          )
        : parseExample(pasted);
    setInvalid(message === null);
    if (message) fire.mutate(message);
  }

  return (
    <Disclosure
      className="mt-3"
      title={t("project.triggers.fireTitle")}
      summary={t("project.triggers.fireSummary")}
      open={open}
      onToggle={setOpen}
    >
      {pasted === null ? (
        <div className="grid gap-3 sm:grid-cols-2">
          {places.map((place) => (
            <Field key={place} label={place}>
              {(props) => (
                <Input
                  {...props}
                  value={values[place] ?? ""}
                  onChange={(e) => setValues({ ...values, [place]: e.target.value })}
                />
              )}
            </Field>
          ))}
        </div>
      ) : (
        <Field
          label={t("project.triggers.fireLabel")}
          hint={t("project.triggers.fireHint")}
          error={invalid ? t("project.triggers.payloadMust") : undefined}
        >
          {(props) => (
            <Textarea
              {...props}
              rows={5}
              spellCheck={false}
              value={pasted}
              onChange={(e) => setPasted(e.target.value)}
              className="font-mono"
            />
          )}
        </Field>
      )}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" tone="accent" onClick={send} disabled={fire.isPending}>
          {t("project.triggers.fire")}
        </Button>
        <Button size="sm" onClick={() => setPasted(pasted === null ? "" : null)}>
          {pasted === null ? t("project.triggers.firePaste") : t("project.triggers.fireFields")}
        </Button>
      </div>
      {fire.error && <ErrorNote>{String(fire.error)}</ErrorNote>}
      {fired && (
        <p role="status" className="text-xs" data-testid={`trigger-fired-${trigger.name}`}>
          {outcome ? t(outcome) : fired.duplicate ? t("project.triggers.alreadyReceived") : fired.outcome}
          {fired.work_item_key ? ` — ${fired.work_item_key}` : ""}
          {fired.workflow ? t("project.triggers.in", { workflow: fired.workflow }) : ""}
        </p>
      )}
    </Disclosure>
  );
}
