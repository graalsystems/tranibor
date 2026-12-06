// SPDX-License-Identifier: Apache-2.0
"use client";

import { useRecordVisit } from "@/lib/use-recents";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { UpdateCheck, VersionGate } from "@/components/skills/gate";
import { SkillPreview, SkillRaw } from "@/components/skills/skill-contents";
import {
  Breadcrumbs,
  Card,
  Empty,
  ErrorNote,
  Select,
  Tabs,
  tabClasses,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { relative } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/**
 * A skill: its versions, the files of each (a Preview that reads them for a person, a Raw view that
 * shows them as stored, OR-1204-09), and the agents that carry it. Shown by its page
 * (`/skills/<slug>`), and by the skills list for a skill whose slug a console page took (S55-18).
 */
export function SkillView({ slug }: { slug: string }) {
  const { t } = useMessages();
  const { org, me } = useSession();
  const client = useQueryClient();
  const skill = useQuery({
    queryKey: ["skill", org, slug],
    queryFn: () => api.skill(org, slug),
  });
  useRecordVisit("skill", `/skills/${slug}`, skill.data?.slug);
  const [chosen, setChosen] = useState<number | null>(null);
  const versionNumber = chosen ?? skill.data?.latest_version ?? null;
  const version = useQuery({
    queryKey: ["skill-version", org, slug, versionNumber],
    queryFn: () => api.skillVersion(org, slug, versionNumber ?? 1),
    enabled: versionNumber !== null,
  });
  const [picked, setPicked] = useState<string | null>(null);
  const [mode, setMode] = useState<"preview" | "raw">("preview");
  if (skill.error) return <ErrorNote>{String(skill.error)}</ErrorNote>;
  if (!skill.data) return <Empty>{t("agents.skill.reading")}</Empty>;
  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/skills", label: t("agents.composition.skills") },
          { label: <span data-verbatim>{skill.data.slug}</span> },
        ]}
      />
      <OrgPageHeader
        title={<span data-verbatim>{skill.data.slug}</span>}
        eyebrow={`${t("agents.definition.version")} ${skill.data.latest_version}`}
        description={skill.data.description || undefined}
      />
      {version.data && (
        <Card
          title={t("agents.skill.gateOf", { version: version.data.version })}
        >
          <VersionGate
            org={org}
            slug={slug}
            version={version.data}
            me={me?.email}
            onChanged={() => {
              void client.invalidateQueries({ queryKey: ["skill", org, slug] });
              void client.invalidateQueries({
                queryKey: ["skill-version", org, slug],
              });
            }}
          />
          {version.data.source && (
            <div className="mt-3 border-t border-line pt-3">
              <UpdateCheck org={org} slug={slug} />
            </div>
          )}
        </Card>
      )}
      <Card
        title={t("agents.skill.content")}
        action={
          (skill.data.versions ?? []).length > 1 ? (
            <label className="flex items-center gap-2 text-xs">
              <span className="text-ink-muted">
                {t("agents.definition.version")}
              </span>
              <Select
                aria-label={t("agents.skill.versionToSee")}
                className="w-auto"
                value={versionNumber ?? ""}
                onChange={(e) => setChosen(Number(e.target.value))}
              >
                {[...(skill.data.versions ?? [])]
                  .sort((a, b) => b.version - a.version)
                  .map((v) => (
                    <option key={v.version} value={v.version}>
                      v{v.version}
                    </option>
                  ))}
              </Select>
            </label>
          ) : undefined
        }
      >
        {!version.data ? (
          <p className="text-sm text-ink-muted">
            {t("agents.skill.readingFiles")}
          </p>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-end justify-between gap-2">
              <Tabs aria-label={t("agents.skill.mode")} className="gap-4">
                {(["preview", "raw"] as const).map((each) => (
                  <button
                    key={each}
                    type="button"
                    aria-pressed={mode === each}
                    className={tabClasses(mode === each)}
                    onClick={() => setMode(each)}
                  >
                    {t(each === "preview" ? "agents.skill.preview" : "agents.skill.raw")}
                  </button>
                ))}
              </Tabs>
              <p className="text-xs text-ink-muted">
                {version.data.digest.slice(0, 23)}…
                {version.data.created_by ? ` · ${version.data.created_by}` : ""}
                {version.data.created_at
                  ? ` · ${relative(version.data.created_at)}`
                  : ""}
              </p>
            </div>
            {mode === "preview" ? (
              <SkillPreview
                files={version.data.files ?? {}}
                onOpen={(path) => {
                  setPicked(path);
                  setMode("raw");
                }}
              />
            ) : (
              <SkillRaw
                files={version.data.files ?? {}}
                selected={picked}
                onSelect={setPicked}
              />
            )}
          </div>
        )}
      </Card>
      <Card title={t("agents.skill.carriedBy")}>
        {(skill.data.used_by ?? []).length === 0 ? (
          <p className="text-sm text-ink-muted">{t("agents.skill.noAgent")}</p>
        ) : (
          <ul className="flex flex-wrap gap-3 text-sm">
            {(skill.data.used_by ?? []).map((agent) => (
              <li key={agent}>
                <Link
                  href={`/agents/${agent.split("@")[0]}`}
                  className="underline"
                >
                  {agent}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
