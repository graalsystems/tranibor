// SPDX-License-Identifier: Apache-2.0
/**
 * My runner (S89-54, ADR 0262, ADR 0264): what a person's own runner says of its machines, and the next
 * step that connects Claude on each of them. Pure functions; the screens live in `components/runners/`.
 *
 * Nothing here reads, builds or asks for a credential: an instance announces the provider NAMES whose
 * sign-in it holds (`providers`), and the next step is the link or the command the person runs on their
 * own machine, where the token is typed into the vendor's flow and never into a page (ADR 0264 §4).
 */
import install from "./outpost-install.json";
import { outpostImage } from "./outpost-install";
import type { AuthMethods, PersonalRunnerInstance } from "./types";

/** The link that opens the desktop app's native Connect Claude window; it carries nothing (ADR 0243 amendment). */
export const CONNECT_CLAUDE_LINK = "tranibor://connect-claude";
/** The provider name an instance announces while its Claude token is present (ADR 0264 §4). */
export const CLAUDE = "claude";
/** The command of a personal installation: the terminal passes the person's standard input through (ADR 0243 §5). */
export const LOCAL_LOGIN_COMMAND = "tranibor local runner login claude";
/** Where a run is told to find its person's runner. */
export const MY_RUNNERS_PATH = "/me/runners";

export type ConnectClaudeStep =
  | { kind: "link"; href: string }
  | { kind: "cli"; command: string }
  | { kind: "docker"; command: string };

/** Claude is connected on an instance while it announces the provider; the page never sees more. */
export function claudeConnected(instance: Pick<PersonalRunnerInstance, "providers">): boolean {
  return instance.providers.includes(CLAUDE);
}

/** The volume a runner's image keeps its state in when its owner runs it by hand. */
export const STATE_VOLUME = "tranibor-outpost-state";

/** `docker run` of the daemon's image to keep the token in its state volume: standard input, never an argument. */
export function dockerLoginCommand(release: string | null): string {
  return `docker run --rm -i -v ${STATE_VOLUME}:${install.state_dir} ${outpostImage(release)} personal login claude`;
}

/**
 * The next step that connects Claude on an instance, one of three, the first that applies:
 *  - on a hosted deployment (the organisation posture) a machine runs the desktop app's runner-only mode,
 *    whose window the link `tranibor://connect-claude` opens, except a Windows machine, which has no native
 *    runner and runs the daemon's image (ADR 0262 §10): the `docker run` of that image;
 *  - on a personal installation the terminal's command, which `tranibor local` supervises the runner for.
 * `facts.platform` is only what the machine said of itself, used here to choose which words to show.
 */
export function connectClaudeStep(
  posture: AuthMethods["posture"] | undefined,
  instance: Pick<PersonalRunnerInstance, "facts">,
  release: string | null,
): ConnectClaudeStep {
  if (posture === "personal") return { kind: "cli", command: LOCAL_LOGIN_COMMAND };
  if ((instance.facts.platform ?? "").toLowerCase().startsWith("windows")) {
    return { kind: "docker", command: dockerLoginCommand(release) };
  }
  return { kind: "link", href: CONNECT_CLAUDE_LINK };
}

/** The run stopped for its person's sign-in, which only its runner can say (S89-23). */
export const SIGN_IN_STOP = "subscription_login_required";

export function stoppedForSignIn(result: { reason?: string | null } | null | undefined): boolean {
  return result?.reason === SIGN_IN_STOP;
}

/** Where a run executed, as placement recorded it: `platform` or `outpost:<id>` (ADR 0262 §7). */
export function executedWhere(executedAt: string | null | undefined): "platform" | "runner" | null {
  if (!executedAt) return null;
  return executedAt.startsWith("outpost:") ? "runner" : "platform";
}
