// SPDX-License-Identifier: Apache-2.0
// The French sentences of the blocks of a screen (S112-31) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsBlocks as english } from "./appsBlocks.en";

export const appsBlocks: Record<keyof typeof english, string> = {
  "appsBlocks.showMore": "Voir plus", // lang: fr-ok
  "appsBlocks.loadFailed": "Impossible de charger la suite. Réessayez", // lang: fr-ok
  "appsBlocks.empty": "Rien ici.", // lang: fr-ok
  "appsBlocks.atLeast": "au moins {value}", // lang: fr-ok
  "appsBlocks.unavailable.feature_off": "Ceci n'est pas activé pour vous.", // lang: fr-ok
  "appsBlocks.unavailable.workflow_missing": "Ceci n'est pas encore prêt.", // lang: fr-ok
  "appsBlocks.unavailable.assistant_missing": "L'assistant n'est pas encore prêt.", // lang: fr-ok
  "appsBlocks.unavailable.other": "Ceci ne peut pas être affiché ici.", // lang: fr-ok
  "appsBlocks.today": "Aujourd'hui", // lang: fr-ok
  "appsBlocks.tomorrow": "Demain", // lang: fr-ok
  "appsBlocks.noDate": "Sans date", // lang: fr-ok
  "appsBlocks.readAll": "Tout lire", // lang: fr-ok
  "appsBlocks.readLess": "Réduire", // lang: fr-ok
  "appsBlocks.received": "Reçu depuis", // lang: fr-ok
  "appsBlocks.missedCall": "Appel manqué", // lang: fr-ok
  "appsBlocks.documents": "Pièces jointes", // lang: fr-ok
  "appsBlocks.photos": "Images", // lang: fr-ok
  "appsBlocks.openFailed": "Impossible de l'ouvrir. Réessayez", // lang: fr-ok
  "appsBlocks.close": "Fermer", // lang: fr-ok
  "appsBlocks.cancel": "Annuler", // lang: fr-ok
  "appsBlocks.working": "En cours de traitement", // lang: fr-ok
  "appsBlocks.held": "En attente de la vérification de {partner}", // lang: fr-ok
  "appsBlocks.stopped": "Arrêté", // lang: fr-ok
  "appsBlocks.done": "Fait", // lang: fr-ok
  "appsBlocks.asWritten": "{choice} tel quel", // lang: fr-ok
  "appsBlocks.withChanges": "{choice} avec vos changements", // lang: fr-ok
  "appsBlocks.sending": "Envoi…", // lang: fr-ok
  "appsBlocks.notSent": "Pas de réponse. Appuyez de nouveau : l'envoi ne part qu'une fois", // lang: fr-ok
  "appsBlocks.changed": "Ceci a changé. Regardez à nouveau", // lang: fr-ok
  "appsBlocks.already": "Déjà fait", // lang: fr-ok
  "appsBlocks.gone": "Ceci n'est plus là", // lang: fr-ok
  "appsBlocks.phoneNeeded": "Activez l'envoi sur votre téléphone. Rien n'a été envoyé", // lang: fr-ok
  "appsBlocks.delivery.queued": "Attend que votre téléphone l'envoie", // lang: fr-ok
  "appsBlocks.delivery.sending": "Votre téléphone l'envoie", // lang: fr-ok
  "appsBlocks.delivery.sent": "Envoyé depuis votre téléphone", // lang: fr-ok
  "appsBlocks.delivery.failed": "Le message n'est pas parti", // lang: fr-ok
  "appsBlocks.delivery.expired": "Le message n'est pas parti : votre téléphone ne l'a pas pris à temps", // lang: fr-ok
  "appsBlocks.delivery.in_doubt": "Nous ne savons pas s'il est parti. Regardez vos messages", // lang: fr-ok
  "appsBlocks.suspended": "Cette application est suspendue. Rien n'a été envoyé", // lang: fr-ok
  "appsBlocks.signedOut": "Reconnectez-vous. Rien n'a été envoyé", // lang: fr-ok
  "appsBlocks.invalid": "Refusé. Vérifiez ce que vous avez écrit", // lang: fr-ok
  "appsBlocks.reason": "Pourquoi ?", // lang: fr-ok
  "appsBlocks.reasonNeeded": "Dites d'abord pourquoi", // lang: fr-ok
  "appsBlocks.tickNeeded": "Cochez d'abord la case", // lang: fr-ok
  "appsBlocks.sendAll": "Tout envoyer ({count})", // lang: fr-ok
  "appsBlocks.sendAllTitle": "Vérifiez avant d'envoyer", // lang: fr-ok
  "appsBlocks.sendCount": "Envoyer ({count})", // lang: fr-ok
  "appsBlocks.remove": "Retirer {title}", // lang: fr-ok
  "appsBlocks.progress": "{done} sur {count}", // lang: fr-ok
  "appsBlocks.edited": "Modifié", // lang: fr-ok
  "appsBlocks.incomplete": "Ouvrez celui-ci pour le compléter", // lang: fr-ok
};
