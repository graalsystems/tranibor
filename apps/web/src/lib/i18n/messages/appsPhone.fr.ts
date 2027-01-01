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
};
