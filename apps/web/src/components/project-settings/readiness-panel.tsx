// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { settingsHref } from "@/components/project-settings/groups";
import { Circle, CircleCheck, CircleDot } from "lucide-react";
import Link from "next/link";
import { Badge, Card, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useStoredChoice } from "@/lib/stored-choice";
import type { ReadinessItem } from "@/lib/types";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";

type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

/** The sections of a readiness list, in the order the settings page shows them. */
export const READINESS_SECTIONS: {
  id: ReadinessItem["section"];
  label: MessageKey;
}[] = [
  { id: "general", label: "project.groups.general" },
  { id: "connections", label: "project.groups.connections" },
  { id: "agents", label: "project.groups.agentsModels" },
  { id: "guardrails", label: "project.groups.guardrails" },
  { id: "people", label: "project.groups.people" },
  { id: "notifications", label: "project.groups.notifications" },
  { id: "tools", label: "project.groups.tools" },
];

const STATE = {
  done: { Icon: CircleCheck, tone: "text-ok", words: "project.readiness.done" },
  check: {
    Icon: CircleDot,
    tone: "text-warn",
    words: "project.readiness.check",
  },
  todo: {
    Icon: Circle,
    tone: "text-danger-text",
    words: "project.readiness.todo",
  },
  not_needed: {
    Icon: CircleCheck,
    tone: "text-ink-muted",
    words: "project.readiness.notNeeded",
  },
} as const;

/** What a person who cannot fix an item is told to do. `null`: they can, the link is enough. */
export function askWho(
  by: ReadinessItem["fix"]["by"],
  viewer: { orgAdmin: boolean; projectOwner: boolean },
  t: Translate = english,
): string | null {
  if (by === "project_owner")
    return viewer.projectOwner || viewer.orgAdmin
      ? null
      : t("project.readiness.askOwner");
  if (by === "org_admin")
    return viewer.orgAdmin ? null : t("project.readiness.askAdmin");
  if (by === "platform_operator") return t("project.readiness.askOperator");
  return t("project.readiness.outside");
}

/**
 * A fix link, made to the settings group that holds it: the API names a console path with the anchor of
 * the section (`/p/dev/settings#agents`), which lives on a group's page since S55-07
 * (`/p/dev/settings/agents`). Links to other pages (Members, Workflows) stay as they are.
 */
export function localHref(href: string, slug: string): string {
  const settings = `/p/${slug}/settings`;
  if (href !== settings && !href.startsWith(`${settings}#`)) return href;
  return settingsHref(slug, href.slice(settings.length + 1) || "general");
}

/** The items to show (the ones the project's workflows do not need are left out), grouped by section. */
export function groupReadiness(items: ReadinessItem[]): {
  id: ReadinessItem["section"];
  label: MessageKey;
  items: ReadinessItem[];
}[] {
  return READINESS_SECTIONS.map((section) => ({
    ...section,
    items: items.filter(
      (item) => item.section === section.id && item.state !== "not_needed",
    ),
  })).filter((group) => group.items.length > 0);
}

/**
 * The name the viewer's choice to show a project's ready items is kept under, in this browser: one per
 * project, since a young project and a seasoned one do not call for the same view.
 */
export function readyItemsChoice(
  org: string | null | undefined,
  slug: string,
): string {
  return `readiness.ready-items.${org ?? ""}/${slug}`;
}

type Viewer = { orgAdmin: boolean; projectOwner: boolean };

/** The items of some sections, each item with its state and, when it is not done, its fix or whom to ask. */
function ReadinessGroups({
  groups,
  slug,
  viewer,
  testIdPrefix,
}: {
  groups: ReturnType<typeof groupReadiness>;
  slug: string;
  viewer: Viewer;
  testIdPrefix: string;
}) {
  const { t } = useMessages();
  return groups.map((group) => (
    <section
      key={group.id}
      aria-label={t("project.readiness.sectionLabel", {
        section: t(group.label),
      })}
      data-testid={`${testIdPrefix}${group.id}`}
    >
      <h3 className="mb-1 text-xs font-semibold text-ink-muted">
        {t(group.label)}
      </h3>
      <ul className="divide-y divide-line">
        {group.items.map((item) => {
          const { Icon, tone, words } = STATE[item.state];
          const who =
            item.state === "done" ? null : askWho(item.fix.by, viewer, t);
          return (
            <li
              key={item.id}
              className="flex items-start gap-3 py-2 text-sm"
              data-testid={`readiness-item-${item.id}`}
              data-state={item.state}
            >
              <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${tone}`} />
              <span className="min-w-0 flex-1">
                <span
                  className={
                    item.state === "done" ? "text-ink-muted" : "font-medium"
                  }
                >
                  {item.title}
                </span>
                <span className="sr-only">{` (${t(words)})`}</span>
                <span className="block text-xs text-ink-muted">
                  {item.detail}
                </span>
              </span>
              {item.state !== "done" && (
                <span className="shrink-0 text-right text-xs">
                  {who ? (
                    <span className="text-ink-muted">{who}</span>
                  ) : (
                    item.fix.href && (
                      <Link
                        href={localHref(item.fix.href, slug)}
                        data-testid={`fix-${item.id}`}
                      >
                        {t("project.readiness.fix")}
                      </Link>
                    )
                  )}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  ));
}

/**
 * What the project still lacks to run, as the API computes it, with the link that fixes each item.
 *
 * What is to do or to check always shows, first. What is ready folds away once the project has nothing
 * left to do: a young project reads the whole list, a seasoned one reads one line and what needs a
 * look. A regression is never hidden, since an item that leaves `done` leaves the fold with it. The
 * viewer may open or close the ready items; the choice is kept per project and wins over the default.
 */
export function ReadinessPanel({ slug }: { slug: string }) {
  const { me, org } = useSession();
  const { t } = useMessages();
  const readiness = useQuery({
    queryKey: ["readiness", slug],
    queryFn: () => api.projectReadiness(slug),
  });
  const [readyShown, setReadyShown] = useStoredChoice(
    readyItemsChoice(org, slug),
    (readiness.data?.summary.todo ?? 0) > 0,
  );
  if (readiness.error) return <ErrorNote>{String(readiness.error)}</ErrorNote>;
  const data = readiness.data;
  if (!data) return null;
  const memberships = (me?.memberships ?? []).filter((m) => m.org === org);
  const viewer: Viewer = {
    orgAdmin: memberships.some(
      (m) => !m.project_slug && m.role === "org_admin",
    ),
    projectOwner: memberships.some(
      (m) => m.project_slug === slug && m.role === "project_owner",
    ),
  };
  const { done, check, todo } = data.summary;
  const open = groupReadiness(data.items.filter((i) => i.state !== "done"));
  const ready = groupReadiness(data.items.filter((i) => i.state === "done"));
  const readyCount = ready.reduce((n, group) => n + group.items.length, 0);
  return (
    <Card
      title={t("project.readiness.title")}
      action={
        <span className="flex items-center gap-2 text-xs text-ink-muted">
          {data.ready ? (
            <Badge tone="ok">{t("project.readiness.ready")}</Badge>
          ) : (
            <Badge tone="warn">
              {t("project.readiness.todoCount", { count: todo })}
            </Badge>
          )}
          <span data-testid="readiness-summary">
            {t("project.readiness.summary", {
              done,
              total: done + check + todo,
            })}
            {check > 0 ? t("project.readiness.toCheck", { count: check }) : ""}
          </span>
        </span>
      }
      data-testid="readiness-panel"
    >
      <div className="space-y-4">
        <ReadinessGroups
          groups={open}
          slug={slug}
          viewer={viewer}
          testIdPrefix="readiness-"
        />
        {readyCount > 0 && (
          <details
            open={readyShown}
            onToggle={(event) => {
              // Also fired when `open` changes from here: only a change by the viewer is a choice.
              if (event.currentTarget.open !== readyShown)
                setReadyShown(event.currentTarget.open);
            }}
            data-testid="readiness-ready-items"
          >
            <summary className="cursor-pointer text-xs text-ink-muted hover:text-ink">
              {t(
                readyShown
                  ? "project.readiness.hideReady"
                  : "project.readiness.showReady",
                { count: readyCount },
              )}
            </summary>
            <div className="mt-2 space-y-4">
              <ReadinessGroups
                groups={ready}
                slug={slug}
                viewer={viewer}
                testIdPrefix="readiness-ready-"
              />
            </div>
          </details>
        )}
      </div>
    </Card>
  );
}
