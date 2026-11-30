// SPDX-License-Identifier: Apache-2.0
// The French Ask catalogue: its accents are the point (ADR 0236, S63-53). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
/** The French message catalogue (S63-53): exactly the keys of `en.ts`, checked by a test. */
import type { Messages } from "./en";

export const fr: Messages = {
  "common.close": "Fermer", // lang: fr-ok
  "common.dismiss": "Ignorer", // lang: fr-ok
  "common.resize": "Redimensionner le panneau", // lang: fr-ok
  "common.notifications": "Notifications", // lang: fr-ok
  "ask.title": "Demander", // lang: fr-ok
  "ask.placeholder": "Demandez…", // lang: fr-ok
  "ask.send": "Envoyer", // lang: fr-ok
  "ask.newDiscussion": "Nouvelle discussion", // lang: fr-ok
  "ask.thinking": "Réflexion en cours…", // lang: fr-ok
  "ask.empty": "Posez une question sur votre travail. Les réponses citent leurs sources.", // lang: fr-ok
  "ask.openFullPage": "Ouvrir en pleine page", // lang: fr-ok
};
