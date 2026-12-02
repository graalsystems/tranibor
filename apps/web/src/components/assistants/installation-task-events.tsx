// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  Input,
  ReadState,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { assistantsApi, type TaskEventLine } from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { rich } from "./rich";

type Ref = { org: string; slug: string };

const OUTCOME_TONE = {
  started: "succeeded",
  duplicate: "neutral",
  refused: "failed",
} as const;
const OUTCOME_LABELS = {
  started: "assistants.events.outcomeStarted",
  duplicate: "assistants.events.outcomeDuplicate",
  refused: "assistants.events.outcomeRefused",
} as const;

/** One copyable value, selectable too. */
function Copyable({
  label,
  copyLabel,
  value,
}: {
  label: string;
  copyLabel: string;
  value: string;
}) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="w-12 text-ink-muted">{label}</span>
      <code data-verbatim className="break-all">
        {value}
      </code>
      <Button size="sm" aria-label={copyLabel} onClick={() => void copy()}>
        {copied ? t("assistants.common.copied") : t("assistants.common.copy")}
      </Button>
    </div>
  );
}

/** The URL and the key of the event door of a `trigger` task: a secret, shown on each click, kept nowhere. */
export function TaskEventKeyCard({ org, slug }: Ref) {
  const { t } = useMessages();
  const [task, setTask] = useState("");
  const [shown, setShown] = useState<{
    task: string;
    url: string;
    secret: string;
    generation: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function reveal() {
    setError(null);
    setShown(null);
    try {
      const got = await assistantsApi.taskEventKey(org, slug, task.trim());
      setShown({ task: task.trim(), ...got });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }
  return (
    <Card
      title={t("assistants.events.doorTitle")}
      eyebrow={t("assistants.events.doorEyebrow")}
    >
      <div className="space-y-3">
        <p className="text-sm text-ink-muted">
          {rich(t("assistants.events.doorIntro"), {
            trigger: <code>trigger</code>,
          })}
        </p>
        <div className="flex flex-wrap items-end gap-2">
          <Field label={t("assistants.common.task")}>
            {(p) => (
              <Input
                {...p}
                value={task}
                onChange={(e) => setTask(e.target.value)}
                placeholder="new_ticket"
              />
            )}
          </Field>
          <Button
            size="sm"
            disabled={task.trim() === ""}
            onClick={() => void reveal()}
          >
            {t("assistants.events.show")}
          </Button>
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
        {shown && (
          <div className="space-y-2" data-testid="event-key">
            <Copyable
              label={t("assistants.events.url")}
              copyLabel={t("assistants.events.copyUrl")}
              value={shown.url}
            />
            <Copyable
              label={t("assistants.events.key")}
              copyLabel={t("assistants.events.copyKey")}
              value={shown.secret}
            />
            <p className="text-xs text-ink-muted">
              {rich(
                t("assistants.events.shown", {
                  task: shown.task,
                  generation: shown.generation,
                }),
                {
                  header: <code>X-Tranibor-Signature</code>,
                },
              )}
            </p>
          </div>
        )}
      </div>
    </Card>
  );
}

/** The events the installation's `trigger` tasks received, newest first: what was decided, never a payload. */
export function TaskEventJournal({ org, slug }: Ref) {
  const { t } = useMessages();
  const events = useQuery({
    queryKey: ["task-events", org, slug],
    queryFn: () => assistantsApi.taskEvents(org, slug),
  });
  return (
    <Card
      title={t("assistants.events.journalTitle")}
      eyebrow={t("assistants.events.journalEyebrow")}
    >
      <div className="space-y-3">
        <ReadState lecture={events} quoi={t("assistants.events.reading")} />
        {events.data && events.data.items.length === 0 && (
          <Empty>{t("assistants.events.empty")}</Empty>
        )}
        {events.data && events.data.items.length > 0 && (
          <Table>
            <THead>
              <TR>
                <TH>{t("assistants.common.when")}</TH>
                <TH>{t("assistants.common.task")}</TH>
                <TH>{t("assistants.events.outcome")}</TH>
                <TH>{t("assistants.events.summary")}</TH>
                <TH>{t("assistants.common.workItem")}</TH>
              </TR>
            </THead>
            <TBody>
              {events.data.items.map((line: TaskEventLine) => (
                <TR key={`${line.task}-${line.event_id}-${line.received_at}`}>
                  <TD>{shortDate(line.received_at)}</TD>
                  <TD>{line.task}</TD>
                  <TD>
                    <Badge tone={OUTCOME_TONE[line.outcome]}>
                      {t(OUTCOME_LABELS[line.outcome])}
                    </Badge>
                  </TD>
                  <TD>{line.summary}</TD>
                  <TD>{line.work_item_key ?? "—"}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </div>
    </Card>
  );
}

/** The Teams webhook of the deliveries: configured or not, its version; the URL is sealed and never shown. */
export function TeamsDeliveryCard({ org, slug }: Ref) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["teams-delivery", org, slug];
  const state = useQuery({
    queryKey: key,
    queryFn: () => assistantsApi.teamsDelivery(org, slug),
  });
  const [url, setUrl] = useState("");
  const [error, setError] = useState<string | null>(null);
  async function seal() {
    setError(null);
    try {
      await assistantsApi.putTeamsDelivery(org, slug, url.trim());
      setUrl("");
      await client.invalidateQueries({ queryKey: key });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }
  return (
    <Card title="Microsoft Teams" eyebrow={t("assistants.events.teamsEyebrow")}>
      <div className="space-y-3">
        <ReadState lecture={state} quoi={t("assistants.events.teamsReading")} />
        {state.data && (
          <p className="text-sm">
            {state.data.configured ? (
              <>
                <Badge tone="succeeded">
                  {t("assistants.events.configured")}
                </Badge>{" "}
                {t("assistants.events.version", {
                  version: state.data.version ?? "",
                })}
              </>
            ) : (
              <Badge tone="neutral">
                {t("assistants.events.notConfigured")}
              </Badge>
            )}
          </p>
        )}
        <p className="text-xs text-ink-muted">
          {t("assistants.events.credential")}
        </p>
        <div className="flex flex-wrap items-end gap-2">
          <Field label={t("assistants.events.webhookUrl")}>
            {(p) => (
              <Input
                {...p}
                type="password"
                autoComplete="off"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://…"
              />
            )}
          </Field>
          <Button
            size="sm"
            tone="primary"
            disabled={url.trim() === ""}
            onClick={() => void seal()}
          >
            {t("assistants.events.seal")}
          </Button>
          {state.data?.configured && (
            <ConfirmedGesture
              question={t("assistants.events.removeQuestion")}
              confirmer={t("assistants.common.remove")}
              action={async () => {
                await assistantsApi.deleteTeamsDelivery(org, slug);
                await client.invalidateQueries({ queryKey: key });
              }}
            >
              {t("assistants.common.remove")}
            </ConfirmedGesture>
          )}
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}
