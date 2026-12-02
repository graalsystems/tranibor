// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import {
  Button,
  Card,
  Drawer,
  Empty,
  ErrorNote,
  Input,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import {
  alsoServedToProject,
  ownedByProject,
  servedToProject,
  statusSummary,
} from "@/lib/knowledge";
import { useSession } from "@/lib/session";
import type { KnowledgeBase } from "@/lib/types";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/**
 * A project's knowledge (S39-14): what its runs are served — the bases scoped to it, then the
 * organisation-wide ones, read-only from here. A base created here is scoped to this project by
 * construction: there is no scope to choose. The organisation's registry stays at `/knowledge`.
 */
export default function ProjectKnowledgePage({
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
  // Same key as the registry and the agent builder: one request for all three.
  const bases = useQuery({
    queryKey: ["knowledge", org],
    queryFn: () => api.knowledgeBases(org),
  });
  // An organisation administrator, or an owner of this project: both may create a base for it.
  const canCreate = (me?.memberships ?? []).some(
    (m) =>
      m.org === org &&
      ((!m.project_slug && m.role === "org_admin") ||
        (m.project_slug === slug && m.role === "project_owner")),
  );
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<{
    slug: string;
    name: string;
    description: string;
    serving_mode: "files" | "index";
  }>({
    slug: "",
    name: "",
    description: "",
    serving_mode: "files",
  });
  const [error, setError] = useState<string | null>(null);
  const name = project.data?.name ?? slug;

  async function create() {
    setError(null);
    try {
      const created = await api.createProjectKnowledgeBase(slug, {
        slug: form.slug,
        name: form.name || form.slug,
        description: form.description || undefined,
        serving_mode: form.serving_mode,
      });
      await client.invalidateQueries({ queryKey: ["knowledge", org] });
      setOpen(false);
      router.push(
        `/p/${encodeURIComponent(slug)}/knowledge/${created?.slug ?? form.slug}`,
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("project.knowledgePage.refused"),
      );
    }
  }

  const served = (bases.data ?? []).filter((b) => servedToProject(b, slug));
  const own = served.filter((b) => ownedByProject(b, slug));
  const shared = served.filter((b) => b.scope === "org");
  const alsoServed = served.filter((b) => alsoServedToProject(b, slug));
  return (
    <div className="space-y-6">
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("project.knowledgePage.intro", { name })}
      </p>
      <Card
        title={t("project.knowledgePage.own")}
        action={
          canCreate ? (
            <Button tone="primary" onClick={() => setOpen(true)}>
              {t("project.knowledgePage.new")}
            </Button>
          ) : undefined
        }
      >
        {bases.error ? (
          <ErrorNote>{String(bases.error)}</ErrorNote>
        ) : !bases.data ? (
          <p className="text-sm text-ink-muted">
            {t("project.knowledgePage.reading")}
          </p>
        ) : own.length === 0 ? (
          <Empty title={t("project.knowledgePage.noOwnTitle")}>
            {canCreate
              ? t("project.knowledgePage.createOne")
              : t("project.knowledgePage.askOwner")}
          </Empty>
        ) : (
          <BaseTable bases={own} slug={slug} testId="project-knowledge-own" />
        )}
      </Card>
      {alsoServed.length > 0 && (
        <Card title={t("project.knowledgePage.also")}>
          <BaseTable
            bases={alsoServed}
            slug={slug}
            testId="project-knowledge-also"
          />
          <p className="mt-3 text-xs text-ink-muted">
            {t("project.knowledgePage.alsoNote")}
          </p>
        </Card>
      )}
      <Card title={t("project.knowledgePage.shared")}>
        {!bases.data ? (
          <p className="text-sm text-ink-muted">
            {t("project.knowledgePage.reading")}
          </p>
        ) : shared.length === 0 ? (
          <Empty title={t("project.knowledgePage.nothingShared")}>
            {t("project.knowledgePage.noOrgBase")}
          </Empty>
        ) : (
          <BaseTable
            bases={shared}
            slug={slug}
            testId="project-knowledge-shared"
          />
        )}
        <p className="mt-3 text-xs text-ink-muted">
          {rich(t("project.knowledgePage.curated"), {
            registry: (
              <Link href="/knowledge" className="underline">
                {t("project.knowledgePage.registry")}
              </Link>
            ),
          })}
        </p>
      </Card>
      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        title={t("project.knowledgePage.new")}
      >
        <form
          className="space-y-3 text-sm"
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
            />
          </label>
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
              onChange={(e) =>
                setForm({ ...form, description: e.target.value })
              }
            />
          </label>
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
              <option value="files">{t("project.knowledgePage.files")}</option>
              <option value="index">{t("project.knowledgePage.index")}</option>
            </Select>
          </label>
          <Button type="submit" tone="primary">
            {t("project.knowledgePage.create")}
          </Button>
          {error && <ErrorNote>{error}</ErrorNote>}
        </form>
      </Drawer>
    </div>
  );
}

function BaseTable({
  bases,
  slug,
  testId,
}: {
  bases: KnowledgeBase[];
  slug: string;
  testId: string;
}) {
  const { t } = useMessages();
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm" data-testid={testId}>
        <thead className="text-left text-xs text-ink-muted">
          <tr>
            <th className="py-1 font-normal">
              {t("project.knowledgePage.base")}
            </th>
            <th className="py-1 font-normal">
              {t("project.knowledgePage.servedAs")}
            </th>
            <th className="py-1 font-normal">
              {t("project.knowledgePage.documents")}
            </th>
          </tr>
        </thead>
        <tbody>
          {bases.map((base) => (
            <tr
              key={base.slug}
              className={`border-t border-line ${base.status !== "active" ? "opacity-60" : ""}`}
            >
              <td className="py-2">
                <Link
                  href={`/p/${encodeURIComponent(slug)}/knowledge/${base.slug}`}
                  className="font-medium hover:underline"
                >
                  {base.name}
                </Link>
                <p className="font-mono text-xs text-ink-muted">
                  {base.slug}
                  {base.status !== "active" && ` · ${base.status}`}
                </p>
              </td>
              <td className="text-xs">{base.serving_mode}</td>
              <td className="text-xs">
                {statusSummary(base.documents_by_status)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
