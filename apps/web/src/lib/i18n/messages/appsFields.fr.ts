// SPDX-License-Identifier: Apache-2.0
// The French sentences of the fields of an app's forms (S112-12), used by S112-31 and S112-32 (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsFields as english } from "./appsFields.en";

export const appsFields: Record<keyof typeof english, string> = {
  "appsFields.required": "Remplissez ce champ", // lang: fr-ok
  "appsFields.notANumber": "Saisissez un nombre", // lang: fr-ok
  "appsFields.notWhole": "Saisissez un nombre entier", // lang: fr-ok
  "appsFields.tooSmall": "{min} au minimum", // lang: fr-ok
  "appsFields.tooLarge": "{max} au maximum", // lang: fr-ok
  "appsFields.choose": "Choisir", // lang: fr-ok
};
