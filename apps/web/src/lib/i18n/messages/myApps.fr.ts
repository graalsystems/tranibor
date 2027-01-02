// SPDX-License-Identifier: Apache-2.0
// The French sentences of a member's own apps (ADR 0401). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { myApps as english } from "./myApps.en";

export const myApps: Record<keyof typeof english, string> = {
  "myApps.title": "Mes applications", // lang: fr-ok
  "myApps.intro": "Des applications qui travaillent avec vos propres comptes. Vous seul lisez ce qu’elles contiennent.", // lang: fr-ok
  "myApps.loading": "Chargement…", // lang: fr-ok
  "myApps.off": "Votre organisation a désactivé les applications personnelles. Les vôtres ne lisent et n’envoient plus rien. Vous pouvez les exporter ou les retirer.", // lang: fr-ok
  "myApps.none": "Aucune application ne vous est encore proposée.", // lang: fr-ok
  "myApps.willDo": "Elle pourra :", // lang: fr-ok
  "myApps.mayDo": "Ce qu’elle peut lire et faire", // lang: fr-ok
  "myApps.asYou": "Avec votre propre compte.", // lang: fr-ok
  "myApps.asOrganisation": "Avec le compte de l’organisation.", // lang: fr-ok
  "myApps.reads": "Lire : {names}", // lang: fr-ok
  "myApps.does": "Agir, à chaque fois après votre accord : {names}", // lang: fr-ok
  "myApps.unshown": "{operation} envoie aussi une référence que la carte ne montre pas : {names}", // lang: fr-ok
  "myApps.install": "Installer pour moi", // lang: fr-ok
  "myApps.open": "Ouvrir", // lang: fr-ok
  "myApps.connect": "Connecter votre compte chez {name}", // lang: fr-ok
  "myApps.version": "version {version}", // lang: fr-ok
  "myApps.status.ready": "Prête", // lang: fr-ok
  "myApps.status.incomplete": "Pas encore prête", // lang: fr-ok
  "myApps.status.suspended": "Suspendue", // lang: fr-ok
  "myApps.settings": "Réglages", // lang: fr-ok
  "myApps.update.title": "La version {version} est disponible", // lang: fr-ok
  "myApps.update.adds": "Elle demande plus que ce que vous avez accepté :", // lang: fr-ok
  "myApps.update.nothingMore": "Elle ne demande rien que vous n’ayez déjà accepté.", // lang: fr-ok
  "myApps.update.accept": "Accepter et mettre à jour", // lang: fr-ok
  "myApps.phone.ask": "Ouvrir sur mon téléphone", // lang: fr-ok
  "myApps.phone.valid": "Valable une fois, pour vous seul, pendant {left}. Scannez-le avec votre téléphone et ne le montrez à personne.", // lang: fr-ok
  "myApps.phone.qr": "QR code qui ouvre cette application sur votre téléphone", // lang: fr-ok
  "myApps.phone.expired": "Ce code a expiré. Demandez-en un nouveau.", // lang: fr-ok
  "myApps.export.ask": "Exporter mes données", // lang: fr-ok
  "myApps.export.preparing": "En préparation", // lang: fr-ok
  "myApps.export.ready": "Prêt", // lang: fr-ok
  "myApps.export.failed": "Échec : redemandez", // lang: fr-ok
  "myApps.export.expired": "Expiré : redemandez", // lang: fr-ok
  "myApps.export.download": "Télécharger", // lang: fr-ok
  "myApps.remove": "Retirer", // lang: fr-ok
  "myApps.removeAsk": "Retirer cette application et effacer tout ce qu’elle contient ? C’est irréversible.", // lang: fr-ok
};
