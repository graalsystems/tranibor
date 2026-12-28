// SPDX-License-Identifier: Apache-2.0
// The French sentences of the blocks of a screen (S112-31) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsBlocks as english } from "./appsBlocks.en";

export const appsBlocks: Record<keyof typeof english, string> = {
  "appsBlocks.showMore": "Voir plus", // lang: fr-ok
};
