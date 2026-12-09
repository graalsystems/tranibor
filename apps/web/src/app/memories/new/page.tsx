// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Button,
  Card,
  ErrorNote,
  Input,
  Select,
  buttonClasses,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { MemoryStoreCreate } from "@/lib/types";

/**
 * A new organisation memory (rule A, ADR 0265): the form that opened in a drawer over the list, on a page
 * of its own. An organisation administrator names it and says which projects read it, then lands on its
 * page; anyone else is told who creates one.
 */
export default function NewMemoryPage() {
  const { org, me } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const admin = (me?.memberships ?? []).some(
    (m) => m.org === org && !m.project_slug && m.role === "org_admin",
  );
  const projects = useQuery({
    queryKey: ["projects", org, "all"],
    queryFn: () => api.allProjects(org),
    enabled: admin,
  });
  const [form, setForm] = useState<{
    slug: string;
    name: string;
    description: string;
    reach: "org" | "projects";
    chosen: string[];
  }>({ slug: "", name: "", description: "", reach: "org", chosen: [] });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create() {
    setError(null);
    setBusy(true);
    const body: MemoryStoreCreate = {
      slug: form.slug,
      display_name: form.name || form.slug,
      description: form.description || undefined,
      reach: form.reach,
      projects: form.reach === "projects" ? form.chosen : [],
    };
    try {
      const created = await api.createGlobalMemory(org, body);
      await client.invalidateQueries({ queryKey: ["memories", org] });
      router.push(`/memories/${encodeURIComponent(created.slug)}`);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("shell.memories.creationRefused"),
      );
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <OrgPageHeader
        title={t("shell.memories.newOrgMemory")}
        eyebrow={t("shell.memories.title")}
        description={t("shell.memories.createDescription")}
        actions={
          <Link href="/memories" className={buttonClasses("secondary")}>
            {t("shell.memories.allMemories")}
          </Link>
        }
      />
      {!admin ? (
        <ErrorNote>{t("shell.memories.adminOnly")}</ErrorNote>
      ) : (
        <Card>
          <form
            className="max-w-xl space-y-3 text-sm"
            onSubmit={(event) => {
              event.preventDefault();
              void create();
            }}
          >
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.memories.slug")}
              </span>
              <Input
                required
                pattern="^[a-z][a-z0-9-]{1,62}$"
                value={form.slug}
                onChange={(e) => setForm({ ...form, slug: e.target.value })}
                placeholder="security-lessons"
              />
            </label>
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.memories.name")}
              </span>
              <Input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder={t("shell.memories.namePlaceholder")}
              />
            </label>
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.memories.descriptionLabel")}
              </span>
              <Input
                value={form.description}
                onChange={(e) =>
                  setForm({ ...form, description: e.target.value })
                }
              />
            </label>
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("shell.memories.reach")}
              </span>
              <Select
                value={form.reach}
                onChange={(e) =>
                  setForm({
                    ...form,
                    reach: e.target.value as typeof form.reach,
                  })
                }
              >
                <option value="org">{t("shell.memories.everyProject")}</option>
                <option value="projects">
                  {t("shell.memories.someProjects")}
                </option>
              </Select>
            </label>
            {form.reach === "projects" && (
              <fieldset className="space-y-1">
                <legend className="text-xs text-ink-muted">
                  {t("shell.memories.projectsReading")}
                </legend>
                {(projects.data ?? []).map((p) => (
                  <label key={p.slug} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={form.chosen.includes(p.slug)}
                      onChange={(e) =>
                        setForm({
                          ...form,
                          chosen: e.target.checked
                            ? [...form.chosen, p.slug]
                            : form.chosen.filter((s) => s !== p.slug),
                        })
                      }
                    />
                    {p.name ?? p.slug}
                  </label>
                ))}
              </fieldset>
            )}
            <Button type="submit" tone="primary" disabled={busy}>
              {t("shell.memories.create")}
            </Button>
            {error && <ErrorNote>{error}</ErrorNote>}
          </form>
        </Card>
      )}
    </div>
  );
}
