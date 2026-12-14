// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { tl } from "@/lib/i18n";
import type { ProjectDto } from "@/lib/types";

/** The project's configuration as the API validates it (`ProjectConfig`); `dod` is not in the generated type yet. */
export type ProjectConfigValue = ProjectDto["config"] & { dod?: { facts?: Record<string, string> } };

/** A section's change: the keys it owns, or a function of the latest configuration returning them. */
export type ConfigChange = Partial<ProjectConfigValue> | ((latest: ProjectConfigValue) => Partial<ProjectConfigValue>);

/**
 * The latest configuration with a section's change applied. Every key the change does not name is kept
 * as it is, so a section never drops what another one wrote; a key set to `undefined` is removed.
 * `PATCH /projects/{id}` replaces the whole configuration, which is why the client sends all of it, together
 * with the `config_revision` of the read it merged into: when someone else saved in between, the API answers
 * 409 `stale_base` and `useProjectConfigPatch` merges the change again into the new configuration.
 */
export function mergeConfig(latest: ProjectConfigValue, change: ConfigChange): ProjectConfigValue {
  const own = typeof change === "function" ? change(latest) : change;
  const merged: Record<string, unknown> = { ...latest, ...own };
  for (const [key, value] of Object.entries(merged)) if (value === undefined) delete merged[key];
  return merged as ProjectConfigValue;
}

/** The API refused a write made from a configuration that is no longer current (`stale_base`). */
function isStaleBase(cause: unknown): boolean {
  return cause instanceof ApiError && cause.status === 409 && cause.problem.code === "stale_base";
}

/**
 * Saves one section of the project's configuration. It reads the project again right before writing,
 * merges the change into THAT configuration (not the one the page loaded some minutes ago), sends it with
 * the revision it read, and refreshes the project and its readiness. When the API answers 409 `stale_base`
 * (someone saved between the read and the write), it reads again, merges again and sends once more; a second
 * 409 is reported, and nothing is overwritten.
 */
export function useProjectConfigPatch(slug: string) {
  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  /** Writes the change and refreshes what reads it; throws what the API refused. */
  async function write(change: ConfigChange, name?: string): Promise<void> {
    for (let attempt = 0; ; attempt++) {
      const latest = await api.project(slug);
      const config = mergeConfig(latest.config as ProjectConfigValue, change);
      try {
        await api.updateProject(slug, {
          ...(name !== undefined ? { name } : {}),
          config,
          base_revision: latest.config_revision ?? null,
        });
        break;
      } catch (cause) {
        if (!isStaleBase(cause)) throw cause;
        if (attempt > 0) throw new Error(tl("lib.projectConfig.stale"));
      }
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["project", slug] }),
      queryClient.invalidateQueries({ queryKey: ["readiness", slug] }),
    ]);
  }

  async function patch(change: ConfigChange, options: { name?: string; saved?: string } = {}): Promise<boolean> {
    setPending(true);
    setError(null);
    setMessage(null);
    try {
      await write(change, options.name);
      setMessage(options.saved ?? tl("lib.projectConfig.saved"));
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : tl("lib.projectConfig.refused"));
      return false;
    } finally {
      setPending(false);
    }
  }
  return { patch, write, pending, message, error };
}
