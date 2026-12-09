// SPDX-License-Identifier: Apache-2.0
// The French sentences of the same screen (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { statusbar as english } from "./statusbar.en";

export const statusbar: Record<keyof typeof english, string> = {
  "statusbar.operational": "Opérationnel", // lang: fr-ok
  "statusbar.unreachable": "API injoignable", // lang: fr-ok
  "statusbar.checking": "Vérification", // lang: fr-ok
  "statusbar.agentsOne": "{count} agent au travail", // lang: fr-ok
  "statusbar.agentsMany": "{count} agents au travail", // lang: fr-ok
  "statusbar.agentsNone": "Aucun agent au travail", // lang: fr-ok
  "statusbar.spend": "{amount} ce mois-ci", // lang: fr-ok
  "statusbar.searchHint": "Rechercher ou demander", // lang: fr-ok
  "statusbar.versionTitle": "Version installée : {version}", // lang: fr-ok
  "statusbar.versionTitleBuild": "Version installée : {version}, révision {revision}", // lang: fr-ok
};
