// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorNote,
  Input,
  ReadState,
} from "@/components/ui";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { MyConnectorSecret, MyConnectorSecretField } from "@/lib/types";

const KEY = ["my-connector-secrets"] as const;

/**
 * One secret a connector's server asks of me (ADR 0278): whether I set it and when, a box to type or replace
 * it, and a way to delete it. The value is typed here and goes to the API once: nothing here ever holds
 * what I typed beyond the box, and no route returns it, so the box is empty again after a save.
 */
function SecretField({
  entry,
  field,
}: {
  entry: MyConnectorSecret;
  field: MyConnectorSecretField;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function save() {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await api.setMyConnectorSecret(
        entry.connector,
        field.name,
        entry.org,
        value,
      );
      setValue("");
      setSaved(true);
      await client.invalidateQueries({ queryKey: KEY });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      className="space-y-2 border-t border-line pt-3 first:border-t-0 first:pt-0"
      data-testid={`secret-${entry.connector}-${field.name}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-ink" data-verbatim>
          {field.title}
        </span>
        {field.set ? (
          <Badge tone="ok">
            {field.updated_at
              ? t("admin.memberSecrets.setOn", {
                  when: relative(field.updated_at),
                })
              : t("admin.memberSecrets.set")}
          </Badge>
        ) : (
          <Badge tone="warn">{t("admin.memberSecrets.notSet")}</Badge>
        )}
      </div>
      {field.description && (
        <p className="text-xs text-ink-muted" data-verbatim>
          {field.description}
        </p>
      )}
      {!field.set && (
        <p className="text-xs text-ink-muted">
          {t("admin.memberSecrets.notSetHint")}
        </p>
      )}
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (value) void save();
        }}
      >
        <Input
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          aria-label={t("admin.memberSecrets.valueFor", { title: field.title })}
          className="max-w-sm"
        />
        <Button
          type="submit"
          size="sm"
          tone="primary"
          disabled={busy || !value}
        >
          {field.set
            ? t("admin.memberSecrets.replace")
            : t("admin.memberSecrets.save")}
        </Button>
        {field.set && (
          <ConfirmedGesture
            question={t("admin.memberSecrets.deleteQuestion", {
              field: field.title,
              connector: entry.connector,
            })}
            confirmer={t("admin.memberSecrets.delete")}
            action={async () => {
              await api.deleteMyConnectorSecret(
                entry.connector,
                field.name,
                entry.org,
              );
              await client.invalidateQueries({ queryKey: KEY });
            }}
          >
            {t("admin.memberSecrets.delete")}
          </ConfirmedGesture>
        )}
      </form>
      {saved && <Alert tone="ok">{t("admin.memberSecrets.saved")}</Alert>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </li>
  );
}

/**
 * My secrets for connectors (ADR 0278): the connectors of my organisations whose server asks each member for
 * a secret of their own (BoondManager's API user token, say), and whether I set each. Next to my linked
 * accounts, which are the other things I hold at a source.
 */
export function MyConnectorSecretsCard({ className }: { className?: string }) {
  const { t } = useMessages();
  const mine = useQuery({
    queryKey: KEY,
    queryFn: () => api.myConnectorSecrets(),
  });
  const items = mine.data?.items ?? [];
  const multiOrg = new Set(items.map((entry) => entry.org)).size > 1;
  return (
    <Card
      title={t("admin.memberSecrets.title")}
      id="connector-secrets"
      className={className}
    >
      <p className="mb-3 text-xs text-ink-muted">
        {t("admin.memberSecrets.intro")}
      </p>
      {mine.isSuccess && items.length === 0 && (
        <p className="text-sm text-ink-muted">
          {t("admin.memberSecrets.none")}
        </p>
      )}
      <div className="space-y-4">
        {items.map((entry) => (
          <section
            key={`${entry.org}/${entry.connector}`}
            data-testid={`connector-secrets-${entry.connector}`}
          >
            <h3 className="mb-2 text-sm font-medium text-ink" data-verbatim>
              {entry.connector}
              {multiOrg ? ` (${entry.org})` : ""}
            </h3>
            <ul className="space-y-3">
              {entry.fields.map((field) => (
                <SecretField key={field.name} entry={entry} field={field} />
              ))}
            </ul>
          </section>
        ))}
      </div>
      <ReadState lecture={mine} quoi={t("admin.memberSecrets.reading")} />
    </Card>
  );
}
