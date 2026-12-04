// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  Button,
  Card,
  ErrorNote,
  Field,
  Input,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { Agent } from "@/lib/types";
import { readOnly } from "./registry";
import { TagEditor, TagList } from "./tags";

/**
 * An agent's name, description and tags (S40-10): the metadata that is not part of a version. Editing
 * them publishes nothing and moves no checksum. Whoever may publish the agent may edit them; for the
 * others there is no button, and the page's header already carries the server's sentence (`cannot_reason`).
 * Self-contained, so a page can host it anywhere; `bare` drops the card around it (the Definition tab's
 * About group already frames it). `header` is the top block of the agent's page (OR-1204-06): the
 * description and the tags under the title, with the Edit button beside them, so they are not said twice.
 */
export function AgentDetailsCard({
  org,
  agent,
  bare = false,
  header = false,
}: {
  org: string;
  agent: Agent;
  bare?: boolean;
  header?: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(agent.display_name);
  const [description, setDescription] = useState(agent.description ?? "");
  const [tags, setTags] = useState<string[]>(agent.tags ?? []);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const everyAgent = useQuery({
    queryKey: ["agents", org],
    queryFn: () => api.agents(org),
    enabled: editing,
  });
  const suggestions = [
    ...new Set((everyAgent.data ?? []).flatMap((a) => a.tags ?? [])),
  ].sort();
  const locked = readOnly(agent) || agent.status === "revoked";

  function open() {
    setName(agent.display_name);
    setDescription(agent.description ?? "");
    setTags(agent.tags ?? []);
    setError(null);
    setEditing(true);
  }

  async function save() {
    setError(null);
    setBusy(true);
    try {
      await api.updateAgent(org, agent.slug, {
        display_name: name.trim() || agent.display_name,
        description: description.trim() || null,
        tags,
      });
      await client.invalidateQueries({ queryKey: ["agent", org, agent.slug] });
      await client.invalidateQueries({ queryKey: ["agents", org] });
      setEditing(false);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("agents.common.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  const edit =
    !editing && !locked ? (
      <Button size="sm" onClick={open}>
        {t("agents.details.edit")}
      </Button>
    ) : undefined;
  const content = (
    <div className="space-y-3" data-testid="agent-details">
      {editing ? (
        <form
          className="space-y-3"
          aria-label={t("agents.details.edit")}
          onSubmit={(event) => {
            event.preventDefault();
            if (!busy) void save();
          }}
        >
          <Field label={t("agents.common.name")}>
            {(field) => (
              <Input
                {...field}
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
              />
            )}
          </Field>
          <Field
            label={t("agents.common.description")}
            hint={t("agents.details.descriptionHint")}
          >
            {(field) => (
              <Textarea
                {...field}
                rows={3}
                maxLength={4000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            )}
          </Field>
          <TagEditor
            value={tags}
            onChange={setTags}
            suggestions={suggestions}
          />
          <p className="text-xs text-ink-muted">
            {t("agents.details.noVersion")}
          </p>
          {error && <ErrorNote>{error}</ErrorNote>}
          <div className="flex gap-2">
            <Button type="submit" tone="primary" disabled={busy}>
              {t("agents.details.save")}
            </Button>
            <Button onClick={() => setEditing(false)} disabled={busy}>
              {t("agents.common.cancel")}
            </Button>
          </div>
        </form>
      ) : (
        <>
          <dl className="grid gap-3 text-sm sm:grid-cols-[8rem_minmax(0,1fr)]">
            <dt className="text-xs text-ink-muted">
              {t("agents.common.name")}
            </dt>
            <dd data-verbatim>{agent.display_name}</dd>
            <dt className="text-xs text-ink-muted">
              {t("agents.common.description")}
            </dt>
            <dd className="max-w-3xl text-ink-muted">
              {agent.description ?? t("agents.details.noDescription")}
            </dd>
            <dt className="text-xs text-ink-muted">
              {t("agents.common.tags")}
            </dt>
            <dd>
              {(agent.tags ?? []).length > 0 ? (
                <TagList tags={agent.tags} link />
              ) : (
                <span className="text-ink-muted">
                  {t("agents.details.noTag")}
                </span>
              )}
            </dd>
          </dl>
        </>
      )}
    </div>
  );
  if (header)
    return (
      <div className="space-y-2" data-testid="agent-about">
        {editing ? (
          content
        ) : (
          <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
            <div className="min-w-0 flex-1 basis-64 space-y-2">
              <p
                className="max-w-3xl text-sm text-ink-muted"
                data-testid="agent-description"
              >
                {agent.description ?? t("agents.details.noDescription")}
              </p>
              {(agent.tags ?? []).length > 0 ? (
                <TagList tags={agent.tags} link />
              ) : (
                <p className="text-xs text-ink-muted">
                  {t("agents.details.noTag")}
                </p>
              )}
            </div>
            {edit}
          </div>
        )}
      </div>
    );
  if (bare)
    return (
      <div className="space-y-3">
        {edit && <div className="flex justify-end">{edit}</div>}
        {content}
      </div>
    );
  return (
    <Card title={t("agents.details.title")} action={edit}>
      {content}
    </Card>
  );
}
