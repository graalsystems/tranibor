// SPDX-License-Identifier: Apache-2.0
// The French sentences of what a phone does for an app (S112-54) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsPhone as english } from "./appsPhone.en";

export const appsPhone: Record<keyof typeof english, string> = {
  "appsPhone.title": "Messages et appels", // lang: fr-ok
  "appsPhone.notifyOff": "Ce téléphone ne vous prévient pas.", // lang: fr-ok
  "appsPhone.notifyDenied": "Les notifications sont bloquées pour cette application.", // lang: fr-ok
  "appsPhone.notifyPush": "Ce téléphone vous prévient dès que quelque chose vous attend.", // lang: fr-ok
  "appsPhone.notifyEvery": "Ce téléphone regarde toutes les {minutes} minutes et vous prévient. L'économie de batterie peut le retarder.", // lang: fr-ok
  "appsPhone.delay": "Une fois activé, ce téléphone regarde toutes les {minutes} minutes : une notification peut arriver avec ce retard.", // lang: fr-ok
  "appsPhone.turnOn": "Activer les notifications", // lang: fr-ok
  "appsPhone.openSettings": "Ouvrir les réglages du téléphone", // lang: fr-ok
  "appsPhone.choose": "Choisir ce qui quitte ce téléphone", // lang: fr-ok
  "appsPhone.readsNothing": "Cette version de l'application ne lit ni vos messages ni vos appels.", // lang: fr-ok
  "appsPhone.failed": "Le téléphone ne l'a pas fait. Réessayez.", // lang: fr-ok
  "appsPhone.newer": "Une version plus récente de l'application est disponible : {version}.", // lang: fr-ok
  "appsPhone.howToInstall": "Voir comment l'installer", // lang: fr-ok
  "appsPhone.pageTitle": "L'application pour votre téléphone", // lang: fr-ok
  "appsPhone.none": "Ce serveur ne propose pas d'application.", // lang: fr-ok
  "appsPhone.noneHint": "Tout ce que vous faites ici fonctionne dans le navigateur de votre téléphone.", // lang: fr-ok
  "appsPhone.addsTitle": "Ce que l'application ajoute", // lang: fr-ok
  "appsPhone.addsSignedIn": "Vous restez connecté, et un lien d'invitation ou son QR code l'ouvre.", // lang: fr-ok
  "appsPhone.addsNotify": "Elle peut vous prévenir que quelque chose vous attend.", // lang: fr-ok
  "appsPhone.addsMessages": "Messages et appels manqués : quand l'application le propose, vous choisissez ce qui quitte ce téléphone. Rien n'est lu avant votre accord.", // lang: fr-ok
  "appsPhone.installTitle": "L'installer sur ce téléphone", // lang: fr-ok
  "appsPhone.installNeeds": "Android 10 ou plus récent. Il n'y a pas de fichier pour iPhone : utilisez cette application dans le navigateur.", // lang: fr-ok
  "appsPhone.download": "Télécharger l'application (version {version})", // lang: fr-ok
  "appsPhone.stepOpen": "Ouvrez le fichier téléchargé.", // lang: fr-ok
  "appsPhone.stepAllow": "Quand le téléphone le demande, autorisez votre navigateur à installer des applications, puis appuyez sur Installer.", // lang: fr-ok
  "appsPhone.restrictedTitle": "Si une autorisation est refusée : les paramètres restreints", // lang: fr-ok
  "appsPhone.restrictedWhy": "Les versions récentes d'Android bloquent certaines autorisations d'une application installée depuis un fichier.", // lang: fr-ok
  "appsPhone.restrictedRefused": "Essayez une fois l'autorisation dans l'application, pour que le téléphone la refuse.", // lang: fr-ok
  "appsPhone.restrictedOpen": "Dans les réglages du téléphone, ouvrez Applications, puis cette application.", // lang: fr-ok
  "appsPhone.restrictedMenu": "Ouvrez le menu en haut à droite, choisissez Autoriser les paramètres restreints, et confirmez.", // lang: fr-ok
  "appsPhone.restrictedBack": "Revenez à l'application et donnez l'autorisation. Le nom des menus change d'un téléphone à l'autre.", // lang: fr-ok
  "appsPhone.managedTitle": "Ou la faire installer", // lang: fr-ok
  "appsPhone.managed": "Quand votre organisation gère votre téléphone, son administrateur peut installer le même fichier.", // lang: fr-ok
  "appsPhone.digestTitle": "Vérifier le fichier", // lang: fr-ok
  "appsPhone.digest": "SHA-256 du fichier :", // lang: fr-ok
};
