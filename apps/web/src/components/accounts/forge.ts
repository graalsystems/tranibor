// SPDX-License-Identifier: Apache-2.0
import type { MessageKey } from "@/lib/i18n";
import type { LinkedAccount } from "@/lib/types";

export type ForgeProvider = LinkedAccount["provider"];

export const PROVIDER_LABELS: Record<ForgeProvider, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  forgejo: "Forgejo",
};

/** The instance a provider means when none is named; Forgejo is self-hosted only. */
export const DEFAULT_INSTANCES: Partial<Record<ForgeProvider, string>> = {
  github: "https://github.com",
  gitlab: "https://gitlab.com",
};

/** "GitHub", or "GitLab · gitlab.example" for an instance other than the provider's own. */
export function instanceLabel(
  provider: ForgeProvider,
  baseUrl: string,
): string {
  const name = PROVIDER_LABELS[provider] ?? provider;
  if (DEFAULT_INSTANCES[provider] === baseUrl) return name;
  return `${name} · ${baseUrl.replace(/^https?:\/\//, "")}`;
}

/** What the callback's `?link_error=` means, in words (ADR 0161): message keys, translated at render. */
export const LINK_ERRORS: Record<string, MessageKey> = {
  handshake: "admin.forge.linkError.handshake",
  denied: "admin.forge.linkError.denied",
  taken: "admin.forge.linkError.taken",
  forge_refused: "admin.forge.linkError.forgeRefused",
  forge_unreachable: "admin.forge.linkError.forgeUnreachable",
  instance_gone: "admin.forge.linkError.instanceGone",
  instance_unusable: "admin.forge.linkError.instanceUnusable",
};
