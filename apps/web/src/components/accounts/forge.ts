// SPDX-License-Identifier: Apache-2.0
import type { MessageKey } from "@/lib/i18n";
import type { LinkedAccount } from "@/lib/types";

export type LinkProvider = LinkedAccount["provider"];
export type ChatProvider = "slack" | "entra" | "notion";
export type ForgeProvider = Exclude<LinkProvider, ChatProvider>;

export const PROVIDER_LABELS: Record<ForgeProvider, string> = {
  github: "GitHub",
  gitlab: "GitLab",
  forgejo: "Forgejo",
};

/** A chat tool's accounts are proven by signing in and never declared (ADR 0245): not offered when declaring. */
export const CHAT_LABELS: Record<ChatProvider, string> = {
  slack: "Slack",
  entra: "Microsoft Entra",
  notion: "Notion",
};

/** The instance a provider means when none is named; Forgejo is self-hosted only. */
export const DEFAULT_INSTANCES: Partial<Record<ForgeProvider, string>> = {
  github: "https://github.com",
  gitlab: "https://gitlab.com",
};

/** "GitHub", or "GitLab · gitlab.example" for an instance other than the provider's own. */
export function instanceLabel(provider: LinkProvider, baseUrl: string): string {
  if (provider in CHAT_LABELS) {
    return `${CHAT_LABELS[provider as ChatProvider]} · ${baseUrl.replace(/^https?:\/\//, "")}`;
  }
  const name = PROVIDER_LABELS[provider as ForgeProvider] ?? provider;
  if (DEFAULT_INSTANCES[provider as ForgeProvider] === baseUrl) return name;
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
  foreign_workspace: "admin.forge.linkError.foreignWorkspace",
  instance_unusable: "admin.forge.linkError.instanceUnusable",
};
