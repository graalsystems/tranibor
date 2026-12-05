// SPDX-License-Identifier: Apache-2.0
/**
 * What the console says about memories and an agent's bindings to them (S40-11, ADR 0075).
 *
 * `effectiveBindings` is the TypeScript twin of `tranibor_core.memory_bindings.effective_bindings`:
 * a version without `memories` means what its legacy `memory` field says. A test pins the two on the
 * three legacy values.
 */
import { someOf } from "./format";
import { tl } from "./i18n";
import type { AgentMemoryBinding, AgentSpec, MemoryStore } from "./types";

export type Binding = AgentMemoryBinding & { mode: "read" | "write" };

/** The two implicit memories of every project: never rows, never global. English: `implicitMemory(slug)` follows the locale. */
export const IMPLICIT = {
  shared: { label: "The project's shared memory", hint: "What the project knows, read and written by the runs that use it." },
  own: { label: "Its own memory in the project", hint: "What this agent learnt in the project: no other agent reads it." },
} as const;

/** `IMPLICIT[slug]` in the rendered locale. */
export function implicitMemory(slug: keyof typeof IMPLICIT): { label: string; hint: string } {
  return slug === "own"
    ? { label: tl("lib.memories.own.label"), hint: tl("lib.memories.own.hint") }
    : { label: tl("lib.memories.shared.label"), hint: tl("lib.memories.shared.hint") };
}

export const MAX_BINDINGS = 8;

export const LEGACY_DEFAULT: Binding[] = [{ scope: "project", slug: "shared", mode: "write" }];

/** What a run of this version binds: `memories`, or what the legacy `memory` field means. */
export function effectiveBindings(spec: Pick<AgentSpec, "memories" | "memory">): Binding[] {
  if (spec.memories != null) return spec.memories.map((b) => ({ ...b, mode: b.mode ?? "read" }));
  if (spec.memory === "agent") return [{ scope: "project", slug: "own", mode: "write" }];
  if (spec.memory === "none") return [];
  return [{ scope: "project", slug: "shared", mode: "write" }];
}

export const labelOf = (b: Pick<Binding, "scope" | "slug">) => `${b.scope}:${b.slug}`;

/** A binding in words: the memory's name, with where it lives. */
export function describe(b: Pick<Binding, "scope" | "slug">, known: MemoryStore[] = []): string {
  if (b.scope === "project" && b.slug in IMPLICIT) return implicitMemory(b.slug as keyof typeof IMPLICIT).label;
  const name = nameOf(b, known);
  return tl(b.scope === "global" ? "lib.memories.inOrganisation" : "lib.memories.inProject", { name });
}

/** A memory's own name: its display name when the organisation's list has it, its slug otherwise. */
function nameOf(b: Pick<Binding, "scope" | "slug">, known: MemoryStore[]): string {
  return known.find((m) => m.scope === b.scope && m.slug === b.slug)?.display_name ?? b.slug;
}

/** The same list with exactly one binding writing: `index` (or none, with `null`). Choosing write on a row demotes the other. */
export function withWriter(bindings: Binding[], index: number | null): Binding[] {
  return bindings.map((b, i) => ({ ...b, mode: i === index ? "write" : "read" }));
}

export function moveBinding(bindings: Binding[], index: number, by: -1 | 1): Binding[] {
  const target = index + by;
  if (target < 0 || target >= bindings.length) return bindings;
  const out = [...bindings];
  [out[index], out[target]] = [out[target]!, out[index]!];
  return out;
}

export function writer(bindings: Binding[]): Binding | undefined {
  return bindings.find((b) => b.mode === "write");
}

/** Where a run's lessons go, in words (for a global memory they are only proposals). */
export function writesTo(bindings: Binding[], known: MemoryStore[] = []): string {
  const w = writer(bindings);
  if (!w) return tl("lib.memories.writesNothing");
  if (w.scope === "global") return tl("lib.memories.proposesTo", { name: nameOf(w, known) });
  if (w.slug === "shared") return tl("lib.memories.writesShared");
  if (w.slug === "own") return tl("lib.memories.writesOwn");
  return tl("lib.memories.writesTo", { slug: w.slug });
}

/** The one-line summary of a folded section: `2 organisation, 1 project · writes to the project's shared memory`. */
export function summaryOf(bindings: Binding[], known: MemoryStore[] = []): string {
  if (bindings.length === 0) return tl("lib.memories.none");
  const global = bindings.filter((b) => b.scope === "global").length;
  const project = bindings.length - global;
  const counts = [
    global ? tl(global === 1 ? "lib.memories.countOrganisation.one" : "lib.memories.countOrganisation.many", { n: global }) : null,
    project ? tl(project === 1 ? "lib.memories.countProject.one" : "lib.memories.countProject.many", { n: project }) : null,
  ]
    .filter(Boolean)
    .join(", ");
  return `${counts} · ${writesTo(bindings, known)}`;
}

export function isLegacyDefault(bindings: Binding[]): boolean {
  return bindings.length === 1 && bindings[0]!.scope === "project" && bindings[0]!.slug === "shared" && bindings[0]!.mode === "write";
}

/**
 * A global memory's reach, in words. `short` names three projects at most ("a, b and 6 more"), for a
 * row of a list or an option of a menu; the memory's own page names them all.
 */
export function reachLabel(m: Pick<MemoryStore, "reach" | "projects">, { short = false }: { short?: boolean } = {}): string {
  const projects = m.projects ?? [];
  if (m.reach === "projects") {
    return tl("lib.memories.reachProjects", { projects: (short ? someOf(projects) : projects.join(", ")) || tl("lib.memories.noneYet") });
  }
  return tl("lib.memories.reachAll");
}

/** The projects that name a project memory (`decisions` exists in billing-api, checkout-web), from the organisation's list. */
export function projectsHaving(slug: string, all: MemoryStore[]): string[] {
  return all.filter((m) => m.scope === "project" && m.slug === slug && m.status !== "archived").map((m) => m.project ?? "").filter(Boolean);
}
