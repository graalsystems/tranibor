// SPDX-License-Identifier: Apache-2.0
/**
 * What the runtime brings to an agent before the version names a single tool (the Composition card).
 *
 * A coding agent (an `acp` runtime, or no `runtime` at all) runs in a sandbox with its harness's own
 * tools: files, shell and search on the work item's clone of the repository, and git through the shell.
 * The harness is the version's `backend`, else the project's `agent.default_backend` (`claude-code` unless
 * the project says otherwise, `ProjectConfig.agent.default_backend`). The runner gives the Claude Code
 * harness a `PreToolUse` hook on `Write|Edit|MultiEdit` and `Bash`, and denies `WebFetch` and `WebSearch`
 * when `network.builtin_web_tools` is false (`tranibor_runner/backends/claude_code.py`). Every other
 * runtime (prompt, voice, hosted, a2a) has no coding harness: it has only what the sources below name.
 */
import { tl, type MessageKey } from "./i18n";
import type { AgentSpec } from "./types";
import { effectiveWorkspace, type Workspace } from "./workspace";

export type BuiltinTool = { id: "files" | "shell" | "git" | "search" | "web"; label: string; detail: string };

export interface Harness {
  /** `coding` runs in the sandbox with the harness's tools; `none` has no tool of its own. */
  kind: "coding" | "none";
  /** The harness named by the version; `null` leaves it to the project. */
  backend: string | null;
  /** Why there is no built-in tool, for a `none` harness. */
  reason?: string;
  workspace: Workspace;
  tools: BuiltinTool[];
}

export const DEFAULT_BACKEND = "claude-code";

const NO_HARNESS: Record<string, MessageKey> = {
  a2a: "lib.harness.none.a2a",
  prompt: "lib.harness.none.prompt",
  voice: "lib.harness.none.voice",
  hosted: "lib.harness.none.hosted",
};

export function harnessOf(spec: Pick<AgentSpec, "backend" | "runtime" | "workspace" | "network">): Harness {
  const kind = spec.runtime?.kind as string | undefined;
  const workspace = effectiveWorkspace(spec as AgentSpec);
  if (kind && kind in NO_HARNESS) return { kind: "none", backend: null, reason: tl(NO_HARNESS[kind]!), workspace, tools: [] };
  const named = spec.backend ?? (spec.runtime?.kind === "acp" ? spec.runtime.backend : null) ?? null;
  const tools: BuiltinTool[] = [
    {
      id: "files",
      label: tl("lib.harness.files.label"),
      detail: tl(
        workspace === "none"
          ? "lib.harness.files.none"
          : workspace === "read"
            ? "lib.harness.files.read"
            : "lib.harness.files.write",
      ),
    },
    // "Shell" and "Git" are names, the same in English and French.
    { id: "shell", label: "Shell", detail: tl("lib.harness.shell") },
  ];
  if (workspace !== "none") tools.push({ id: "git", label: "Git", detail: tl("lib.harness.git") });
  if (workspace !== "none") tools.push({ id: "search", label: tl("lib.harness.search.label"), detail: tl("lib.harness.search.detail") });
  if ((named ?? DEFAULT_BACKEND) === DEFAULT_BACKEND && spec.network?.builtin_web_tools !== false) {
    tools.push({ id: "web", label: tl("lib.harness.web.label"), detail: tl("lib.harness.web.detail") });
  }
  return { kind: "coding", backend: named, workspace, tools };
}
