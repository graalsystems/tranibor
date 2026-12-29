// SPDX-License-Identifier: Apache-2.0
/** The French sentences around a partner's own page, and of the platform's sheet before what it asks (S112-41). */
import type { appsPage as english } from "./appsPage.en";

// lang: fr-ok-file
export const appsPage: Record<keyof typeof english, string> = {
  "appsPage.frame": "{title}, la page de {partner}", // lang: fr-ok
  "appsPage.simple": "Vue simple", // lang: fr-ok
  "appsPage.showPage": "Voir la page", // lang: fr-ok
  "appsPage.stopped": "La page ne répond plus. Voici la vue simple.", // lang: fr-ok
  "appsPage.keepsAsking": "Cette page insiste. Continuer ?", // lang: fr-ok
  "appsPage.continue": "Continuer", // lang: fr-ok
  "appsPage.check": "À vérifier avant l'envoi", // lang: fr-ok
  "appsPage.youPress": "La page le demande. Rien ne part tant que vous n'appuyez pas.", // lang: fr-ok
  "appsPage.willBeSent": "Ce qui sera envoyé", // lang: fr-ok
  "appsPage.changed": "Différent de la fiche", // lang: fr-ok
  "appsPage.asTheCard": "Rien à écrire ici : votre choix part tel quel.", // lang: fr-ok
  "appsPage.empty": "(vide)", // lang: fr-ok
  "appsPage.yes": "Oui", // lang: fr-ok
  "appsPage.no": "Non", // lang: fr-ok
  "appsPage.cannotEmpty": "Ce champ ne peut pas rester vide", // lang: fr-ok
  "appsPage.notOffered": "Ce n'est plus possible. Rien n'a été envoyé", // lang: fr-ok
};
