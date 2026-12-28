// SPDX-License-Identifier: Apache-2.0
// The French sentences of the assistant in an app (S112-46) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsConversation as english } from "./appsConversation.en";

export const appsConversation: Record<keyof typeof english, string> = {
  "appsConversation.message": "Votre message", // lang: fr-ok
};
