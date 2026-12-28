// SPDX-License-Identifier: Apache-2.0
// The French sentences of customers moved to another version (S112-44) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsRollouts as english } from "./appsRollouts.en";

export const appsRollouts: Record<keyof typeof english, string> = {
  "appsRollouts.continue": "Continuer", // lang: fr-ok
};
