// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import {
  agentFiles,
  zipDigest,
  type AgentFile,
  type AgentFileNote,
  type SkillListing,
} from "@/lib/agent-files";
import { ApiError, api } from "@/lib/api";
import type { useMessages } from "@/lib/i18n";
import type { AgentSpec, HostedSource } from "@/lib/types";

/** What the Contents tab reads of one version (S90-24), shared by its explorer and its comparison (S90-25). */

export function reasonOf(error: unknown): string {
  if (error instanceof ApiError)
    return error.status === 404 || error.status === 403
      ? `HTTP ${error.status}`
      : error.message;
  return String(error);
}

/** One file of a zip version, read once and shared by its tab, its viewer and the "imported by" fact. */
export const sourceKey = (
  org: string,
  slug: string,
  version: number,
  path: string,
) => ["agent-source-file", org, slug, version, path] as const;

/** The files of each skill the version binds, at the version it pins, else at the skill's current one. */
function useSkillListings(
  org: string,
  spec: AgentSpec,
): { listings: SkillListing[]; loading: boolean } {
  const skills = spec.skills ?? [];
  const metas = useQueries({
    queries: skills.map((s) => ({
      queryKey: ["skill", org, s.slug],
      queryFn: () => api.skill(org, s.slug),
      enabled: s.version == null,
      retry: false,
    })),
  });
  const numbers = skills.map(
    (s, n) => s.version ?? metas[n]?.data?.latest_version ?? null,
  );
  const versions = useQueries({
    queries: skills.map((s, n) => ({
      queryKey: ["skill-version", org, s.slug, numbers[n]],
      queryFn: () => api.skillVersion(org, s.slug, numbers[n] ?? 1),
      enabled: numbers[n] !== null,
      retry: false,
    })),
  });
  const listings: SkillListing[] = [];
  let loading = false;
  skills.forEach((s, n) => {
    const error = metas[n]?.error ?? versions[n]?.error;
    const files = versions[n]?.data?.files;
    if (error) listings.push({ slug: s.slug, error: reasonOf(error) });
    else if (versions[n]?.data)
      listings.push({ slug: s.slug, files: files ?? {} });
    else loading = true;
  });
  return { listings, loading };
}

/** One version as its files: its spec's, its zip's once listed, its skills' once read. */
export function useVersionFiles(
  org: string,
  spec: AgentSpec,
  remote: boolean,
): { files: AgentFile[]; loading: boolean; source: HostedSource | undefined } {
  const sha256 = remote ? null : zipDigest(spec);
  const source = useQuery({
    queryKey: ["hosted-source", org, sha256],
    queryFn: () => api.hostedSource(org, sha256 ?? ""),
    enabled: sha256 !== null,
    retry: false,
    staleTime: Infinity,
  });
  const skills = useSkillListings(org, remote ? {} : spec);
  const files = agentFiles({
    spec,
    remote,
    source: source.error
      ? { error: reasonOf(source.error) }
      : { files: source.data?.files },
    skills: skills.listings,
  });
  const loading = (sha256 !== null && source.isPending) || skills.loading;
  return { files, loading, source: source.data };
}

/** The sentence a note of the tree stands for. */
export function noteText(
  note: AgentFileNote,
  t: ReturnType<typeof useMessages>["t"],
): string {
  switch (note.kind) {
    case "image":
      return t("agents.contents.imageNote", { image: note.image });
    case "code":
      return t("agents.contents.codeNote", {
        image: note.image,
        command: note.command,
      });
    case "sourceUnreadable":
      return t("agents.contents.sourceUnreadable", { reason: note.reason });
    case "skillUnreadable":
      return t("agents.contents.skillUnreadable", { reason: note.reason });
  }
}
