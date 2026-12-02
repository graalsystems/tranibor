// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useState } from "react";
import { InstallDrawer } from "@/components/catalogue/install-drawer";
import { ProjectFilter } from "@/components/catalogue/project-filter";
import { settingsHref } from "@/components/project-settings/groups";
import { projectRows, type ProjectRow } from "@/lib/connector-catalogue";
import type { ConnectorCatalogueEntry } from "@/lib/types";
import { useMessages } from "@/lib/i18n";

/**
 * Where a project connector type is configured, and where the caller may configure it (ADR 0074).
 * The catalogue's card holds one button whatever the number of projects; the list of projects lives
 * here, split in two, sorted and filterable. Each link opens the project's Connections settings,
 * where the connector is actually configured: nothing is written from this panel.
 */
export function ProjectConnectorDrawer({
  entry,
  onClose,
}: {
  entry: ConnectorCatalogueEntry;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const [filter, setFilter] = useState("");
  const total = new Set([
    ...entry.configured_in,
    ...entry.can.configure_projects,
  ]).size;
  const { configured, notConfigured } = projectRows(entry, filter);
  return (
    <InstallDrawer
      title={entry.display}
      onClose={onClose}
      verb={t("assistants.catalogue.projectsFor")}
    >
      <div className="space-y-4 text-sm">
        <p className="text-ink-muted">
          {t("assistants.catalogue.configuredInSettings")}
        </p>
        <ProjectFilter total={total} value={filter} onChange={setFilter} />
        <Group
          id="configured"
          title={t("assistants.catalogue.configured")}
          rows={configured}
          verb={t("assistants.catalogue.settings")}
          label={(slug) =>
            t("assistants.catalogue.settingsOf", { project: slug })
          }
          empty={t("assistants.catalogue.inNoProject")}
        />
        <Group
          id="not-configured"
          title={t("assistants.catalogue.notConfigured")}
          rows={notConfigured}
          verb={t("assistants.catalogue.configure")}
          label={(slug) =>
            t("assistants.catalogue.configureIn", { project: slug })
          }
          empty={
            entry.can.configure_projects.length === 0
              ? t("assistants.catalogue.youConfigureNone")
              : t("assistants.catalogue.nowhereElse")
          }
        />
      </div>
    </InstallDrawer>
  );
}

function Group({
  id,
  title,
  rows,
  verb,
  label,
  empty,
}: {
  id: string;
  title: string;
  rows: ProjectRow[];
  verb: string;
  /** The link's accessible name: its verb alone would repeat on every row. */
  label: (slug: string) => string;
  empty: string;
}) {
  return (
    <section
      aria-labelledby={`projects-${id}`}
      className="space-y-2"
      data-testid={`projects-${id}`}
    >
      <h3
        id={`projects-${id}`}
        className="text-xs font-semibold text-ink-muted"
      >
        {title} ({rows.length})
      </h3>
      {rows.length === 0 ? (
        <p className="text-ink-muted">{empty}</p>
      ) : (
        <ul className="divide-y divide-line rounded border border-line">
          {rows.map((row) => (
            <li
              key={row.slug}
              className="flex items-center justify-between gap-3 px-3 py-1.5"
            >
              <span className="min-w-0 truncate" data-verbatim>
                {row.slug}
              </span>
              {row.canConfigure && (
                <Link
                  href={settingsHref(row.slug, "connections")}
                  aria-label={label(row.slug)}
                  className="shrink-0 text-sm underline pointer-coarse:min-h-11 pointer-coarse:inline-flex pointer-coarse:items-center"
                >
                  {verb}
                </Link>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
