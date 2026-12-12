// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { KnowledgeIndexFields } from "@/components/knowledge-index-fields";
import { Button, Card, ErrorNote, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  NO_INDEX_FIELDS,
  SEARCH_LANGUAGES,
  indexConfigOf,
  isOrgAdminOf,
  languageLabel,
  managesKnowledgeOf,
  type IndexFields,
  type SearchLanguage,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";

/** `/p/<slug>/knowledge/new` is this page: a base of that slug could never be opened from the project. */
const RESERVED_SLUGS: readonly string[] = ["new"];

/**
 * A new knowledge base for one project (S39-14; rule A, ADR 0265 §4): the creation page of the project's
 * knowledge list. The base is scoped to this project by construction, so there is no scope to choose;
 * once created, its page opens. For an organisation administrator or an owner of the project.
 *
 * "Where is the index?" (ADR 0291, S93-08): a built-in base takes a search language; a window on an external
 * index is offered only to an organisation administrator, because its connector holds a key that may read as
 * any person (the API answers 403 to anyone else). The session knows the role (`isOrgAdminOf`), so the choice
 * is hidden from an owner who could not use it and replaced by a sentence that says why.
 */
export default function NewProjectKnowledgePage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { me, org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const project = useQuery({
    queryKey: ["project", slug],
    queryFn: () => api.project(slug),
  });
  const [form, setForm] = useState<{
    slug: string;
    name: string;
    description: string;
    serving_mode: "files" | "index";
    where: "builtin" | "external";
    language: SearchLanguage;
    index: IndexFields;
  }>({
    slug: "",
    name: "",
    description: "",
    serving_mode: "files",
    where: "builtin",
    language: "simple",
    index: NO_INDEX_FIELDS,
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const name = project.data?.name ?? slug;
  const back = `/p/${encodeURIComponent(slug)}/knowledge`;
  if (!managesKnowledgeOf(me?.memberships ?? [], org, slug))
    return <ErrorNote>{t("project.knowledgePage.askOwner")}</ErrorNote>;
  const reserved = RESERVED_SLUGS.includes(form.slug);
  const administrator = isOrgAdminOf(me?.memberships ?? [], org);
  const external = administrator && form.where === "external";

  async function create() {
    if (reserved) return;
    setError(null);
    if (external && (!form.index.connector || !form.index.project.trim())) {
      setError(t("shell.knowledge.externalIncomplete"));
      return;
    }
    setBusy(true);
    try {
      const created = await api.createProjectKnowledgeBase(slug, {
        slug: form.slug,
        name: form.name || form.slug,
        description: form.description || undefined,
        // An external base is read through its index: `files` does not exist for it.
        serving_mode: external ? "index" : form.serving_mode,
        ...(external
          ? {
              index_backend: "external" as const,
              index_connector: form.index.connector,
              index_config: indexConfigOf(form.index),
            }
          : form.language !== "simple"
            ? { language: form.language }
            : {}),
      });
      await client.invalidateQueries({ queryKey: ["knowledge", org] });
      router.push(`${back}/${encodeURIComponent(created?.slug ?? form.slug)}`);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("project.knowledgePage.refused"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={t("project.knowledgePage.new")}>
      <form
        className="max-w-xl space-y-3 text-sm"
        aria-label={t("project.knowledgePage.new")}
        onSubmit={(event) => {
          event.preventDefault();
          void create();
        }}
      >
        <p className="text-ink-muted">
          {t("project.knowledgePage.servedOnly", { name })}
        </p>
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.knowledgePage.slug")}
          </span>
          <Input
            required
            pattern="^[a-z][a-z0-9-]{1,62}$"
            value={form.slug}
            onChange={(e) => setForm({ ...form, slug: e.target.value })}
            placeholder="runbooks"
            aria-invalid={reserved || undefined}
          />
        </label>
        {reserved && (
          <ErrorNote>
            {t("project.knowledgePage.slugReserved", { slug: form.slug })}
          </ErrorNote>
        )}
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.knowledgePage.name")}
          </span>
          <Input
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="Runbooks"
          />
        </label>
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">
            {t("project.knowledgePage.description")}
          </span>
          <Input
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </label>
        {administrator ? (
          <fieldset className="space-y-2" data-testid="knowledge-where">
            <legend className="text-xs text-ink-muted">
              {t("shell.knowledge.where")}
            </legend>
            {(["builtin", "external"] as const).map((where) => (
              <label key={where} className="flex items-center gap-2">
                <input
                  type="radio"
                  name="where"
                  value={where}
                  checked={form.where === where}
                  onChange={() => setForm({ ...form, where })}
                />
                <span>
                  {t(
                    where === "builtin"
                      ? "shell.knowledge.whereBuiltin"
                      : "shell.knowledge.whereExternal",
                  )}
                </span>
              </label>
            ))}
            <p className="text-xs text-ink-muted">
              {t("shell.knowledge.whereHelp")}
            </p>
          </fieldset>
        ) : (
          <p
            className="text-xs text-ink-muted"
            data-testid="knowledge-external-admin-only"
          >
            {t("project.knowledgePage.externalAdminOnly")}{" "}
            <Link href="/knowledge" className="underline">
              {t("shell.knowledge.title")}
            </Link>
          </p>
        )}
        {external ? (
          <div className="space-y-3">
            <p className="text-sm" data-testid="knowledge-external-what">
              {t("shell.knowledge.externalWhat")}{" "}
              <strong className="font-medium">
                {t("shell.knowledge.externalPermissions")}
              </strong>
            </p>
            <KnowledgeIndexFields
              org={org}
              value={form.index}
              onChange={(index) => setForm({ ...form, index })}
            />
          </div>
        ) : (
          <>
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("project.knowledgePage.servedAs")}
              </span>
              <Select
                value={form.serving_mode}
                onChange={(e) =>
                  setForm({
                    ...form,
                    serving_mode: e.target.value as typeof form.serving_mode,
                  })
                }
              >
                <option value="files">
                  {t("project.knowledgePage.files")}
                </option>
                <option value="index">
                  {t("project.knowledgePage.index")}
                </option>
              </Select>
            </label>
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.knowledge.language")}
              </span>
              <Select
                value={form.language}
                onChange={(e) =>
                  setForm({
                    ...form,
                    language: e.target.value as SearchLanguage,
                  })
                }
              >
                {SEARCH_LANGUAGES.map((language) => (
                  <option key={language} value={language}>
                    {languageLabel(language)}
                  </option>
                ))}
              </Select>
              <span className="block text-xs text-ink-muted">
                {t("shell.knowledge.languageHelp")}
              </span>
            </label>
          </>
        )}
        <div className="flex items-center gap-3">
          <Button type="submit" tone="primary" disabled={busy || reserved}>
            {t("project.knowledgePage.create")}
          </Button>
          <Link href={back}>{t("project.knowledgePage.back")}</Link>
        </div>
        {error && <ErrorNote>{error}</ErrorNote>}
      </form>
    </Card>
  );
}
