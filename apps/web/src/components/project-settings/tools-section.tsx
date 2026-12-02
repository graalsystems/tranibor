// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { SettingsSection } from "@/components/project-settings/section";
import { ToolScriptsCard } from "@/components/project-settings/tool-scripts-card";
import { Button, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { eur } from "@/lib/format";
import { useProjectConfigPatch } from "@/lib/project-config";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/** The tools an agent of this project may call. */
export function ToolsSection({ slug }: { slug: string }) {
  const tools = useQuery({
    queryKey: ["project-tools", slug],
    queryFn: () => api.projectTools(slug),
  });
  const client = useQueryClient();
  const { t } = useMessages();
  const { patch, pending, message, error } = useProjectConfigPatch(slug);
  const [edit, setEdit] = useState<{ all: boolean; names: string[] } | null>(
    null,
  );
  const current = {
    all: tools.data?.allows_all ?? false,
    names: (tools.data?.tools ?? [])
      .filter((tool) => tool.allowed)
      .map((tool) => tool.name),
  };
  const choice = edit ?? current;
  const dirty =
    edit !== null &&
    (edit.all !== current.all ||
      JSON.stringify([...edit.names].sort()) !==
        JSON.stringify([...current.names].sort()));
  async function save() {
    // `*` is explicit: it opens whatever the catalogue opens to this project, now and later.
    const saved = await patch(
      { tools: choice.all ? ["*"] : choice.names },
      { saved: t("project.tools.saved") },
    );
    if (saved) {
      setEdit(null);
      await client.invalidateQueries({ queryKey: ["project-tools", slug] });
    }
  }
  return (
    <SettingsSection
      id="tools"
      title={t("project.tools.title")}
      lead={t("project.tools.lead")}
    >
      <Card title={t("project.tools.catalogue")}>
        {(tools.data?.tools ?? []).length === 0 ? (
          <Empty>{t("project.tools.none")}</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table>
              <thead>
                <tr>
                  <th>{t("project.tools.tool")}</th>
                  <th>{t("project.tools.provider")}</th>
                  <th>{t("project.tools.openTo")}</th>
                  <th>{t("project.tools.perCall")}</th>
                  <th>{t("project.tools.thisProject")}</th>
                </tr>
              </thead>
              <tbody>
                {(tools.data?.tools ?? []).map((tool) => (
                  <tr key={tool.name}>
                    <td>
                      <span className="font-mono text-xs">{tool.name}</span>
                      <p className="text-xs text-ink-muted">
                        {tool.description}
                      </p>
                    </td>
                    <td className="text-xs">
                      {tool.provider}
                      {tool.source === "mcp"
                        ? t("project.tools.remoteMcp")
                        : ""}
                      {tool.needs_credential
                        ? t("project.tools.platformKey")
                        : t("project.tools.noKey")}
                    </td>
                    <td className="text-xs">
                      {(tool.groups ?? []).join(", ") ||
                        t("project.tools.everyone")}
                    </td>
                    <td className="text-xs">{eur(tool.price_eur ?? 0)}</td>
                    <td className="text-xs">
                      <label className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          aria-label={t("project.tools.allow", {
                            name: tool.name,
                          })}
                          checked={
                            choice.all || choice.names.includes(tool.name)
                          }
                          disabled={choice.all}
                          onChange={(e) =>
                            setEdit({
                              all: false,
                              names: e.target.checked
                                ? [...choice.names, tool.name]
                                : choice.names.filter((n) => n !== tool.name),
                            })
                          }
                        />
                        {choice.all
                          ? t("project.tools.everything")
                          : choice.names.includes(tool.name)
                            ? t("project.tools.allowed")
                            : t("project.tools.no")}
                      </label>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {(tools.data?.tools ?? []).length > 0 && (
          <div className="mt-3 space-y-2">
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={choice.all}
                onChange={(e) =>
                  setEdit({ all: e.target.checked, names: choice.names })
                }
              />
              {rich(t("project.tools.openAll"), {
                star: <span className="font-mono">*</span>,
              })}
            </label>
            <div className="flex flex-wrap items-center justify-end gap-3">
              {message && (
                <p className="text-sm text-ok" role="status">
                  {message}
                </p>
              )}
              {error && <ErrorNote>{error}</ErrorNote>}
              <Button
                tone="primary"
                disabled={!dirty || pending}
                onClick={() => void save()}
              >
                {t("project.tools.save")}
              </Button>
            </div>
          </div>
        )}
        <p className="mt-2 text-xs text-ink-muted">
          {rich(t("project.tools.groupsReadOnly"), {
            groups: <code>groups</code>,
            grant: <code>tools:grant</code>,
          })}
        </p>
      </Card>
      <ToolScriptsCard slug={slug} />
    </SettingsSection>
  );
}
