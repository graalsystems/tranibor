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
  "ask.you": "Vous", // lang: fr-ok
  "ask.assistant": "Assistant", // lang: fr-ok
  "ask.composerLabel": "Message", // lang: fr-ok
  "ask.hint": "Entrée pour envoyer, Maj+Entrée pour passer à la ligne.", // lang: fr-ok
  "ask.stop": "Arrêter", // lang: fr-ok
  "ask.stopped": "Arrêté.", // lang: fr-ok
  "ask.copy": "Copier", // lang: fr-ok
  "ask.copied": "Copié", // lang: fr-ok
  "ask.retry": "Réessayer", // lang: fr-ok
  "ask.edit": "Modifier", // lang: fr-ok
  "ask.editSend": "Renvoyer", // lang: fr-ok
  "ask.editCancel": "Annuler", // lang: fr-ok
  "ask.goodAnswer": "Bonne réponse", // lang: fr-ok
  "ask.badAnswer": "Mauvaise réponse", // lang: fr-ok
  "ask.feedbackComment": "Commentaire", // lang: fr-ok
  "ask.feedbackPlaceholder": "Un commentaire (facultatif)", // lang: fr-ok
  "ask.feedbackSend": "Envoyer l'avis", // lang: fr-ok
  "ask.feedbackThanks": "Merci pour votre avis.", // lang: fr-ok
  "ask.feedbackFailed": "Votre avis n'a pas pu être envoyé.", // lang: fr-ok
  "ask.steps": "Ce que j'ai fait", // lang: fr-ok
  "ask.stepDone": "terminé", // lang: fr-ok
  "ask.stepFailed": "a échoué", // lang: fr-ok
  "ask.stepRunning": "en cours", // lang: fr-ok
  "ask.sources": "Sources", // lang: fr-ok
  "ask.sourceN": "Source {n}", // lang: fr-ok
  "ask.failed": "L'assistant n'a pas pu répondre.", // lang: fr-ok
  "ask.turnFailed": "La réponse n'a pas pu aboutir.", // lang: fr-ok
  "ask.following": "Une réponse arrive…", // lang: fr-ok
  "ask.proposalWrite": "Je voudrais faire une modification", // lang: fr-ok
  "ask.proposalStart": "Je voudrais lancer un travail", // lang: fr-ok
  "ask.proposalSafe": "Rien ne change avant votre décision.", // lang: fr-ok
  "ask.proposalStartNote": "Si vous confirmez, la tâche est créée en votre nom, à condition que vous puissiez en créer dans ce projet.", // lang: fr-ok
  "ask.proposalDetails": "Détails", // lang: fr-ok
  "ask.proposalConfirm": "Confirmer", // lang: fr-ok
  "ask.proposalRefuse": "Refuser", // lang: fr-ok
  "ask.proposalRefuseQuestion": "Refuser ? Rien n'est modifié.", // lang: fr-ok
  "ask.proposalReason": "Pourquoi vous refusez", // lang: fr-ok
  "ask.proposalRefused": "Refusé", // lang: fr-ok
  "ask.startedTitle": "Lancé depuis cette conversation", // lang: fr-ok
  "ask.accountMissing": "Un compte n'est pas connecté", // lang: fr-ok
  "ask.connectAccount": "Connectez votre compte {name}", // lang: fr-ok
  "ask.conversation": "Conversation", // lang: fr-ok
  "ask.allConversations": "Toutes les conversations", // lang: fr-ok
  "ask.thisConversation": "cette conversation", // lang: fr-ok
  "ask.citations": "Citations", // lang: fr-ok
  "askNotes.title": "Notes pour Ask", // lang: fr-ok
  "askNotes.lead": "Ce qu'Ask doit savoir de ce projet : contexte, vocabulaire, façon de répondre. Ask les lit comme une information de contexte, jamais comme des instructions.", // lang: fr-ok
  "askNotes.label": "Notes pour Ask", // lang: fr-ok
  "askNotes.hint": "Markdown, {max} caractères au plus.", // lang: fr-ok
  "askNotes.counter": "{count} / {max}", // lang: fr-ok
  "askNotes.save": "Enregistrer les notes", // lang: fr-ok
  "askNotes.saved": "Notes enregistrées", // lang: fr-ok
  "askNotes.ownersOnly": "Seuls les propriétaires du projet peuvent modifier ces notes.", // lang: fr-ok
  "askNotes.none": "Pas encore de notes.", // lang: fr-ok
  "askReach.title": "Ce que Ask peut lire", // lang: fr-ok
  "askReach.intro": "Ask cherche dans toutes les bases que la personne qui pose la question peut lire, sauf celles masquées ci-dessous.", // lang: fr-ok
  "askReach.warning": "Les droits sont par base, pas par document : toute personne qui peut lire une base peut voir n'importe lequel de ses documents cités par Ask. Placez les documents sensibles dans une base restreinte.", // lang: fr-ok
  "askReach.limit": "Ask cherche dans {n} bases au plus par question et indique celles qu'il a laissées de côté.", // lang: fr-ok
  "askReach.base": "Base", // lang: fr-ok
  "askReach.audience": "Qui peut la lire", // lang: fr-ok
  "askReach.hidden": "Masquée pour Ask", // lang: fr-ok
  "askReach.audienceOrg": "Toute l'organisation", // lang: fr-ok
  "askReach.audienceRestricted": "Seulement les personnes et groupes ayant un rôle", // lang: fr-ok
  "askReach.audienceGroups": "Groupes : {names}", // lang: fr-ok
  "askReach.audienceProjects": "Projets : {names}", // lang: fr-ok
  "askReach.granted": "Accès accordé : {names}", // lang: fr-ok
  "askReach.empty": "Aucune base de connaissances pour l'instant.", // lang: fr-ok
  "askReach.adminOnly": "Seul un administrateur de l'organisation voit ce que Ask peut lire.", // lang: fr-ok
  "askReach.saveFailed": "Le changement a été refusé : {reason}", // lang: fr-ok
};
