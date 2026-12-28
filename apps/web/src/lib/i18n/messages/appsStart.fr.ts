// SPDX-License-Identifier: Apache-2.0
// The French sentences of starting a piece of work (S112-32) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsStart as english } from "./appsStart.en";

export const appsStart: Record<keyof typeof english, string> = {
  "appsStart.tryAgain": "Réessayer", // lang: fr-ok
};
