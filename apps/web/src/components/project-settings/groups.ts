// SPDX-License-Identifier: Apache-2.0
import {
  Bot,
  Plug,
  ShieldCheck,
  SlidersHorizontal,
  TriangleAlert,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { MessageKey } from "@/lib/i18n";
import type { Hue } from "@/lib/workflow-hue";

/**
 * A project's settings, in groups (S55-07): twelve sections on one page read as an endless scroll with
 * nothing to tell them apart. Each group is a page of its own, with an icon and a hue (ADR 0120); the
 * settings' first page is an overview of the groups and what the project still lacks.
 */
export interface SettingsGroup {
  id: string;
  /** Catalogue keys (ADR 0241): translated where they are shown. */
  label: MessageKey;
  /** One line: what the group is for. */
  lead: MessageKey;
  icon: LucideIcon;
  /** The group's hue; the danger zone has none, it is red. */
  hue?: Hue;
  /** The sections it shows, by their anchor, in order. */
  sections: { id: string; label: MessageKey }[];
}

export const SETTINGS_GROUPS: SettingsGroup[] = [
  {
    id: "general",
    label: "project.groups.general",
    lead: "project.groups.generalLead",
    icon: SlidersHorizontal,
    hue: 1,
    sections: [{ id: "general", label: "project.groups.general" }],
  },
  {
    id: "connections",
    label: "project.groups.connections",
    lead: "project.groups.connectionsLead",
    icon: Plug,
    hue: 5,
    sections: [
      { id: "connections", label: "project.groups.connections" },
      { id: "notifications", label: "project.groups.notifications" },
    ],
  },
  {
    id: "agents",
    label: "project.groups.agents",
    lead: "project.groups.agentsLead",
    icon: Bot,
    hue: 8,
    sections: [
      { id: "agents-models", label: "project.groups.agentsModels" },
      { id: "tools", label: "project.groups.tools" },
      { id: "a2a", label: "project.groups.a2a" },
      { id: "knowledge-memory", label: "project.groups.knowledgeMemory" },
      { id: "ask-notes", label: "project.groups.askNotes" },
    ],
  },
  {
    id: "security",
    label: "project.groups.guardrails",
    lead: "project.groups.guardrailsLead",
    icon: ShieldCheck,
    hue: 6,
    sections: [
      { id: "guardrails", label: "project.groups.guardrails" },
      { id: "network", label: "project.groups.network" },
    ],
  },
  {
    id: "people",
    label: "project.groups.people",
    lead: "project.groups.peopleLead",
    icon: Users,
    hue: 3,
    sections: [{ id: "people", label: "project.groups.people" }],
  },
  {
    id: "danger",
    label: "project.groups.danger",
    lead: "project.groups.dangerLead",
    icon: TriangleAlert,
    sections: [{ id: "danger-zone", label: "project.groups.danger" }],
  },
];

/** Anchors the API or older links name that are not a section's own id. */
const ALIASES: Record<string, string> = {
  agents: "agents-models",
  policy: "guardrails",
};

/** The group an anchor belongs to (`#tools` → agents), or undefined for an anchor no section has. */
export function groupOfAnchor(anchor: string): SettingsGroup | undefined {
  const id = ALIASES[anchor] ?? anchor;
  return SETTINGS_GROUPS.find(
    (group) =>
      group.id === id || group.sections.some((section) => section.id === id),
  );
}

/** Where a settings anchor lives now: `/p/<slug>/settings/<group>#<section>`. */
export function settingsHref(slug: string, anchor: string): string {
  const base = `/p/${encodeURIComponent(slug)}/settings`;
  const group = groupOfAnchor(anchor);
  if (!group) return base;
  const id = ALIASES[anchor] ?? anchor;
  return group.sections.some((section) => section.id === id) &&
    group.sections.length > 1
    ? `${base}/${group.id}#${id}`
    : `${base}/${group.id}`;
}
