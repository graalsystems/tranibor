// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The `/` source (ADR 0362 §11): at the start of a message the gestures and the skills, after a space the skills
 * alone. A gesture writes a visible sentence and sends nothing; a skill stays in the text as `/name`. The sign alone
 * shows a few of each group, the skills first, for ten gestures would hide that there are any.
 */
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Settings2, Wand } from "lucide-react";
import { SEARCH_DEBOUNCE_MS, useDebounced } from "@/components/search/global-search";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { splitByTokens } from "@/lib/mentions";
import { listUsableSkills, type UsableSkill } from "@/lib/usable-skills-api";
import type { ComposerBox } from "../composer";
import { plain } from "./plain";
import type { AssistChip, AssistOption, Suggestions } from "./types";

/** `research` turns its switch on; the others write their sentence, for the person to complete and send. */
const GESTURES = ["research", "ticket", "document", "summary", "blocked", "waiting", "explain", "changes", "decision", "skill"] as const;

type Group = UsableSkill["scope"] | "gestures";

const GROUPS: Record<Group, MessageKey> = { personal: "ask.slash.mine", project: "ask.slash.project", org: "ask.slash.org", gestures: "ask.slash.group" };

/** What the sign alone shows of each group. */
const FEW = 4;

/** After a space or at the start: a path, an address or a date has something before its slash. */
const SIGN = /(?<!\S)\/([\p{L}\p{N}-]*)$/u;

/**
 * 0 when the name begins with the words, 1 when one of its parts or a word of the description does, 2 (left out)
 * otherwise. Within a sentence the name alone counts: `why is /doc` is not a request for a skill about documents.
 */
function rank(skill: UsableSkill, wanted: string, first: boolean): number {
  if (plain(skill.name).startsWith(wanted)) return 0;
  return plain(`${skill.name} ${first ? (skill.description ?? "") : ""}`).split(/[^\p{L}\p{N}]+/u).some((word) => word.startsWith(wanted)) ? 1 : 2;
}

export function useSlashSource(box: ComposerBox, org: string | undefined, project: string | null, full: (start: number) => void): Suggestions | null {
  const { text, caret, replaceRange, addMention, research, named } = box;
  const { t } = useMessages();
  const typed = SIGN.exec(text.slice(0, caret));
  const rest = typed ? splitByTokens(typed[0], named) : [];
  // "1 / 2" is a fraction.
  const fraction = !!typed && /\d\s*$/.test(text.slice(0, typed.index)) && /^\d*$/.test(typed[1]!);
  const on = typed && !fraction && !(rest.length > 1 && rest[0] === "") ? typed : null;
  const words = plain(on?.[1] ?? "");
  const q = useDebounced(words, SEARCH_DEBOUNCE_MS);
  // The group kept by the row over the list, for this sign only.
  const [place, setPlace] = useState<{ start: number; group: Group } | null>(null);
  if (place && place.start !== on?.index) setPlace(null);
  const kept = place && place.start === on?.index ? place.group : null;
  const all = useQuery({
    queryKey: ["usable-skills", org, project, ""],
    queryFn: ({ signal }) => listUsableSkills(org!, { project }, signal),
    enabled: !!on && !!org,
  });
  // A group cut short is searched by the server.
  const narrowed = useQuery({
    queryKey: ["usable-skills", org, project, q],
    queryFn: ({ signal }) => listUsableSkills(org!, { q, project }, signal),
    enabled: !!on && !!org && !!q && !!all.data?.groups.some((g) => g.more),
  });
  if (!on) return null;
  const start = on.index;
  const label = (group: Group) => t(GROUPS[group]);
  const keep = (group: Group | null) => setPlace(group && { start, group });
  const gestures: AssistOption[] = [];
  if (start === 0)
    for (const gesture of GESTURES) {
      const name = t(`ask.slash.${gesture}`);
      if (!plain(name).startsWith(words) || (gesture === "research" && !research)) continue;
      const sentence = t(`ask.slash.${gesture}.text`);
      gestures.push({
        id: gesture,
        title: `/${name}`,
        detail: sentence,
        group: label("gestures"),
        pick() {
          replaceRange(0, caret, gesture === "research" ? "" : sentence);
          if (gesture === "research") research!.onChange(true);
        },
      });
    }

  const groups = (words === q && narrowed.data ? narrowed.data : all.data)?.groups ?? [];
  const names = groups.flatMap((g) => g.items.map((s) => s.name));
  const lists = groups.map((group) => ({
    group: group.scope as Group,
    more: group.more,
    options: group.items
      .map((skill) => ({ skill, at: rank(skill, words, start === 0) }))
      .filter((s) => s.at < 2)
      .sort((a, b) => a.at - b.at)
      .map(({ skill }): AssistOption => {
        // A name two owners have: each line says its own.
        const owner = names.indexOf(skill.name) === names.lastIndexOf(skill.name) ? null : skill.scope === "project" ? skill.project : t(skill.scope === "org" ? "ask.slash.ownerOrg" : "ask.slash.ownerMine");
        return {
          id: `skill:${skill.id}`,
          title: `/${skill.name}`,
          detail: [owner, skill.description].filter(Boolean).join(" · "),
          group: label(skill.scope),
          icon: Wand,
          verbatim: true,
          pick() {
            const token = addMention({ kind: "skill", ref: skill.id, title: skill.name });
            if (token === null) return full(start);
            replaceRange(start, caret, token + (text[caret] === " " ? "" : " "));
          },
        };
      }),
  }));
  // Words begun: a gesture they name comes first, so that typing it and Enter always does the same.
  lists.splice(words ? 0 : lists.length, 0, { group: "gestures", more: false, options: gestures });
  // One group alone hides no other: it is shown whole.
  const short = !words && !kept && lists.filter((list) => list.options.length).length > 1;
  const options = lists
    .filter((list) => !kept || list.group === kept)
    .flatMap((list) => {
      const few = short ? list.options.slice(0, FEW) : list.options;
      const more = short && (list.more || list.options.length > FEW);
      return more
        ? [...few, { id: `more:${list.group}`, title: t("ask.mention.more", { kind: label(list.group) }), group: label(list.group), pick: () => keep(list.group) }]
        : few;
    });
  if (!options.length && !kept) return null;
  const skills = lists.some((list) => list.group !== "gestures" && list.options.length > 0);
  // The groups there are, whatever is written: the row does not move under the finger.
  const there: Group[] = [...(all.data?.groups ?? []).filter((g) => g.items.length).map((g) => g.scope), ...(start === 0 ? ["gestures" as const] : [])];
  const chips: AssistChip[] =
    there.length > 1
      ? [null, ...there].map((g) => ({ id: `group:${g ?? "all"}`, label: g ? label(g) : t("ask.mention.all"), kept: g === kept, pick: () => keep(g === kept ? null : g) }))
      : [];
  // The gestures stay: only the skills are missing.
  const failed = all.error && !all.data;
  if (options.length && (!words || skills))
    options.push({
      id: "manage",
      title: t("ask.slash.manage"),
      group: t("ask.slash.more"),
      icon: Settings2,
      href: "/skills?scope=mine",
      pick: () => replaceRange(start, caret, ""),
    });
  const none = !words && all.data && !all.data.groups.some((g) => g.items.length);
  return {
    start,
    label: t("ask.slash.label"),
    chips,
    options,
    foot: t("ask.slash.keys"),
    status: failed ? t("ask.slash.failed") : options.length ? null : t("shell.search.nothing"),
    // The skills come before the gestures: Enter waits for them rather than take a line that is about to move.
    holds: !words && !!org && all.isPending,
    close: () => setPlace(null),
    note: none
      ? { text: t("ask.slash.none"), action: t("ask.slash.create"), run: () => replaceRange(start, caret, t("ask.slash.skill.text")) }
      : null,
  };
}
