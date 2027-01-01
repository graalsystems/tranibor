// SPDX-License-Identifier: Apache-2.0
// The French sentences of customers moved to another version (S112-44) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsRollouts as english } from "./appsRollouts.en";

export const appsRollouts: Record<keyof typeof english, string> = {
  "appsRollouts.title": "Mises à jour", // lang: fr-ok
  "appsRollouts.adminApps": "Tous les clients", // lang: fr-ok
  "appsRollouts.reading": "les mises à jour", // lang: fr-ok
  "appsRollouts.app": "Application", // lang: fr-ok
  "appsRollouts.none": "Aucun client n'a encore d'application. Ajoutez d'abord un client.", // lang: fr-ok
  "appsRollouts.onOne": "1 client est en {version}", // lang: fr-ok
  "appsRollouts.on": "{n} clients sont en {version}", // lang: fr-ok
  "appsRollouts.installed": "La version {version} est installée.", // lang: fr-ok
  "appsRollouts.run.title": "Mise à jour vers {version}", // lang: fr-ok
  "appsRollouts.run.planned": "Sur le point de démarrer", // lang: fr-ok
  "appsRollouts.run.running": "Mise à jour en cours", // lang: fr-ok
  "appsRollouts.run.waiting": "En attente de votre décision", // lang: fr-ok
  "appsRollouts.run.stopped": "Arrêtée", // lang: fr-ok
  "appsRollouts.run.done": "Terminée", // lang: fr-ok
  "appsRollouts.run.started": "Lancée {when}", // lang: fr-ok
  "appsRollouts.run.waitingHelp": "Les premiers clients ont été traités. Vérifiez-les, puis continuez avec les autres, ou arrêtez. Rien ne bouge d'ici là.", // lang: fr-ok
  "appsRollouts.run.waitingLeftOne": "1 client pas encore commencé.", // lang: fr-ok
  "appsRollouts.run.waitingLeft": "{n} clients pas encore commencés.", // lang: fr-ok
  "appsRollouts.run.back": "Pour revenir à une version antérieure, arrêtez d'abord cette mise à jour.", // lang: fr-ok
  "appsRollouts.count.planned": "{n} à venir", // lang: fr-ok
  "appsRollouts.count.running": "{n} en cours", // lang: fr-ok
  "appsRollouts.count.done": "{n} à jour", // lang: fr-ok
  "appsRollouts.count.unchanged": "{n} y étaient déjà", // lang: fr-ok
  "appsRollouts.count.failed": "{n} en échec", // lang: fr-ok
  "appsRollouts.count.skipped": "{n} écartés", // lang: fr-ok
  "appsRollouts.step.planned": "Pas commencé", // lang: fr-ok
  "appsRollouts.step.running": "En cours", // lang: fr-ok
  "appsRollouts.step.done": "Mis à jour", // lang: fr-ok
  "appsRollouts.step.unchanged": "Y était déjà", // lang: fr-ok
  "appsRollouts.step.failed": "Échec", // lang: fr-ok
  "appsRollouts.step.skipped": "Écarté", // lang: fr-ok
  "appsRollouts.check.planned": "Peut être mis à jour", // lang: fr-ok
  "appsRollouts.check.running": "Mise à jour en cours", // lang: fr-ok
  "appsRollouts.check.done": "Peut être mis à jour", // lang: fr-ok
  "appsRollouts.check.unchanged": "Y est déjà", // lang: fr-ok
  "appsRollouts.check.failed": "Ne peut pas être mis à jour", // lang: fr-ok
  "appsRollouts.check.skipped": "Serait écarté", // lang: fr-ok
  "appsRollouts.why.workflow_edited": "Quelqu'un a modifié un workflow, une planification ou un déclencheur dans le projet de ce client, et une mise à jour ne l'écrase jamais. Reportez la modification dans le plugin, ou retirez-la, puis relancez la mise à jour.", // lang: fr-ok
  "appsRollouts.why.setting_invalid": "Un réglage de ce client ne convient pas à la nouvelle version. Corrigez-le, puis relancez la mise à jour.", // lang: fr-ok
  "appsRollouts.why.version_changed": "La version de ce client a changé entre-temps. Vérifiez ce qui changerait, puis relancez la mise à jour.", // lang: fr-ok
  "appsRollouts.why.error": "La plateforme n'a pas pu mettre ce client à jour.", // lang: fr-ok
  "appsRollouts.openWorkflow": "Ouvrir le workflow « {name} »", // lang: fr-ok
  "appsRollouts.openSchedule": "Ouvrir les réglages de la planification « {name} »", // lang: fr-ok
  "appsRollouts.openTrigger": "Ouvrir le déclencheur « {name} »", // lang: fr-ok
  "appsRollouts.fix": "Corriger sur la page du client", // lang: fr-ok
  "appsRollouts.missing": "Avec cette version :", // lang: fr-ok
  "appsRollouts.changesOne": "1 changement", // lang: fr-ok
  "appsRollouts.changes": "{n} changements", // lang: fr-ok
  "appsRollouts.continue": "Continuer", // lang: fr-ok
  "appsRollouts.continueAskOne": "1 client de plus passe en {version}.", // lang: fr-ok
  "appsRollouts.continueAsk": "{n} clients de plus passent en {version}.", // lang: fr-ok
  "appsRollouts.stop": "Arrêter", // lang: fr-ok
  "appsRollouts.stopAsk": "Ce qui est fait reste fait. Les clients pas encore commencés gardent leur version.", // lang: fr-ok
  "appsRollouts.goBack": "Revenir à {version}", // lang: fr-ok
  "appsRollouts.goBackAskOne": "1 client revient à {version}. Ses utilisateurs retrouvent les écrans d'avant.", // lang: fr-ok
  "appsRollouts.goBackAsk": "{n} clients reviennent à {version}. Leurs utilisateurs retrouvent les écrans d'avant.", // lang: fr-ok
  "appsRollouts.customers": "Les clients et leurs versions", // lang: fr-ok
  "appsRollouts.target": "Version visée", // lang: fr-ok
  "appsRollouts.targetInstalled": "{version} (installée)", // lang: fr-ok
  "appsRollouts.check": "Voir ce qui changerait", // lang: fr-ok
  "appsRollouts.checking": "Vérification…", // lang: fr-ok
  "appsRollouts.checkOne": "Passage à {version} : {ok} peuvent être mis à jour, {blocked} ne le peuvent pas. Rien n'a encore changé.", // lang: fr-ok
  "appsRollouts.closeCheck": "Revoir tous les clients", // lang: fr-ok
  "appsRollouts.allOne": "Mettre à jour 1 client", // lang: fr-ok
  "appsRollouts.all": "Mettre à jour {n} clients", // lang: fr-ok
  "appsRollouts.allAskOne": "1 client passe en {version}.", // lang: fr-ok
  "appsRollouts.allAsk": "{n} clients passent en {version} : les premiers maintenant, les autres quand vous le direz.", // lang: fr-ok
  "appsRollouts.nothing": "Aucun client ne peut passer à cette version.", // lang: fr-ok
  "appsRollouts.firstHelp": "Cochez ceux qui passent en premier. Sans choix, ce sont les trois clients qui ont le moins de travail en cours.", // lang: fr-ok
  "appsRollouts.goesFirst": "{name} passe en premier", // lang: fr-ok
  "appsRollouts.first": "En premier", // lang: fr-ok
  "appsRollouts.oneAtATime": "Cette édition ne déplace pas plusieurs clients à la fois : mettez-les à jour un par un, avec le bouton de chaque ligne.", // lang: fr-ok
  "appsRollouts.open": "Une mise à jour est ouverte : terminez-la ou arrêtez-la avant d'en lancer une autre.", // lang: fr-ok
  "appsRollouts.update": "Mettre à jour", // lang: fr-ok
  "appsRollouts.updateAsk": "{name} passe de {from} à {version}.", // lang: fr-ok
  "appsRollouts.upToDate": "Déjà en cette version", // lang: fr-ok
  "appsRollouts.col.customer": "Client", // lang: fr-ok
  "appsRollouts.col.version": "Version", // lang: fr-ok
  "appsRollouts.col.state": "État", // lang: fr-ok
  "appsRollouts.col.why": "À savoir", // lang: fr-ok
};
