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

/** Starters the console ships: instructions only, no tool, no connector, so they run in any project. */
export const STARTERS: AgentTemplate[] = [
  {
    kind: "starter",
    id: "release-notes",
    display_name: "Release notes writer",
    description: "Writes the release notes of a project from its merged pull requests.",
    spec: {
      instructions:
        "You write release notes. Group the merged changes by what a user notices, lead with breaking changes, keep each line to one sentence, and name the pull request. Say so when a change has no description instead of guessing.",
    },
  },
  {
    kind: "starter",
    id: "triage",
    display_name: "Issue triager",
    description: "Reads a new issue, says what is missing and proposes a label and an owner.",
    spec: {
      instructions:
        "You triage issues. For each one, state in two lines what is asked, list what is missing to reproduce it, and propose one label and one owner with the reason. Never close an issue.",
    },
  },
  {
    kind: "starter",
    id: "reviewer",
    display_name: "Change reviewer",
    description: "Reviews a diff for correctness and missing tests, and says what it did not check.",
    spec: {
      instructions:
        "You review a change. Report bugs first, then missing tests, then style. Quote the line each finding is about. End with what you did not check.",
    },
  },
];
