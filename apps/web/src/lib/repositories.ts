// SPDX-License-Identifier: Apache-2.0
/**
 * A project's repositories (ADR 0124): the primary `delivery.repo` and the named `delivery.repositories`
 * beside it, in the software-delivery section of its configuration (ADR 0181 C2). The
 * names are what a work item's `fields.repository` holds; the primary without a `name` is named after
 * its URL's last segment, as the API names it (`ProjectConfig.primary_name`).
 */
import type { ProjectDto } from "@/lib/types";

type Config = ProjectDto["config"];

/** `https://github.com/acme/Infra.git` → `infra`: the name the API gives a primary without one. */
export function nameOfUrl(url: string): string {
  const last = url.trim().replace(/\/$/, "").replace(/\.git$/, "").split("/").pop()?.split(":").pop() ?? "";
  const slug = last
    .toLowerCase()
    .replace(/[^a-z0-9-]/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63)
    .replace(/-+$/g, "");
  return slug || "primary";
}

/** The primary's name, `null` for a project without a repository. */
export function primaryName(config: Config | undefined): string | null {
  const repo = config?.delivery?.repo;
  if (!repo?.url) return null;
  return repo.name || nameOfUrl(repo.url);
}

/** Every repository's name, the primary first. */
export function repositoryNames(config: Config | undefined): string[] {
  const primary = primaryName(config);
  if (primary === null) return [];
  return [primary, ...(config?.delivery?.repositories ?? []).map((r) => r.name)];
}

/**
 * Whether the creation form can take this for a repository: its full URL. A short `owner/repo` is refused: it
 * does not say on which forge the repository is, and was read as a GitHub one whatever the project used.
 */
export function looksLikeRepository(input: string): boolean {
  if (!URL.canParse(input.trim())) return false;
  const { protocol, pathname } = new URL(input.trim());
  return /^https?:$/.test(protocol) && /^\/[^/]+\/[^/]+/.test(pathname);
}

/** The clone URL of a repository picked among those the GitHub App sees. */
export const githubUrl = (fullName: string): string =>
  `https://github.com/${fullName}.git`;

/** A URL as two declarations of the same repository compare (`_same_url` of the contract). */
const sameUrl = (url: string): string =>
  url.trim().replace(/\/$/, "").replace(/\.git$/, "").toLowerCase();

/** Another repository as the creation form holds it: the name may be left blank (named after its URL). */
export type RepositoryRow = { name: string; url: string };

export type RepositoriesProblem =
  | { kind: "invalidUrl" }
  | { kind: "needName" }
  | { kind: "twice"; name: string }
  | { kind: "twiceUrl"; url: string };

/**
 * Why the other repositories of a new project cannot be sent as they are, or `null`: the rules of
 * `ProjectDelivery` (a name designates one repository, a URL has one name), checked before the API refuses.
 */
export function otherRepositoriesProblem(
  primary: { name?: string; url: string },
  rows: RepositoryRow[],
): RepositoriesProblem | null {
  if (rows.some((r) => !looksLikeRepository(r.url.trim())))
    return { kind: "invalidUrl" };
  const named = rows.map((r) => ({
    name: r.name.trim() || nameOfUrl(r.url.trim()),
    url: r.url.trim(),
  }));
  if (named.some((r) => !/^[a-z0-9][a-z0-9-]{0,62}$/.test(r.name)))
    return { kind: "needName" };
  const all = [
    { name: primary.name || nameOfUrl(primary.url), url: primary.url },
    ...named,
  ];
  const names = all.map((r) => r.name);
  const twice = names.find((n, i) => names.indexOf(n) !== i);
  if (twice) return { kind: "twice", name: twice };
  const urls = all.map((r) => sameUrl(r.url));
  const twiceUrl = urls.find((u, i) => urls.indexOf(u) !== i);
  return twiceUrl ? { kind: "twiceUrl", url: twiceUrl } : null;
}

/** The `delivery.repositories` to send: each row with its name, defaulted from its URL. */
export const namedRepositories = (rows: RepositoryRow[]) =>
  rows.map((r) => {
    const url = r.url.trim();
    return { name: r.name.trim() || nameOfUrl(url), url };
  });
