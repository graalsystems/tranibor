// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNote, Field, Input, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { KnowledgeBase } from "@/lib/types";

/** The API's bounds (`KnowledgeBasePatch`): the form stops typing where the server would refuse. */
const NAME_MAX = 200;
const DESCRIPTION_MAX = 2000;

/**
 * A knowledge base's own properties under its title (owner request, 2026-12-22: "the page does not let one
 * edit a knowledge base's name or description"): its description, and for whoever may edit the base an Edit
 * button that opens the name and the description in place. The slug is the base's address and stays.
 * An empty description is sent as `null`, which removes it. The other settings live where they act: the
 * serving mode on the overview, the index and its language on the Index tab, the reach on Access.
 */
export function KnowledgeProperties({
  org,
  base,
  canEdit,
}: {
  org: string;
  base: KnowledgeBase;
  canEdit: boolean;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(base.name);
  const [description, setDescription] = useState(base.description ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function open() {
    setName(base.name);
    setDescription(base.description ?? "");
    setError(null);
    setEditing(true);
  }

  async function save() {
    setError(null);
    setBusy(true);
    try {
      await api.updateKnowledgeBase(org, base.slug, {
        name: name.trim() || base.name,
        description: description.trim() || null,
      });
      await Promise.all([
        client.invalidateQueries({
          queryKey: ["knowledge-base", org, base.slug],
        }),
        client.invalidateQueries({ queryKey: ["knowledge", org] }),
      ]);
      setEditing(false);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("partsA.common.Refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  if (editing)
    return (
      <form
        className="max-w-3xl space-y-3"
        aria-label={t("partsA.knowledgeProperties.edit")}
        data-testid="knowledge-properties-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) void save();
        }}
      >
        <Field
          label={t("partsA.knowledgeProperties.name")}
          hint={t("partsA.knowledgeProperties.slugHint", { slug: base.slug })}
        >
          {(field) => (
            <Input
              {...field}
              value={name}
              maxLength={NAME_MAX}
              required
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        <Field
          label={t("partsA.knowledgeProperties.description")}
          hint={t("partsA.knowledgeProperties.descriptionHint")}
        >
          {(field) => (
            <Textarea
              {...field}
              rows={3}
              maxLength={DESCRIPTION_MAX}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          )}
        </Field>
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="flex gap-2">
          <Button type="submit" tone="primary" disabled={busy || !name.trim()}>
            {t("partsA.knowledgeProperties.save")}
          </Button>
          <Button onClick={() => setEditing(false)} disabled={busy}>
            {t("partsA.knowledgeProperties.cancel")}
          </Button>
        </div>
      </form>
    );
  return (
    <div
      className="flex flex-wrap items-start gap-x-3 gap-y-2"
      data-testid="knowledge-properties"
    >
      <p
        className="min-w-0 max-w-3xl flex-1 basis-64 text-sm text-ink-muted"
        data-testid="knowledge-description"
      >
        {base.description || t("partsA.knowledgeProperties.noDescription")}
      </p>
      {canEdit && (
        <div className="ml-auto">
          <Button size="sm" onClick={open}>
            {t("partsA.knowledgeProperties.edit")}
          </Button>
        </div>
      )}
    </div>
  );
}
