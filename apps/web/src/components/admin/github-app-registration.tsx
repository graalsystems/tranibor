// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  Field,
  Input,
  ReadState,
} from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { sourceFile } from "@/lib/publishing";
import { richMessage } from "./rich-message";
import type { GitHubAppRegistrationStatus } from "@/lib/types";

const DOCS = sourceFile("docs/deployment.md#the-github-app");

/**
 * Step 1 of GitHub's App Manifest flow: a real form POSTed to github.com, whose one field, `manifest`,
 * is the JSON the platform built. GitHub only accepts the manifest that way (not a link, not a fetch).
 */
export function postManifest(
  actionUrl: string,
  manifest: Record<string, unknown>,
  doc: Document = document,
): HTMLFormElement {
  const form = doc.createElement("form");
  form.method = "post";
  form.action = actionUrl;
  form.style.display = "none";
  const field = doc.createElement("input");
  field.type = "hidden";
  field.name = "manifest";
  field.value = JSON.stringify(manifest);
  form.appendChild(field);
  doc.body.appendChild(form);
  form.submit();
  return form;
}

/**
 * The instance's GitHub App (S70-21, ADR 0167): the one the deployment's settings name, or the one a
 * platform administrator creates here from a manifest, sealed in the database. Public or private is a
 * choice made here, never a default.
 */
export function GitHubAppRegistration({
  outcome,
}: {
  outcome?: string | null;
}) {
  const { t } = useMessages();
  const status = useQuery({
    queryKey: ["platform-github-app"],
    queryFn: () => api.platformGitHubApp(),
    retry: false,
  });
  if (status.error instanceof ApiError && status.error.status === 403) {
    return (
      <Alert tone="neutral">{t("admin.githubApp.onlyPlatformAdmin")}</Alert>
    );
  }
  return (
    <div className="space-y-4">
      {outcome === "created" && (
        <Alert tone="succeeded" title={t("admin.githubApp.createdTitle")}>
          {t("admin.githubApp.created")}
        </Alert>
      )}
      <ReadState lecture={status} quoi={t("admin.githubApp.reading")} />
      {status.data && <Current status={status.data} />}
      {status.data &&
        (status.data.blocked_by ? (
          <Blocked reason={status.data.blocked_by} />
        ) : (
          <CreateForm status={status.data} />
        ))}
      {status.data && <WhatItAsks status={status.data} />}
    </div>
  );
}

function Current({ status }: { status: GitHubAppRegistrationStatus }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const forget = useMutation({
    mutationFn: () => api.forgetPlatformGitHubApp(),
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: ["platform-github-app"] }),
  });
  if (status.source === "none") {
    return (
      <Card title={t("admin.githubApp.noneTitle")}>
        <p className="text-sm text-ink-muted">{t("admin.githubApp.none")}</p>
      </Card>
    );
  }
  if (status.source === "deployment") {
    return (
      <Card title={t("admin.githubApp.deploymentTitle")}>
        <p className="text-sm">
          {richMessage(t("admin.githubApp.deployment"), {
            id: (
              <span className="font-mono" data-verbatim>
                {status.app_id}
              </span>
            ),
            env: <Code>TRANIBOR_GITHUB_APP_ID</Code>,
          })}
        </p>
      </Card>
    );
  }
  return (
    <Card
      title={t("admin.githubApp.consoleTitle")}
      action={
        status.public != null && (
          <Badge tone="neutral">
            {status.public
              ? t("admin.githubApp.publicBadge")
              : t("admin.githubApp.privateBadge")}
          </Badge>
        )
      }
    >
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-ink-muted">{t("admin.groups.name")}</dt>
        <dd data-verbatim>{status.name}</dd>
        <dt className="text-ink-muted">{t("admin.githubApp.appId")}</dt>
        <dd className="font-mono" data-verbatim>
          {status.app_id}
        </dd>
        <dt className="text-ink-muted">{t("admin.githubApp.owner")}</dt>
        <dd data-verbatim>{status.owner_login}</dd>
        <dt className="text-ink-muted">{t("admin.githubApp.createdBy")}</dt>
        <dd data-verbatim>{status.created_by}</dd>
      </dl>
      {!status.usable && (
        <Alert
          tone="danger"
          title={t("admin.githubApp.unusableTitle")}
          className="mt-3"
        >
          {richMessage(t("admin.githubApp.unusable"), {
            env: <Code>TRANIBOR_SECRETS_KEKS</Code>,
          })}
        </Alert>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {status.html_url && (
          <a
            className="text-sm underline"
            href={status.html_url}
            target="_blank"
            rel="noreferrer"
          >
            {t("admin.githubApp.open")}
          </a>
        )}
        {confirming ? (
          <>
            <span className="text-sm">{t("admin.githubApp.forgetNote")}</span>
            <Button
              tone="danger"
              size="sm"
              onClick={() => forget.mutate()}
              disabled={forget.isPending}
            >
              {t("admin.githubApp.forget")}
            </Button>
            <Button size="sm" onClick={() => setConfirming(false)}>
              {t("admin.githubApp.keep")}
            </Button>
          </>
        ) : (
          <Button size="sm" onClick={() => setConfirming(true)}>
            {t("admin.githubApp.forgetThis")}
          </Button>
        )}
      </div>
      {forget.error && (
        <Alert tone="danger" className="mt-2">
          {forget.error.message}
        </Alert>
      )}
    </Card>
  );
}

function Blocked({ reason }: { reason: string }) {
  const { t } = useMessages();
  return (
    <Alert tone="neutral" title={t("admin.githubApp.blocked")}>
      {reason}
    </Alert>
  );
}

function CreateForm({ status }: { status: GitHubAppRegistrationStatus }) {
  const { t } = useMessages();
  const [name, setName] = useState(status.suggested_name);
  const [organization, setOrganization] = useState("");
  const [visibility, setVisibility] = useState<"public" | "private" | null>(
    null,
  );
  const [reachable, setReachable] = useState(true);
  const groupId = useId();
  const start = useMutation({
    mutationFn: () =>
      api.startGitHubAppManifest({
        name: name.trim(),
        organization: organization.trim() || null,
        public: visibility === "public",
        webhook_active: reachable,
      }),
    onSuccess: (form) => postManifest(form.action_url, form.manifest),
  });
  return (
    <Card title={t("admin.githubApp.createTitle")}>
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (visibility !== null) start.mutate();
        }}
      >
        <Field
          label={t("admin.githubApp.nameLabel")}
          hint={t("admin.githubApp.nameHint")}
        >
          {(props) => (
            <Input
              {...props}
              value={name}
              maxLength={34}
              required
              onChange={(e) => setName(e.target.value)}
            />
          )}
        </Field>
        <Field
          label={t("admin.githubApp.orgLabel")}
          hint={t("admin.githubApp.orgHint")}
        >
          {(props) => (
            <Input
              {...props}
              value={organization}
              onChange={(e) => setOrganization(e.target.value)}
            />
          )}
        </Field>
        <fieldset aria-labelledby={`${groupId}-legend`} className="space-y-1.5">
          <legend
            id={`${groupId}-legend`}
            className="text-xs font-medium text-ink-muted"
          >
            {t("admin.githubApp.whoInstalls")}
          </legend>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name={`${groupId}-visibility`}
              checked={visibility === "private"}
              onChange={() => setVisibility("private")}
            />
            <span>
              {richMessage(t("admin.githubApp.private"), {
                name: <strong>{t("admin.githubApp.privateName")}</strong>,
              })}
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name={`${groupId}-visibility`}
              checked={visibility === "public"}
              onChange={() => setVisibility("public")}
            />
            <span>
              {richMessage(t("admin.githubApp.public"), {
                name: <strong>{t("admin.githubApp.publicName")}</strong>,
              })}
            </span>
          </label>
        </fieldset>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={reachable}
            onChange={(e) => setReachable(e.target.checked)}
          />
          <span>{t("admin.githubApp.reachable")}</span>
        </label>
        {start.error && <Alert tone="danger">{start.error.message}</Alert>}
        <Button
          type="submit"
          tone="accent"
          disabled={visibility === null || !name.trim() || start.isPending}
        >
          {t("admin.githubApp.continue")}
        </Button>
        <p className="text-xs text-ink-muted">
          {richMessage(t("admin.githubApp.flowNote"), {
            link: (
              <a className="underline" href={DOCS}>
                {t("admin.githubApp.docLink")}
              </a>
            ),
          })}
        </p>
      </form>
    </Card>
  );
}

function WhatItAsks({ status }: { status: GitHubAppRegistrationStatus }) {
  const { t } = useMessages();
  return (
    <Card title={t("admin.githubApp.asksTitle")}>
      <div className="grid gap-4 text-sm md:grid-cols-2">
        <div>
          <p className="mb-1 text-xs font-medium text-ink-muted">
            {t("admin.githubApp.permissions")}
          </p>
          <ul className="space-y-0.5 font-mono text-xs">
            {Object.entries(status.permissions).map(([name, level]) => (
              <li key={name}>
                {name}: {level}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="mb-1 text-xs font-medium text-ink-muted">
            {t("admin.githubApp.events")}
          </p>
          <ul className="space-y-0.5 font-mono text-xs">
            {status.events.map((event) => (
              <li key={event}>{event}</li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-ink-muted">
            {t("admin.githubApp.installEvents")}
          </p>
        </div>
      </div>
      <dl className="mt-3 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-xs">
        <dt className="text-ink-muted">{t("admin.githubApp.webhookUrl")}</dt>
        <dd className="font-mono [overflow-wrap:anywhere]" data-verbatim>
          {status.webhook_url}
        </dd>
        <dt className="text-ink-muted">{t("admin.githubApp.callbackUrl")}</dt>
        <dd className="font-mono [overflow-wrap:anywhere]" data-verbatim>
          {status.callback_url}
        </dd>
        <dt className="text-ink-muted">{t("admin.githubApp.redirectUrl")}</dt>
        <dd className="font-mono [overflow-wrap:anywhere]" data-verbatim>
          {status.redirect_url}
        </dd>
      </dl>
    </Card>
  );
}
