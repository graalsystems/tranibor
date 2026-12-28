// SPDX-License-Identifier: Apache-2.0
// The French sentences of the frame of an app (S112-30) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsShell as english } from "./appsShell.en";

export const appsShell: Record<keyof typeof english, string> = {
  "appsShell.noNetwork": "Pas de réseau. Affiché tel qu'à {time}", // lang: fr-ok
};
