// SPDX-License-Identifier: Apache-2.0
// The French sentences of the frame of an app (S112-30) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsShell as english } from "./appsShell.en";

export const appsShell: Record<keyof typeof english, string> = {
  "appsShell.noNetwork": "Pas de réseau. Affiché tel qu'à {time}", // lang: fr-ok
  "appsShell.noNetworkYet": "Pas de réseau", // lang: fr-ok
  "appsShell.retry": "Réessayer", // lang: fr-ok
  "appsShell.loading": "Chargement", // lang: fr-ok
  "appsShell.failed": "Un problème est survenu. Réessayez.", // lang: fr-ok
  "appsShell.tabs": "Écrans", // lang: fr-ok
  "appsShell.account": "Compte", // lang: fr-ok
  "appsShell.questions": "Des questions pour vous", // lang: fr-ok
  "appsShell.answerBefore": "Répondre avant le {date}", // lang: fr-ok
  "appsShell.waiting": "{count} en attente", // lang: fr-ok
  "appsShell.notFound": "Cette page n'existe pas", // lang: fr-ok
  "appsShell.noScreen": "Il n'y a encore rien à afficher ici.", // lang: fr-ok
  "appsShell.notOpen": "Cette application ne vous est pas ouverte", // lang: fr-ok
  "appsShell.otherAddress": "Se connecter avec une autre adresse", // lang: fr-ok
  "appsShell.unknownApp": "Cette application ne peut pas être ouverte", // lang: fr-ok
  "appsShell.invitedBy": "{partner} vous invite dans cette application, pour {customer}.", // lang: fr-ok
  "appsShell.open": "Ouvrir", // lang: fr-ok
  "appsShell.opening": "Ouverture…", // lang: fr-ok
  "appsShell.noToken": "Rouvrez le lien de votre invitation, ou connectez-vous avec votre adresse.", // lang: fr-ok
  "appsShell.linkDead": "Ce lien ne peut plus être utilisé. Connectez-vous avec votre adresse.", // lang: fr-ok
  "appsShell.signInWithAddress": "Se connecter avec votre adresse", // lang: fr-ok
  "appsShell.tooMany": "Trop d'essais. Attendez quelques minutes, puis réessayez.", // lang: fr-ok
  "appsShell.signInTitle": "Connexion", // lang: fr-ok
  "appsShell.email": "Votre adresse e-mail", // lang: fr-ok
  "appsShell.sendCode": "M'envoyer un code", // lang: fr-ok
  "appsShell.codeSent": "Si {email} peut ouvrir cette application, un code vient d'y être envoyé.", // lang: fr-ok
  "appsShell.code": "Les six chiffres", // lang: fr-ok
  "appsShell.codeDead": "Ce code ne fonctionne pas. Vérifiez-le, ou demandez-en un nouveau.", // lang: fr-ok
  "appsShell.newCode": "Envoyer un nouveau code", // lang: fr-ok
  "appsShell.changeAddress": "Changer d'adresse", // lang: fr-ok
  "appsShell.address": "Adresse", // lang: fr-ok
  "appsShell.role": "Rôle", // lang: fr-ok
  "appsShell.roles.owner": "Propriétaire", // lang: fr-ok
  "appsShell.roles.editor": "Peut modifier", // lang: fr-ok
  "appsShell.roles.viewer": "Lecture seule", // lang: fr-ok
  "appsShell.sessions": "Vos connexions", // lang: fr-ok
  "appsShell.thisSession": "celle-ci", // lang: fr-ok
  "appsShell.unnamed": "Sans nom", // lang: fr-ok
  "appsShell.since": "depuis le {date}", // lang: fr-ok
  "appsShell.end": "Fermer", // lang: fr-ok
  "appsShell.endNamed": "Fermer {name}", // lang: fr-ok
  "appsShell.notifications": "Les notifications", // lang: fr-ok
  "appsShell.notifyOn": "Activer", // lang: fr-ok
  "appsShell.notifyOff": "Désactiver", // lang: fr-ok
  "appsShell.notifyIsOn": "Cet appareil est prévenu quand quelque chose vous attend.", // lang: fr-ok
  "appsShell.notifyIsOff": "Cet appareil n'est pas prévenu quand quelque chose vous attend.", // lang: fr-ok
  "appsShell.notifyDenied": "Les notifications sont refusées pour ce site. Autorisez-les dans les réglages de votre navigateur.", // lang: fr-ok
  "appsShell.notifyHomeScreen": "Sur iPhone, ajoutez d'abord l'application à l'écran d'accueil.", // lang: fr-ok
  "appsShell.notifyNone": "Les notifications ne sont pas disponibles ici.", // lang: fr-ok
  "appsShell.whoSees": "Qui peut voir mes données", // lang: fr-ok
  "appsShell.whoSeesText": "{partner} fait fonctionner cette application. Ces personnes peuvent voir ce qu'elle contient sur vous :", // lang: fr-ok
  "appsShell.noName": "Une personne sans nom", // lang: fr-ok
  "appsShell.others": "Les autres personnes de cette application", // lang: fr-ok
  "appsShell.until": "jusqu’au {date}", // lang: fr-ok
  "appsShell.copies": "Copies prises de mes données", // lang: fr-ok
  "appsShell.askCopy": "Pour obtenir une copie de vos données, demandez-la à {partner}.", // lang: fr-ok
  "appsShell.signOut": "Se déconnecter", // lang: fr-ok
  "appsShell.installTitle": "Ajoutez cette application à votre écran d'accueil", // lang: fr-ok
  "appsShell.installShare": "1. Touchez Partager, le carré avec une flèche.", // lang: fr-ok
  "appsShell.installAdd": "2. Choisissez « Sur l'écran d'accueil ».", // lang: fr-ok
  "appsShell.installDone": "Compris", // lang: fr-ok
};
