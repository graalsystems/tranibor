// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { FormFacts } from "@/components/admin/form-facts";
import { SchemaValue } from "@/components/admin/schema-value";
import {
  BlocSecret,
  BlocTable,
  BoutonDAction,
  SecretOnceBody,
  sectionBlockHref,
  useExcludedBy,
  useFormBlock,
} from "@/components/admin/section";
import { BlocApercu } from "@/components/admin/theme-preview";
import { SchemaForm, type JsonSchema } from "@/components/schema-form";
import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  Drawer,
  ErrorNote,
  ReadState,
} from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import {
  formStatus,
  keptBlocks,
  pairedSecret,
  pathSpans,
} from "@/lib/identity";
import type {
  AdminForm,
  AdminSecretOnce,
  AdminSection,
  AdminTable,
} from "@/lib/types";

/** Prose with the paths it names drawn as code (`/api/v1/saml/<slug>/metadata`). */
export function Prose({ text }: { text: string }) {
  return (
    <>
      {pathSpans(text).map((span, index) =>
        span.kind === "path" ? (
          <Code key={index} data-verbatim>
            {span.text}
          </Code>
        ) : (
          <span key={index}>{span.text}</span>
        ),
      )}
    </>
  );
}

/**
 * A plugin's identity section (ADR 0032, addendum OR-1209-identity): a form block is a read-only summary
 * with its status and an Edit drawer, a token table carries the button that mints a token, the rest is
 * drawn as on `/admin/x`.
 */
export function IdentitySection({
  section,
  org,
}: {
  section: AdminSection;
  org: string;
}) {
  const kept = keptBlocks(section);
  const pairs = pairedSecret(section.blocks);
  const paired = new Set(pairs.values());
  return (
    <div className="space-y-4" data-testid={`admin-section-${section.id}`}>
      {section.description && (
        <p className="max-w-3xl text-sm text-ink-muted">
          <Prose text={section.description} />
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        {kept.map(({ bloc, index }) => {
          if (bloc.kind === "form")
            return (
              <FormSummaryCard
                key={index}
                bloc={bloc}
                blocks={section.blocks}
                org={org}
              />
            );
          if (bloc.kind === "table") {
            const secretIndex = pairs.get(index);
            const secret =
              secretIndex === undefined
                ? undefined
                : (section.blocks[secretIndex] as AdminSecretOnce);
            return (
              <div key={index} className="lg:col-span-2">
                <TableWithSecret
                  bloc={bloc}
                  secret={secret}
                  org={org}
                  href={sectionBlockHref(section.id, index)}
                />
              </div>
            );
          }
          if (bloc.kind === "secret_once") {
            // Its table draws it: a second card would show it twice.
            if (paired.has(index)) return null;
            return <BlocSecret key={index} bloc={bloc} org={org} />;
          }
          if (bloc.kind === "preview")
            return (
              <div key={index} className="lg:col-span-2">
                <BlocApercu bloc={bloc} org={org} />
              </div>
            );
          return (
            <Card key={index} title={bloc.label}>
              {bloc.description && (
                <p className="mb-3 text-sm text-ink-muted">
                  {bloc.description}
                </p>
              )}
              <BoutonDAction action={bloc} org={org} />
            </Card>
          );
        })}
      </div>
    </div>
  );
}

/** A token table; when a `secret_once` block mints its rows, its button sits in the toolbar and its panel above. */
function TableWithSecret({
  bloc,
  secret,
  org,
  href,
}: {
  bloc: AdminTable;
  secret?: AdminSecretOnce;
  org: string;
  href: string;
}) {
  const [open, setOpen] = useState(false);
  if (!secret) return <BlocTable bloc={bloc} org={org} href={href} />;
  return (
    <BlocTable
      bloc={bloc}
      org={org}
      href={href}
      toolbar={
        <Button size="sm" tone="primary" onClick={() => setOpen((was) => !was)}>
          {secret.label}
        </Button>
      }
      above={
        // Hidden, not unmounted: a secret on screen stays until "I have copied it".
        <div
          hidden={!open}
          className="mb-4 space-y-2 rounded-md border border-line bg-surface-sunken p-4"
          data-testid="secret-panel"
        >
          {secret.description && (
            <p className="text-sm text-ink-muted">{secret.description}</p>
          )}
          <SecretOnceBody bloc={secret} org={org} />
        </div>
      }
    />
  );
}

/** A form block as a summary: its status, its values, and an Edit drawer holding the form. */
function FormSummaryCard({
  bloc,
  blocks,
  org,
}: {
  bloc: AdminForm;
  blocks: AdminSection["blocks"];
  org: string;
}) {
  const { t } = useMessages();
  const excludedBy = useExcludedBy(bloc, blocks, org);
  const form = useFormBlock(bloc, org);
  const [editing, setEditing] = useState(false);
  const { schema, read, values } = form;
  const status = formStatus(schema, read.data);
  // Another provider is set up and this one is not: the platform allows one only (the API decides).
  const excluded = status === "not_set_up" && excludedBy.length > 0;
  const excludedNote = (
    <Alert tone="warn">
      {t("admin.identity.excludedBy", {
        others: excludedBy.join(", "),
        title: bloc.title,
      })}
    </Alert>
  );
  const properties = Object.entries(schema.properties ?? {});
  const required = new Set(schema.required ?? []);
  const shown = [
    ...properties.filter(([name]) => required.has(name)),
    ...properties.filter(
      ([name]) =>
        !required.has(name) &&
        values[name] !== undefined &&
        values[name] !== null &&
        values[name] !== "" &&
        !(
          Array.isArray(values[name]) &&
          (values[name] as unknown[]).length === 0
        ),
    ),
  ];

  // Closing keeps the "Saved" line of a save that went through; it drops what a cancel leaves behind.
  function close() {
    if (form.dirty || form.error) form.reset();
    setEditing(false);
  }

  return (
    <Card
      title={bloc.title}
      action={
        <span className="inline-flex items-center gap-2">
          {status && (
            <Badge tone={status === "configured" ? "ok" : "neutral"}>
              {status === "configured"
                ? t("admin.identity.status.configured")
                : excluded
                  ? t("admin.identity.status.excluded")
                  : t("admin.identity.status.notSetUp")}
            </Badge>
          )}
          <Button
            size="sm"
            onClick={() => setEditing(true)}
            disabled={read.isLoading}
          >
            {status === "not_set_up"
              ? t("admin.identity.setUp")
              : t("admin.identity.edit")}
          </Button>
        </span>
      }
    >
      {bloc.description && (
        <p className="mb-3 line-clamp-2 text-sm text-ink-muted">
          {bloc.description}
        </p>
      )}
      <ReadState lecture={read} quoi={bloc.title} />
      <FormFacts facts={bloc.facts} values={read.data} />
      {status === "not_set_up" &&
        (excluded ? (
          excludedNote
        ) : (
          <p className="text-sm text-ink-muted">
            {t("admin.identity.notSetUpBody")}
          </p>
        ))}
      {status === "configured" && (
        <dl className="divide-y divide-line text-sm">
          {shown.map(([name, prop]) => (
            <div
              key={name}
              className="grid gap-1 py-2 first:pt-0 last:pb-0 sm:grid-cols-[minmax(9rem,14rem)_minmax(0,1fr)] sm:gap-4"
            >
              <dt className="text-ink-muted">{prop.title ?? name}</dt>
              <dd className="min-w-0">
                <SchemaValue
                  prop={prop}
                  value={values[name]}
                  label={prop.title ?? name}
                  root={schema}
                />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {!editing && form.message && !form.error && (
        <p className="mt-2 text-sm" role="status">
          {form.message}
        </p>
      )}
      <Drawer
        open={editing}
        onClose={close}
        title={t("admin.identity.editTitle", { title: bloc.title })}
      >
        {bloc.description && (
          <p className="text-sm text-ink-muted">{bloc.description}</p>
        )}
        {excluded && excludedNote}
        <SchemaForm
          schema={schema as JsonSchema}
          value={values}
          onChange={form.setSaisie}
          disabled={read.isLoading}
          org={org}
        />
        {form.error && <ErrorNote>{form.error}</ErrorNote>}
        <div className="flex gap-2">
          <Button
            tone="primary"
            disabled={!form.dirty || form.missing.length > 0}
            onClick={() =>
              void form.save().then((saved) => {
                if (saved) setEditing(false);
              })
            }
          >
            {t("admin.group.save")}
          </Button>
          <Button onClick={close}>{t("admin.openTokens.cancel")}</Button>
        </div>
      </Drawer>
    </Card>
  );
}
