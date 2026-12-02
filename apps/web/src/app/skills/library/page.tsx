// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  CatalogueCard,
  CatalogueGrid,
} from "@/components/catalogue/catalogue-grid";
import { CatalogueFacets } from "@/components/catalogue/facets";
import { InstallDrawer } from "@/components/catalogue/install-drawer";
import { useEgressGuard } from "@/components/egress/egress-provider";
import { RiskBadge } from "@/components/skills/gate";
import { SkillTabs } from "@/components/skills/tabs";
import { Badge, Button, ErrorNote, ReadState } from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  categoriesOf,
  NO_FILTERS,
  stars,
  type CatalogueFilters,
} from "@/lib/catalogue";
import {
  confirmationLines,
  filterSkillEntries,
  installAction,
} from "@/lib/skill-catalogue";
import { useSession } from "@/lib/session";
import type { SkillCatalogueEntry } from "@/lib/types";
import { skillHref } from "@/lib/skill-slug";

const TOGGLES: Array<{ key: string; label: MessageKey }> = [
  { key: "bundled", label: "agents.library.bundledOnly" },
  { key: "permissive", label: "agents.library.permissiveOnly" },
  { key: "lowrisk", label: "agents.library.hideHighRisk" },
];

/**
 * The catalogue of default skills (ADR 0065): the most used skills of public repositories, at pinned
 * commits. An entry is an offer. Installing one publishes an ordinary skill through the supply-chain
 * gate, which runs again: the risk shown is what it said when the catalogue was generated.
 */
export default function SkillCataloguePage() {
  const { t } = useMessages();
  const { org } = useSession();
  const catalogue = useQuery({
    queryKey: ["skill-catalogue", org],
    queryFn: () => api.skillCatalogue(org),
  });
  const [filters, setFilters] = useState<CatalogueFilters>(NO_FILTERS);
  const [installing, setInstalling] = useState<SkillCatalogueEntry | null>(
    null,
  );
  const entries = catalogue.data?.entries ?? [];
  const shown = filterSkillEntries(entries, filters);
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <OrgPageHeader
          title={t("agents.composition.skills")}
          eyebrow={t("agents.skills.eyebrow")}
        />
        <SkillTabs active="library" />
      </div>
      <p className="max-w-3xl text-sm text-ink-muted">
        {t("agents.library.intro")}
      </p>
      {catalogue.data && (
        <p className="text-xs text-ink-muted" data-testid="catalogue-version">
          {t("agents.library.version", {
            version: catalogue.data.meta.catalogue_version,
            date: catalogue.data.meta.generated_at.slice(0, 10),
          })}
        </p>
      )}
      <ReadState lecture={catalogue} quoi="the library" />
      {catalogue.data && (
        <>
          <CatalogueFacets
            filters={filters}
            onChange={setFilters}
            categories={categoriesOf(entries)}
            toggles={TOGGLES.map((toggle) => ({
              ...toggle,
              label: t(toggle.label),
            }))}
            shown={shown.length}
            total={entries.length}
            noun="skills"
          />
          <CatalogueGrid
            items={shown}
            keyOf={(entry) => entry.id}
            empty={t("agents.library.empty")}
            render={(entry) => (
              <Entry entry={entry} onInstall={() => setInstalling(entry)} />
            )}
          />
        </>
      )}
      {installing && (
        <InstallDrawer
          title={installing.title}
          onClose={() => setInstalling(null)}
        >
          <Confirm
            org={org}
            entry={installing}
            onDone={() => setInstalling(null)}
          />
        </InstallDrawer>
      )}
    </div>
  );
}

function Entry({
  entry,
  onInstall,
}: {
  entry: SkillCatalogueEntry;
  onInstall: () => void;
}) {
  const { t } = useMessages();
  const action = installAction(entry);
  const stateNote =
    entry.state === "blocked"
      ? entry.blocked_reason
      : entry.state === "installed"
        ? t("agents.library.installedVersion", {
            version: entry.installed_version ?? "",
          })
        : entry.state === "update"
          ? t("agents.library.updateNote", {
              version: entry.installed_version ?? "",
            })
          : entry.state === "pending_review"
            ? t("agents.library.pendingNote")
            : null;
  return (
    <CatalogueCard
      id={entry.id}
      title={entry.title}
      publisher={entry.publisher}
      description={entry.description}
      badges={
        <>
          <RiskBadge
            risk={entry.risk}
            reviewStatus={
              entry.state === "pending_review" ? "pending_review" : undefined
            }
          />
          <Badge tone={entry.licence_class === "permissive" ? "ok" : "warn"}>
            {entry.licence_class === "permissive" ? "Permissive" : "Copyleft"} ·{" "}
            {entry.licence}
          </Badge>
          <Badge tone="neutral">
            {entry.delivery === "bundled"
              ? t("agents.library.bundled")
              : t("agents.library.fromGit")}
          </Badge>
          {entry.state === "installed" && (
            <Badge tone="ok">{t("agents.library.installed")}</Badge>
          )}
          {entry.state === "update" && (
            <Badge tone="warn">{t("agents.library.updateAvailable")}</Badge>
          )}
        </>
      }
      facts={
        <>
          {entry.signals.stars != null && (
            <p>
              <span aria-hidden>★</span>{" "}
              {t("agents.library.stars", {
                stars: stars(entry.signals.stars),
                date: entry.signals.stars_as_of ?? "",
              })}
            </p>
          )}
          <p>
            {entry.files === 1
              ? t("agents.runtimeForm.filesOne")
              : t("agents.runtimeForm.filesMany", { count: entry.files })}
          </p>
          {entry.delivery === "git" && entry.egress === "undeclared" && (
            <p className="text-waiting-ink">{t("agents.library.undeclared")}</p>
          )}
        </>
      }
      footer={
        <>
          <Button
            tone="accent"
            size="sm"
            disabled={action.disabled}
            aria-describedby={stateNote ? `note-${entry.id}` : undefined}
            onClick={onInstall}
          >
            {action.label}
          </Button>
          {stateNote && (
            <p id={`note-${entry.id}`} className="text-xs text-ink-muted">
              {stateNote}
            </p>
          )}
        </>
      }
    />
  );
}

/** What the person takes on, then the install; on success the skill's own page, with its provenance. */
function Confirm({
  org,
  entry,
  onDone,
}: {
  org: string;
  entry: SkillCatalogueEntry;
  onDone: () => void;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const guard = useEgressGuard();
  async function install() {
    setError(null);
    setBusy(true);
    try {
      const skill = await guard(
        (allow) => api.installSkillCatalogueEntry(org, entry.id, allow),
        {
          gesture: `Install the ${entry.id} skill`,
          origin: `skill-catalogue:${entry.id}`,
          reason: `the ${entry.id} skill from its repository`,
        },
      );
      await client.invalidateQueries({ queryKey: ["skills", org] });
      await client.invalidateQueries({ queryKey: ["skill-catalogue", org] });
      onDone();
      router.push(skillHref(skill.slug));
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
      setBusy(false);
    }
  }
  return (
    <div className="space-y-4 text-sm">
      <p className="text-ink-muted" data-verbatim>
        {entry.description}
      </p>
      <ul className="list-disc space-y-1 pl-5" data-testid="confirmation">
        {confirmationLines(entry).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex gap-2">
        <Button tone="accent" disabled={busy} onClick={() => void install()}>
          {busy
            ? t("agents.library.installing")
            : entry.state === "update"
              ? t("agents.catalogue.update")
              : t("agents.catalogue.install")}
        </Button>
        <Button onClick={onDone}>{t("agents.common.cancel")}</Button>
      </div>
    </div>
  );
}
