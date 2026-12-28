// SPDX-License-Identifier: Apache-2.0
// The French sentences of what a phone does for an app (S112-54) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsPhone as english } from "./appsPhone.en";

export const appsPhone: Record<keyof typeof english, string> = {
  "appsPhone.title": "Messages et appels", // lang: fr-ok
};
