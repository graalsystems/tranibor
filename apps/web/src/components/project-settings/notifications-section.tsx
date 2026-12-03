// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { SettingsSection } from "@/components/project-settings/section";
import { Badge, Button, Card, ErrorNote, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { connectorState } from "@/lib/connector-state";
import {
  useProjectConfigPatch,
  type ProjectConfigValue,
} from "@/lib/project-config";
import type { ProjectDto } from "@/lib/types";
import { useMessages } from "@/lib/i18n";

/** Where the project announces itself: the notify connector (Connections), a Slack channel, e-mail addresses. */
export function NotificationsSection({ slug }: { slug: string }) {
  const { t } = useMessages();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const connectors = useQuery({
    queryKey: ["connectors", slug],
    queryFn: () => api.connectors(slug),
  });
  const notify = (connectors.data ?? []).find((c) => c.kind === "notify");
  const state = notify
    ? connectorState({ connector: notify, required: false })
    : null;
  return (
    <SettingsSection
      id="notifications"
      title={t("project.notifications.title")}
      lead={t("project.notifications.lead")}
    >
      <Card title={t("project.notifications.connector")}>
        <p className="flex flex-wrap items-center gap-2 text-sm">
          {notify ? (
            <>
              <span>{notify.type}</span>
              {state && <Badge tone={state.tone}>{state.label}</Badge>}
            </>
          ) : (
            <span className="text-ink-muted">
              {t("project.notifications.noConnector")}
            </span>
          )}
          <Link href="#connections" className="text-xs">
            {notify
              ? t("project.notifications.edit")
              : t("project.notifications.configure")}
          </Link>
        </p>
      </Card>
      {project.data && (
        <NotifyForm key={project.data.id} slug={slug} project={project.data} />
      )}
    </SettingsSection>
  );
}

/** `a@x.dev, b@x.dev` into addresses, dropping blanks. */
export function parseEmails(text: string): string[] {
  return text
    .split(/[,\n;]/)
    .map((part) => part.trim())
    .filter(Boolean);
}

function NotifyForm({ slug, project }: { slug: string; project: ProjectDto }) {
  const { t } = useMessages();
  const notify = (project.config as ProjectConfigValue).notify ?? {};
  const { patch, pending, message, error } = useProjectConfigPatch(slug);
  const [channel, setChannel] = useState(notify.slack_channel ?? "");
  const [emails, setEmails] = useState((notify.emails ?? []).join(", "));
  const invalid = parseEmails(emails).filter(
    (e) => !/^[^@\s]+@[^@\s]+$/.test(e),
  );
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        const list = parseEmails(emails);
        // The form is not remounted by the save (that would drop its "saved" status): show what was kept.
        setChannel(channel.trim());
        setEmails(list.join(", "));
        void patch(
          (latest) => ({
            notify: {
              ...latest.notify,
              slack_channel: channel.trim() || undefined,
              emails: list.length > 0 ? list : undefined,
            },
          }),
          { saved: t("project.notifications.saved") },
        );
      }}
    >
      <Card title={t("project.notifications.channels")}>
        <div className="grid gap-3 md:grid-cols-2">
          <Field
            label={t("project.notifications.slack")}
            hint={t("project.notifications.slackHint")}
          >
            {(p) => (
              <Input
                {...p}
                value={channel}
                placeholder="#tranibor-dev"
                onChange={(e) => setChannel(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("project.notifications.emails")}
            hint={t("project.notifications.emailsHint")}
            error={
              invalid.length > 0
                ? t("project.notifications.notAddress", {
                    list: invalid.join(", "),
                  })
                : undefined
            }
          >
            {(p) => (
              <Input
                {...p}
                value={emails}
                placeholder="po@acme.dev, lead@acme.dev"
                onChange={(e) => setEmails(e.target.value)}
              />
            )}
          </Field>
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
          {message && (
            <p className="text-sm text-ok" role="status">
              {message}
            </p>
          )}
          {error && <ErrorNote>{error}</ErrorNote>}
          <Button
            tone="primary"
            type="submit"
            disabled={pending || invalid.length > 0}
          >
            {t("project.notifications.save")}
          </Button>
        </div>
      </Card>
    </form>
  );
}
