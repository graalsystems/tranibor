// SPDX-License-Identifier: Apache-2.0
// The French sentences of the assistant in an app (S112-46) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsConversation as english } from "./appsConversation.en";

export const appsConversation: Record<keyof typeof english, string> = {
  "appsConversation.message": "Votre message", // lang: fr-ok
  "appsConversation.send": "Envoyer", // lang: fr-ok
  "appsConversation.you": "Vous", // lang: fr-ok
  "appsConversation.answering": "La réponse s’écrit…", // lang: fr-ok
  "appsConversation.noAnswer": "Aucune réponse n’est arrivée. Renvoyez votre message.", // lang: fr-ok
  "appsConversation.unsure": "Le serveur n’a pas répondu. Regardez à nouveau avant de le renvoyer.", // lang: fr-ok
  "appsConversation.lookAgain": "Regarder à nouveau", // lang: fr-ok
  "appsConversation.spent": "Le budget de cette discussion est épuisé.", // lang: fr-ok
  "appsConversation.full": "Cette discussion est pleine. Commencez-en une nouvelle.", // lang: fr-ok
  "appsConversation.unavailable": "L’assistant n’est pas disponible pour le moment.", // lang: fr-ok
  "appsConversation.running": "Attendez la réponse avant d’envoyer le message suivant.", // lang: fr-ok
  "appsConversation.refused": "Votre message n’a pas été envoyé.", // lang: fr-ok
  "appsConversation.unread": "La discussion n’a pas pu être lue.", // lang: fr-ok
  "appsConversation.newOne": "Nouvelle discussion", // lang: fr-ok
  "appsConversation.cardDone": "C’est fait.", // lang: fr-ok
};
