// SPDX-License-Identifier: Apache-2.0
/**
 * The repository of a connector that names none is its project's (ADR 0298). A connector type marks it in
 * its `config_schema`: `x-from-project` is where the project's configuration declares the URL, `x-covers`
 * the list of its other repositories the connector also reaches. The API computes the same.
 */
import type { JsonSchema } from "@/components/schema-form";
import type { ConnectorType, ProjectDto } from "@/lib/types";

export type ProjectConfigLike = Partial<ProjectDto["config"]> | undefined;

/** `https://github.com/acme/app.git` → `acme/app`; null for a repository elsewhere (the App does not serve it). */
export function githubName(url: unknown): string | null {
  if (typeof url !== "string") return null;
  const found =
    /^https:\/\/github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/.exec(
      url.trim(),
    );
  return found ? `${found[1]}/${found[2]}` : null;
}

const at = (document: unknown, path: string): unknown =>
  path
    .split(".")
    .reduce<unknown>(
      (node, step) =>
        node && typeof node === "object"
          ? (node as Record<string, unknown>)[step]
          : undefined,
      document,
    );

export type FromProject = {
  /** The configuration key the project fills. */
  key: string;
  /** The repository it fills it with, `owner/name`. */
  repository: string;
  /** The project's other GitHub repositories the connector also reaches. */
  others: string[];
};

/** What the project fills of this type's configuration, or null: not such a type, or no GitHub repository. */
export function repositoryFromProject(
  schema: JsonSchema | undefined,
  project: ProjectConfigLike,
): FromProject | null {
  const found = Object.entries(schema?.properties ?? {}).find(
    ([, property]) => typeof property["x-from-project"] === "string",
  );
  if (!found) return null;
  const [key, property] = found;
  const repository = githubName(at(project, property["x-from-project"] ?? ""));
  if (!repository) return null;
  const covered = property["x-covers"]
    ? at(project, property["x-covers"])
    : undefined;
  const others = (Array.isArray(covered) ? covered : [])
    .map((other: { url?: unknown }) => githubName(other?.url))
    .filter((name): name is string => name !== null);
  return { key, repository, others };
}

const same = (a: unknown, b: string) =>
  typeof a === "string" && a.toLowerCase() === b.toLowerCase();

/** Whether the connector takes its repository from the project: it names none, or a copy of the project's. */
export const followsProject = (
  config: Record<string, unknown>,
  from: FromProject | null,
): boolean =>
  from !== null &&
  (!config[from.key] || same(config[from.key], from.repository));

/** The configuration as the connector uses it: its own, its repository filled from the project. */
export function usedConfig(
  type: ConnectorType | undefined,
  config: Record<string, unknown> | undefined,
  project: ProjectConfigLike,
): Record<string, unknown> {
  const own = config ?? {};
  const from = repositoryFromProject(
    type?.config_schema as JsonSchema | undefined,
    project,
  );
  return from && !own[from.key] && !own.api_url
    ? { ...own, [from.key]: from.repository }
    : own;
}

/**
 * Every repository the connector covers, the primary first, each once (case apart): the project's, when the
 * connector follows it and names no `api_url`. Empty otherwise (it names its own, or reaches another host).
 */
export function coveredRepositories(
  from: FromProject | null,
  config: Record<string, unknown> | undefined,
): string[] {
  const own = config ?? {};
  if (!from || own.api_url || !followsProject(own, from)) return [];
  const seen = new Set<string>();
  return [from.repository, ...from.others].filter((name) => {
    const key = name.toLowerCase();
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

/**
 * What the project's primary repository says of a connector of another forge: proposed in an empty form, and
 * written with it (these types also need a secret, so they are set by hand).
 */
export function proposedConfig(
  type: string,
  project: ProjectConfigLike,
): Record<string, unknown> {
  const raw = at(project, "delivery.repo.url");
  if (typeof raw !== "string" || !URL.canParse(raw)) return {};
  const url = new URL(raw);
  if (url.protocol !== "https:" || url.hostname === "github.com") return {};
  const path = url.pathname.replace(/^\/+|\/+$/g, "").replace(/\.git$/, "");
  const azure = /^(.+)\/([^/]+)\/_git\/([^/]+)$/.exec(path);
  if (type.startsWith("azure-")) {
    if (!azure) return {};
    const [, collection, project_, repository] = azure;
    const named = {
      base_url: `${url.origin}/${collection}`,
      project: decodeURIComponent(project_ ?? ""),
    };
    return type === "azure-repos"
      ? { ...named, repository: decodeURIComponent(repository ?? "") }
      : named;
  }
  if (type.startsWith("gitlab") && !azure && path.includes("/"))
    return { base_url: url.origin, project: path };
  return {};
}
