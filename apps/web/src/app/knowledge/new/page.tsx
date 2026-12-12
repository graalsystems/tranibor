// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Breadcrumbs,
  Card,
  ErrorNote,
  Input,
  Select,
  buttonClasses,
} from "@/components/ui";
import { KnowledgeIndexFields } from "@/components/knowledge-index-fields";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  NO_INDEX_FIELDS,
  SEARCH_LANGUAGES,
  indexConfigOf,
  languageLabel,
  type IndexFields,
  type SearchLanguage,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import type { KnowledgeBaseCreate } from "@/lib/types";

/** `/knowledge/new` is this page: a base of that slug could never be opened. */
const RESERVED_SLUGS: readonly string[] = ["new"];

interface Form {
  slug: string;
  name: string;
  description: string;
  scope: "org" | "projects" | "groups";
  members: string;
  chosen: string[];
  serving_mode: "files" | "index";
  /** Where the index is (ADR 0291): the platform's own, or a window on an external one. */
  where: "builtin" | "external";
  language: SearchLanguage;
  index: IndexFields;
}

const EMPTY: Form = {
  slug: "",
  name: "",
  description: "",
  scope: "org",
  members: "",
  chosen: [],
  serving_mode: "files",
  where: "builtin",
  language: "simple",
  index: NO_INDEX_FIELDS,
};

/**
 * A new knowledge base, on a page of its own (rule A of the console's lists, ADR 0265): the list
 * no longer folds a creation form under its table. Creating opens the base, where its documents and
 * sources are added.
 */
export default function NewKnowledgeBasePage() {
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
  });
  const [form, setForm] = useState<Form>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function create() {
    setError(null);
    if (RESERVED_SLUGS.includes(form.slug)) {
      setError(t("shell.knowledge.slugReserved", { slug: form.slug }));
      return;
    }
    const external = form.where === "external";
    if (external && (!form.index.connector || !form.index.project.trim())) {
      setError(t("shell.knowledge.externalIncomplete"));
      return;
    }
    const members = form.members
      .split(",")
      .map((m) => m.trim())
      .filter(Boolean);
    const body: KnowledgeBaseCreate = {
      slug: form.slug,
      name: form.name || form.slug,
      ...(form.description.trim()
        ? { description: form.description.trim() }
        : {}),
      scope: form.scope,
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
      projects: form.scope === "projects" ? form.chosen : [],
      groups: form.scope === "groups" ? members : [],
    };
    setBusy(true);
    try {
      const created = await api.createKnowledgeBase(org, body);
      await client.invalidateQueries({ queryKey: ["knowledge", org] });
      router.push(`/knowledge/${encodeURIComponent(created.slug)}`);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("shell.knowledge.creationRefused"),
      );
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/knowledge", label: t("shell.knowledge.title") },
          { label: t("shell.knowledge.create") },
        ]}
      />
      <OrgPageHeader
        title={t("shell.knowledge.create")}
        description={t(
          form.where === "external"
            ? "shell.knowledge.createIntroExternal"
            : "shell.knowledge.createIntro",
        )}
      />
      <Card>
        <form
          className="grid gap-3 text-sm sm:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault();
            void create();
          }}
        >
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.slug")}
            </span>
            <Input
              required
              pattern="^[a-z][a-z0-9-]{1,62}$"
              value={form.slug}
              onChange={(e) => setForm({ ...form, slug: e.target.value })}
              placeholder="architecture-framework"
            />
          </label>
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.name")}
            </span>
            <Input
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder={t("shell.knowledge.namePlaceholder")}
            />
          </label>
          <label className="space-y-1 sm:col-span-2">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.description")}
            </span>
            <Input
              maxLength={2000}
              value={form.description}
              onChange={(e) =>
                setForm({ ...form, description: e.target.value })
              }
            />
          </label>
          <fieldset
            className="space-y-2 sm:col-span-2"
            data-testid="knowledge-where"
          >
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
          {form.where === "external" && (
            <div className="space-y-3 sm:col-span-2">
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
          )}
          {form.where === "builtin" && (
            <label className="space-y-1 sm:col-span-2">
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
          )}
          <label className="space-y-1">
            <span className="text-xs text-ink-muted">
              {t("shell.knowledge.scope")}
            </span>
            <Select
              value={form.scope}
              onChange={(e) =>
                setForm({ ...form, scope: e.target.value as Form["scope"] })
              }
            >
              <option value="org">{t("shell.knowledge.scopeOrg")}</option>
              <option value="projects">
                {t("shell.knowledge.scopeProjects")}
              </option>
              <option value="groups">{t("shell.knowledge.scopeGroups")}</option>
            </Select>
          </label>
          {form.where === "builtin" && (
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.knowledge.servedAs")}
              </span>
              <Select
                value={form.serving_mode}
                onChange={(e) =>
                  setForm({
                    ...form,
                    serving_mode: e.target.value as Form["serving_mode"],
                  })
                }
              >
                <option value="files">
                  {t("shell.knowledge.servedFiles")}
                </option>
                <option value="index">
                  {t("shell.knowledge.servedIndex")}
                </option>
              </Select>
            </label>
          )}
          {form.scope === "projects" && (
            <fieldset className="space-y-1 sm:col-span-2">
              <legend className="text-xs text-ink-muted">
                {t("shell.knowledge.projectsServed")}
              </legend>
              {(projects.data?.items ?? []).map((p) => (
                <label key={p.slug} className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.chosen.includes(p.slug)}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        chosen: e.target.checked
                          ? [...form.chosen, p.slug]
                          : form.chosen.filter((c) => c !== p.slug),
                      })
                    }
                  />
                  <span>
                    {p.name}{" "}
                    <span className="font-mono text-xs text-ink-muted">
                      {p.slug}
                    </span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          {form.scope === "groups" && (
            <label className="space-y-1 sm:col-span-2">
              <span className="text-xs text-ink-muted">
                {t("shell.knowledge.idpGroups")}
              </span>
              <Input
                required
                value={form.members}
                onChange={(e) => setForm({ ...form, members: e.target.value })}
              />
            </label>
          )}
          <p className="text-xs text-ink-muted sm:col-span-2">
            {t("shell.knowledge.projectOwn")}
          </p>
          {error && (
            <div className="sm:col-span-2">
              <ErrorNote>{error}</ErrorNote>
            </div>
          )}
          <div className="flex items-center gap-2 sm:col-span-2">
            <button
              type="submit"
              disabled={
                busy ||
                (form.scope === "projects" && form.chosen.length === 0) ||
                (form.where === "external" && !form.index.connector)
              }
              className={buttonClasses("primary")}
            >
              {t("shell.knowledge.createButton")}
            </button>
            <Link href="/knowledge" className={buttonClasses("secondary")}>
              {t("partsA.common.cancel")}
            </Link>
          </div>
        </form>
      </Card>
    </div>
  );
}
