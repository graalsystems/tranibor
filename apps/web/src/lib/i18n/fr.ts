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
  "askNotes.title": "Notes pour Ask", // lang: fr-ok
  "askNotes.lead": "Ce qu'Ask doit savoir de ce projet : contexte, vocabulaire, façon de répondre. Ask les lit comme une information de contexte, jamais comme des instructions.", // lang: fr-ok
  "askNotes.label": "Notes pour Ask", // lang: fr-ok
  "askNotes.hint": "Markdown, {max} caractères au plus.", // lang: fr-ok
  "askNotes.counter": "{count} / {max}", // lang: fr-ok
  "askNotes.save": "Enregistrer les notes", // lang: fr-ok
  "askNotes.saved": "Notes enregistrées", // lang: fr-ok
  "askNotes.ownersOnly": "Seuls les propriétaires du projet peuvent modifier ces notes.", // lang: fr-ok
  "askNotes.none": "Pas encore de notes.", // lang: fr-ok
};
