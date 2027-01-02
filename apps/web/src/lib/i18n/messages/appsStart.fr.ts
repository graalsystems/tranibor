// SPDX-License-Identifier: Apache-2.0
// The French sentences of starting a piece of work (S112-32) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsStart as english } from "./appsStart.en";

export const appsStart: Record<keyof typeof english, string> = {
  "appsStart.tryAgain": "Réessayer", // lang: fr-ok
  "appsStart.dictate": "Dicter", // lang: fr-ok
  "appsStart.stop": "Arrêter ({time})", // lang: fr-ok
  "appsStart.transcribing": "Mise par écrit en cours…", // lang: fr-ok
  "appsStart.deleteRecording": "Supprimer l’enregistrement", // lang: fr-ok
  "appsStart.micRefused": "Le micro est bloqué : autorisez-le depuis l’icône à côté de l’adresse, puis réessayez.", // lang: fr-ok
  "appsStart.micRefusedIos": "Le micro est bloqué : ouvrez Réglages, puis Apps, Safari, Micro, autorisez-le et réessayez.", // lang: fr-ok
  "appsStart.micRefusedAndroid": "Le micro est bloqué : ouvrez les Paramètres du téléphone, Applications, votre navigateur, Autorisations, autorisez le micro et réessayez.", // lang: fr-ok
  "appsStart.noMicrophone": "Aucun micro trouvé. Écrivez à la place.", // lang: fr-ok
  "appsStart.nothingHeard": "Rien n’a été entendu. Recommencez plus près du téléphone.", // lang: fr-ok
  "appsStart.dictationOff": "La dictée est désactivée. Supprimez l’enregistrement et écrivez à la place.", // lang: fr-ok
  "appsStart.dictationBusy": "Trop d’enregistrements à la fois. Le vôtre est gardé : réessayez dans une minute.", // lang: fr-ok
  "appsStart.dictationFailed": "Votre enregistrement est gardé, mais sa mise par écrit a échoué.", // lang: fr-ok
  "appsStart.addPhotos": "Ajouter des photos", // lang: fr-ok
  "appsStart.photosMax": "{max} au maximum", // lang: fr-ok
  "appsStart.tooMany": "{max} photos au maximum. Les autres n’ont pas été ajoutées.", // lang: fr-ok
  "appsStart.preparing": "Préparation…", // lang: fr-ok
  "appsStart.uploading": "Envoi…", // lang: fr-ok
  "appsStart.uploaded": "Prête", // lang: fr-ok
  "appsStart.uploadFailed": "Non envoyée", // lang: fr-ok
  "appsStart.wrongType": "Cette photo est illisible ici et n’est pas jointe. Reprenez-la en JPEG ou PNG.", // lang: fr-ok
  "appsStart.tooBig": "Ce fichier dépasse 10 Mo et n’est pas joint.", // lang: fr-ok
  "appsStart.remove": "Retirer", // lang: fr-ok
  "appsStart.removeNamed": "Retirer {name}", // lang: fr-ok
  "appsStart.retake": "Des photos n’ont pas été gardées. À reprendre : {names}", // lang: fr-ok
  "appsStart.waitPhotos": "Les photos sont en cours d’envoi.", // lang: fr-ok
  "appsStart.photoNotSent": "Une photo n’est pas arrivée : réessayez ou retirez-la.", // lang: fr-ok
  "appsStart.waitVoice": "Terminez d’abord la note vocale.", // lang: fr-ok
  "appsStart.sending": "Envoi…", // lang: fr-ok
  "appsStart.sent": "Envoyé", // lang: fr-ok
  "appsStart.see": "Voir dans {screen}", // lang: fr-ok
  "appsStart.notSent": "Pas de réponse. Votre saisie est gardée : appuyez de nouveau quand le réseau revient, ce ne sera fait qu'une fois.", // lang: fr-ok
  "appsStart.signInAgain": "Reconnectez-vous pour envoyer. Votre saisie est gardée.", // lang: fr-ok
  "appsStart.signIn": "Se connecter", // lang: fr-ok
  "appsStart.suspended": "Cette application est suspendue. Votre saisie est gardée.", // lang: fr-ok
  "appsStart.alreadyArrived": "Votre premier envoi était arrivé. Vos modifications depuis n’ont pas été envoyées.", // lang: fr-ok
  "appsStart.sendAsNew": "Envoyer comme une nouvelle demande", // lang: fr-ok
  "appsStart.refused": "Refusé. Votre saisie est gardée.", // lang: fr-ok
};
