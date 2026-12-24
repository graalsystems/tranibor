// SPDX-License-Identifier: Apache-2.0
import type { AgentSpec } from "@/lib/types";

/** What a template opens the builder with. Nothing is saved until a person creates the agent. */
export type AgentTemplate = {
  kind: "starter" | "catalogue";
  id: string;
  display_name: string;
  description: string;
  spec: AgentSpec;
};

/** A starter the console ships: its trade, and instructions only (no tool, no connector), so it runs in any project. */
export type Starter = Omit<AgentTemplate, "kind"> & { trade: string };

/** The starters are a file served beside the console (`public/`), read when the gallery opens: they cost its bundle nothing. */
export const STARTERS_PATH = "/agent-starters.json";

export async function readStarters(): Promise<(AgentTemplate & { trade: string })[]> {
  const answer = await fetch(STARTERS_PATH);
  if (!answer.ok) throw new Error(`starters: ${answer.status}`);
  return ((await answer.json()) as Starter[]).map((starter) => ({ ...starter, kind: "starter" as const }));
}
