// SPDX-License-Identifier: Apache-2.0
// The French messages of the project pages and their settings (app/p, components/project-settings, components/project) (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { project as english } from "./project.en";

export const project: Record<keyof typeof english, string> = {
  "project.actions.title": "Actions gouvernées", // lang: fr-ok
  "project.actions.reading": "Lecture…", // lang: fr-ok
  "project.actions.noneTitle": "Aucune action pour l'instant", // lang: fr-ok
  "project.actions.none":
    "Un outil soumis à approbation, ou une étape qui écrit ailleurs, en propose une.", // lang: fr-ok
  "project.actions.action": "L'action", // lang: fr-ok
  "project.actions.status": "Statut", // lang: fr-ok
  "project.actions.proposedBy": "Proposée par", // lang: fr-ok
  "project.actions.effects": "Effets", // lang: fr-ok
  "project.actions.done": "{done}/{total} faits", // lang: fr-ok
  "project.actions.more": "Plus", // lang: fr-ok
  "project.action.reading": "Lecture de l'action…", // lang: fr-ok
  "project.action.actions": "Les actions", // lang: fr-ok
  "project.action.imported":
    "Proposée par un historique de démonstration : y répondre enregistre la décision et ne joue rien.", // lang: fr-ok
  "project.action.proposedBy": "{kind} · proposée par {who}", // lang: fr-ok
  "project.action.found": "Ce qu'une personne a constaté", // lang: fr-ok
  "project.action.decision": "Décision", // lang: fr-ok
  "project.action.noDecision": "Aucune décision enregistrée.", // lang: fr-ok
  "project.action.decisionBy": "{decision} par {by}", // lang: fr-ok
  "project.action.signedIn": "(connecté {minutes} min avant)", // lang: fr-ok
  "project.action.effects": "Effets", // lang: fr-ok
  "project.action.notStarted": "Pas démarré", // lang: fr-ok
  "project.action.key": "Clé {key} · {attempts} tentative(s)", // lang: fr-ok
  "project.action.undoneBy": "Annulé par {effect}", // lang: fr-ok
  "project.action.nothingUndoesIt": "Rien ne défait cette étape : elle ne déclare aucune compensation.", // lang: fr-ok
  "project.action.notKnownYet": "Ce texte n'est pas encore connu", // lang: fr-ok
  "project.action.notKnownYetText":
    "Il est calculé quand l'étape s'exécute : ce qui sera envoyé ne peut pas être montré. Son modèle :", // lang: fr-ok
  "project.action.fileNotShown": "Le fichier {name} ne peut pas être affiché", // lang: fr-ok
  "project.action.fileNotShownText":
    "Le ticket n'a pas ce fichier avec le contenu proposé par cette action. L'appel serait refusé.", // lang: fr-ok
  "project.action.sendsNothing": "Elle n'envoie aucune valeur.", // lang: fr-ok
  "project.action.sendsLater": "Une valeur entre ‹ › est connue une fois l'étape nommée exécutée.", // lang: fr-ok
  "project.action.whyAPerson": "Pourquoi une personne décide", // lang: fr-ok
  "project.action.conditionMatched": "La condition d'approbation ({level}) a été satisfaite par les arguments de cet appel, en {path}.", // lang: fr-ok
  "project.action.rule": "Demande {asked} approbation(s), de : {roles}.", // lang: fr-ok
  "project.action.inGroup": "du groupe {group}", // lang: fr-ok
  "project.action.approvalsGiven": "{given} sur {asked} données pour l'appel tel qu'il est.", // lang: fr-ok
  "project.action.changedArguments": "{by} a approuvé en modifiant les arguments :", // lang: fr-ok
  "project.action.argument": "Argument", // lang: fr-ok
  "project.action.proposed": "Proposé", // lang: fr-ok
  "project.action.changedTo": "Modifié en", // lang: fr-ok
  "project.action.changeWaits": "L'appel modifié par {by} attend qu'une autre personne le confirme.", // lang: fr-ok
  "project.action.changeConfirmed": "L'appel modifié a été confirmé par {by}.", // lang: fr-ok
  "project.action.changeRejected": "L'appel modifié a été rejeté par {by}.", // lang: fr-ok
  "project.action.rejectedBy": "Rejetée par {by}", // lang: fr-ok
  "project.action.agentReadsReason": "L'agent qui a proposé l'appel lit cette raison.", // lang: fr-ok
  "project.agents.projectAgents": "Agents du projet", // lang: fr-ok
  "project.agents.ownLead":
    "Les agents que possède ce projet : son responsable les modifie, et ils ne tournent que dans ses workflows.", // lang: fr-ok
  "project.agents.noneYet":
    "Aucun pour l'instant. Dérivez un agent commun dans ce projet, ou écrivez-en un.", // lang: fr-ok
  "project.agents.builtinOne":
    "Ses workflows font encore tourner {count} agent intégré : {link}.", // lang: fr-ok
  "project.agents.builtinMany":
    "Ses workflows font encore tourner {count} agents intégrés : {link}.", // lang: fr-ok
  "project.agents.seeImplicit": "voir Agents implicites", // lang: fr-ok
  "project.agents.forkedFrom": "dérivé de {slug} v{version}", // lang: fr-ok
  "project.agents.behind": " (en retard)", // lang: fr-ok
  "project.agents.newProjectAgent": "Nouvel agent de projet", // lang: fr-ok
  "project.agents.pinned": "Agents épinglés", // lang: fr-ok
  "project.agents.reading": "Lecture…", // lang: fr-ok
  "project.agents.nothingPinned": "Rien d'épinglé", // lang: fr-ok
  "project.agents.nothingPinnedText":
    "Un acteur de workflow qui nomme un agent fait tourner sa version de production ; épinglez-en un pour conserver une révision ou suivre un canal, et le restreindre.", // lang: fr-ok
  "project.agents.refused": "refusé", // lang: fr-ok
  "project.agents.channelTitle": "Les versions que fait tourner ce projet", // lang: fr-ok
  "project.agents.runs": "Ce projet fait tourner :", // lang: fr-ok
  "project.agents.channelLabel": "Versions que fait tourner ce projet", // lang: fr-ok
  "project.agents.production": "Versions de production", // lang: fr-ok
  "project.agents.testing": "Versions de test", // lang: fr-ok
  "project.agents.candidateNote":
    "Chaque agent qui a une révision en test la fait tourner ici. Les agents sans rien en test font tourner la production. Un épinglage fixe ci-dessous l'emporte toujours.", // lang: fr-ok
  "project.agents.stableNote":
    "Chaque agent fait tourner ici sa révision de production, sauf épinglage ci-dessous. Une part des dossiers peut encore faire tourner la révision de test d'un agent (son canari).", // lang: fr-ok
  "project.agents.followsTesting": "suit le test", // lang: fr-ok
  "project.agents.followsProduction": "suit la production", // lang: fr-ok
  "project.agents.fixedRevision": "révision fixe", // lang: fr-ok
  "project.agents.tightened": "Restreint", // lang: fr-ok
  "project.agents.unpin": "Désépingler", // lang: fr-ok
  "project.agents.pinRefused": "épinglage refusé", // lang: fr-ok
  "project.agents.pinTitle": "Épingler un agent", // lang: fr-ok
  "project.agents.effective": "Ce qu'obtient une exécution", // lang: fr-ok
  "project.agents.searchPins": "Rechercher dans les épinglages : agent, révision, canal…", // lang: fr-ok
  "project.agents.searchRuns": "Rechercher : acteur, workflow, agent, rôle, modèle…", // lang: fr-ok
  "project.agents.unpinMany":
    "Désépingler ces {n} agent(s) : {agents} ? Leurs workflows exécutent désormais leur version de production.", // lang: fr-ok
  "project.agents.unpinManyTightened":
    "Désépingler ces {n} agent(s) : {agents} ? Leurs workflows exécutent désormais leur version de production, et les limites resserrées ici sont perdues.", // lang: fr-ok
  "project.agents.registry": "le registre des agents", // lang: fr-ok
  "project.agents.nothingToPin": "Aucun agent du registre ne peut être épinglé à ce projet : enregistrez-en un, ou créez un agent de projet.", // lang: fr-ok
  "project.agents.back": "Retour aux agents du projet", // lang: fr-ok
  "project.agents.agent": "L'agent", // lang: fr-ok
  "project.agents.follow": "Suivre", // lang: fr-ok
  "project.agents.followProduction": "Suivre la production", // lang: fr-ok
  "project.agents.followTesting": "Suivre le test", // lang: fr-ok
  "project.agents.fixed": "Révision fixe", // lang: fr-ok
  "project.agents.revision": "Révision", // lang: fr-ok
  "project.agents.dailyBudget": "Budget quotidien, abaissé (USD)", // lang: fr-ok
  "project.agents.maxTurns": "Tours maximum, abaissés", // lang: fr-ok
  "project.agents.pin": "Épingler", // lang: fr-ok
  "project.agents.implicit": "Agents implicites", // lang: fr-ok
  "project.agents.implicitLead":
    "Les acteurs de workflow qui tournent comme agents sans en nommer un : chacun fait tourner le playbook intégré de la plateforme pour son rôle — ouvrez-en un pour voir son prompt, son modèle et ses outils. Pas d'instructions modifiables, pas de versions, pas de coûts propres. Enregistrez-en un, puis nommez-le dans le workflow ({code}).", // lang: fr-ok
  "project.agents.implicitNone":
    "Aucun : chaque agent des workflows de ce projet est dans le registre.", // lang: fr-ok
  "project.agents.registeredWith":
    "Enregistré avec le playbook {role} pour instructions : nommez-le dans {workflow} — actors.{actor}.agent: {slug}", // lang: fr-ok
  "project.agents.registeredWithout":
    "Enregistré sans instructions (le playbook n'a pas pu être lu) : nommez-le dans {workflow} — actors.{actor}.agent: {slug}", // lang: fr-ok
  "project.agents.registrationRefused": "enregistrement refusé", // lang: fr-ok
  "project.agents.role": " · rôle {role}", // lang: fr-ok
  "project.agents.exists": "{slug} existe : nommez-le dans le workflow", // lang: fr-ok
  "project.agents.register": "Enregistrer", // lang: fr-ok
  "project.agents.whatItRuns": "Ce qu'il fait tourner", // lang: fr-ok
  "project.agents.whatItRunsSummary": "prompt, modèle, outils", // lang: fr-ok
  "project.agents.thisProjectRuns": "Les agents que fait tourner ce projet", // lang: fr-ok
  "project.agents.noAgentStep":
    "Aucun workflow actif de ce projet n'a d'étape d'agent.", // lang: fr-ok
  "project.agents.actor": "Acteur", // lang: fr-ok
  "project.agents.workflow": "Le workflow", // lang: fr-ok
  "project.agents.whatRuns": "Ce qui tourne", // lang: fr-ok
  "project.agents.model": "Modèle", // lang: fr-ok
  "project.agents.pinnedSuffix": " · épinglé", // lang: fr-ok
  "project.agents.notInRegistry":
    "nomme {slug}, qui n'est pas dans le registre", // lang: fr-ok
  "project.agents.builtin": "agent intégré{playbook} — {link}", // lang: fr-ok
  "project.agents.playbook": " · playbook {role}", // lang: fr-ok
  "project.agents.seeWhat": "voir ce qu'il fait tourner", // lang: fr-ok
  "project.agents.agentOwn": "celui de l'agent", // lang: fr-ok
  "project.board.created": "Créé {key} · {here}", // lang: fr-ok
  "project.board.openHere": "l'ouvrir ici", // lang: fr-ok
  "project.board.openIssue": "ouvrir l'issue", // lang: fr-ok
  "project.board.truncated":
    "Le tableau montre les {count} dossiers les plus récents de ce projet (au plus {cap}) ; les plus anciens n'y figurent pas.", // lang: fr-ok
  "project.board.noWorkflow":
    "Aucun workflow nommé {name} dans ce projet. {all}", // lang: fr-ok
  "project.board.seeAll": "Voir tous les workflows", // lang: fr-ok
  "project.board.switcherLabel": "Workflow du tableau", // lang: fr-ok
  "project.board.allWorkflows": "Tous les workflows", // lang: fr-ok
  "project.board.default": "(par défaut)", // lang: fr-ok
  "project.findings.refused": "action refusée", // lang: fr-ok
  "project.runs.heading": "Exécutions", // lang: fr-ok
  "project.runs.read": "les exécutions", // lang: fr-ok
  "project.runs.none": "Aucune exécution pour l'instant : les étapes d'un dossier s'exécutent ici dès qu'il démarre.", // lang: fr-ok
  "project.runs.search": "Rechercher dans les exécutions : dossier, étape, agent, statut, modèle…", // lang: fr-ok
  "project.runs.filter": "Statut", // lang: fr-ok
  "project.runs.all": "Toutes", // lang: fr-ok
  "project.runs.queued": "En file", // lang: fr-ok
  "project.runs.running": "En cours", // lang: fr-ok
  "project.runs.succeeded": "Réussies", // lang: fr-ok
  "project.runs.failed": "Échouées", // lang: fr-ok
  "project.runs.cancelled": "Annulées", // lang: fr-ok
  "project.runs.timedOut": "Expirées", // lang: fr-ok
  "project.runs.run": "Exécution", // lang: fr-ok
  "project.runs.workItem": "Dossier", // lang: fr-ok
  "project.runs.step": "Étape", // lang: fr-ok
  "project.runs.attempt": "tentative {n}", // lang: fr-ok
  "project.runs.agent": "L'agent", // lang: fr-ok
  "project.runs.status": "Statut", // lang: fr-ok
  "project.runs.started": "Démarrée", // lang: fr-ok
  "project.runs.duration": "Durée", // lang: fr-ok
  "project.runs.cost": "Coût", // lang: fr-ok
  "project.runs.model": "Modèle", // lang: fr-ok
  "project.runs.stop": "Arrêter", // lang: fr-ok
  "project.runs.why": "Pourquoi", // lang: fr-ok
  "project.runs.stopQuestion":
    "Arrêter maintenant ces {n} exécution(s) : {runs} ? Leurs dossiers attendent alors une personne.", // lang: fr-ok
  "project.items.heading": "Dossiers", // lang: fr-ok
  "project.items.read": "les dossiers", // lang: fr-ok
  "project.items.none": "Aucun dossier pour l'instant : déposez-en un, ou laissez un déclencheur ou l'outil de suivi les apporter.", // lang: fr-ok
  "project.items.search": "Rechercher dans les dossiers : clé, titre, workflow, état, détenteur…", // lang: fr-ok
  "project.items.key": "Clé", // lang: fr-ok
  "project.items.title": "Titre", // lang: fr-ok
  "project.items.workflow": "Le workflow", // lang: fr-ok
  "project.items.state": "État", // lang: fr-ok
  "project.items.paused": "En pause", // lang: fr-ok
  "project.items.holder": "Détenu par", // lang: fr-ok
  "project.items.runs": "Exécutions", // lang: fr-ok
  "project.items.duration": "Durée", // lang: fr-ok
  "project.items.cost": "Coût", // lang: fr-ok
  "project.items.created": "Créé", // lang: fr-ok
  "project.items.closed": "Clos", // lang: fr-ok
  "project.items.board": "Tableau", // lang: fr-ok
  "project.items.list": "Liste", // lang: fr-ok
  "project.items.back": "Retour aux dossiers", // lang: fr-ok
  "project.items.pause": "Mettre en pause", // lang: fr-ok
  "project.items.resume": "Reprendre", // lang: fr-ok
  "project.items.stop": "Arrêter", // lang: fr-ok
  "project.items.why": "Pourquoi", // lang: fr-ok
  "project.items.stopQuestion":
    "Arrêter ces {n} dossier(s) : {keys} ? Une exécution en cours est annulée avec votre motif, et le dossier se termine.", // lang: fr-ok
  "project.findings.title": "Constats", // lang: fr-ok
  "project.findings.filter": "Filtrer par statut", // lang: fr-ok
  "project.findings.all": "Tous", // lang: fr-ok
  "project.findings.pending": "À trier", // lang: fr-ok
  "project.findings.created": "Dossier créé", // lang: fr-ok
  "project.findings.duplicates": "Doublons", // lang: fr-ok
  "project.findings.dismissed": "Écartés", // lang: fr-ok
  "project.findings.held": "En attente d'un lot", // lang: fr-ok
  "project.findings.severity": "Gravité", // lang: fr-ok
  "project.findings.type": "Genre", // lang: fr-ok
  "project.findings.titleColumn": "Titre", // lang: fr-ok
  "project.findings.evidence": "Preuve", // lang: fr-ok
  "project.findings.origin": "Origine", // lang: fr-ok
  "project.findings.status": "Statut", // lang: fr-ok
  "project.findings.agentReady": "Rendre agent-ready", // lang: fr-ok
  "project.findings.duplicate": "Doublon", // lang: fr-ok
  "project.findings.dismiss": "Écarter", // lang: fr-ok
  "project.findings.read": "les constats", // lang: fr-ok
  "project.findings.none": "Aucun constat", // lang: fr-ok
  "project.findings.found": "Trouvé", // lang: fr-ok
  "project.findings.search": "Rechercher dans les constats : titre, genre, preuve, dossier…", // lang: fr-ok
  "project.findings.bulkCreate": "Créer les dossiers", // lang: fr-ok
  "project.findings.createQuestion":
    "Créer un dossier dans l'outil de suivi pour chacun de ces {n} constat(s) : {titles} ?", // lang: fr-ok
  "project.findings.agentReadyQuestion":
    "Rendre agent-ready les dossiers de ces {n} constat(s) ? Leur workflow démarre et ses exécutions dépensent : {titles}.", // lang: fr-ok
  "project.findings.duplicateQuestion":
    "Marquer ces {n} constat(s) comme doublons ? Ils quittent le tri : {titles}.", // lang: fr-ok
  "project.findings.dismissQuestion":
    "Écarter ces {n} constat(s) ? Ils sont enregistrés comme non pertinents : {titles}.", // lang: fr-ok
  "project.newWorkflow.refused": "publication refusée", // lang: fr-ok
  "project.newWorkflow.title": "Nouveau workflow", // lang: fr-ok
  "project.newWorkflow.name": "Nom", // lang: fr-ok
  "project.newWorkflow.nameHint":
    "Lettres minuscules, chiffres et tirets — par ex. offboarding", // lang: fr-ok
  "project.newWorkflow.taken":
    "Un workflow nommé {name} existe déjà — publier remplacerait sa version active", // lang: fr-ok
  "project.newWorkflow.startFrom": "Partir de", // lang: fr-ok
  "project.newWorkflow.openTaken":
    "{open} pour le modifier, ou choisissez un autre nom.", // lang: fr-ok
  "project.newWorkflow.open": "Ouvrir {name}", // lang: fr-ok
  "project.newWorkflow.makeDefault":
    "En faire le workflow par défaut du projet", // lang: fr-ok
  "project.newWorkflow.publish": "Publier {name}", // lang: fr-ok
  "project.newWorkflow.theWorkflow": "le workflow", // lang: fr-ok
  "project.history.republishedAs":
    "v{version} republiée en v{published} : les nouveaux dossiers y naissent, ceux en cours finissent sur la leur", // lang: fr-ok
  "project.history.republished": "v{version} republiée", // lang: fr-ok
  "project.history.refused": "restauration refusée", // lang: fr-ok
  "project.history.reading": "Lecture de l'historique…", // lang: fr-ok
  "project.history.versionsOf": "Versions de {name}", // lang: fr-ok
  "project.history.version": "N° de version", // lang: fr-ok
  "project.history.status": "Statut", // lang: fr-ok
  "project.history.publishedBy": "Publiée par", // lang: fr-ok
  "project.history.when": "Quand", // lang: fr-ok
  "project.history.checksum": "Empreinte", // lang: fr-ok
  "project.history.actions": "Gestes", // lang: fr-ok
  "project.history.active": "En vigueur", // lang: fr-ok
  "project.history.superseded": "Remplacée", // lang: fr-ok
  "project.history.republish": "Republier v{version}", // lang: fr-ok
  "project.history.cancel": "Annuler", // lang: fr-ok
  "project.history.restore": "Restaurer v{version}", // lang: fr-ok
  "project.history.compare": "Comparer", // lang: fr-ok
  "project.history.from": "De", // lang: fr-ok
  "project.history.to": "À", // lang: fr-ok
  "project.history.identical": "v{before} et v{after} sont identiques.", // lang: fr-ok
  "project.history.changes": "Changements de v{before} à v{after}", // lang: fr-ok
  "project.history.added": "ajouté : ", // lang: fr-ok
  "project.history.removed": "retiré : ", // lang: fr-ok
  "project.health.eyebrow": "Santé", // lang: fr-ok
  "project.health.title": "Les {weeks} dernières semaines", // lang: fr-ok
  "project.health.what": "la santé du projet", // lang: fr-ok
  "project.health.empty": "Aucun ticket né, terminé ou ouvert ces semaines-là.", // lang: fr-ok
  "project.health.drifting": "Mesures qui dérivent", // lang: fr-ok
  "project.health.drift.notDelivered": "Part non livrée en hausse de {change} en {week}", // lang: fr-ok
  "project.health.drift.cost": "Coût par ticket livré en hausse de {change} en {week}", // lang: fr-ok
  "project.health.drift.decisions": "Décisions humaines par ticket livré en hausse de {change} en {week}", // lang: fr-ok
  "project.health.fromFindings": "Nés de constats", // lang: fr-ok
  "project.health.born": "Tickets nés : {count}", // lang: fr-ok
  "project.health.delivered": "Livrés", // lang: fr-ok
  "project.health.notDelivered": "{share} refusés ou annulés", // lang: fr-ok
  "project.health.costPerDelivered": "Coût par ticket livré", // lang: fr-ok
  "project.health.decisionsPerDelivered": "Décisions humaines par ticket livré", // lang: fr-ok
  "project.health.people": "Personnes qui ont décidé : {people}, la plus sollicitée en a pris {share}", // lang: fr-ok
  "project.health.byThePlatform": "Décisions prises par la plateforme selon une règle", // lang: fr-ok
  "project.health.leadTime": "Délai médian", // lang: fr-ok
  "project.health.week": "Semaine", // lang: fr-ok
  "project.health.col.born": "Nés (de constats)", // lang: fr-ok
  "project.health.col.delivered": "Livrés", // lang: fr-ok
  "project.health.col.notDelivered": "Refusés ou annulés", // lang: fr-ok
  "project.health.col.cost": "Coût par livré", // lang: fr-ok
  "project.health.col.decisions": "Décisions humaines (personnes)", // lang: fr-ok
  "project.health.col.platform": "Par la plateforme", // lang: fr-ok
  "project.health.col.leadTime": "Délai", // lang: fr-ok
  "project.health.inProgress": "en cours", // lang: fr-ok
  "project.health.cell.born": "{born} ({found})", // lang: fr-ok
  "project.health.cell.decisions": "{total} ({people})", // lang: fr-ok
  "project.health.withheld": "Tickets que vous ne pouvez pas lire, comptés nulle part ci-dessus : {count}", // lang: fr-ok
  "project.home.readProvisioning": "le provisionnement", // lang: fr-ok
  "project.home.provisioning": "Provisionnement", // lang: fr-ok
  "project.home.waitingFirstStep": "En attente de la première étape…", // lang: fr-ok
  "project.home.activeTickets": "Dossiers actifs", // lang: fr-ok
  "project.home.firstPass": "PR fusionnées du premier coup", // lang: fr-ok
  "project.home.cycleTime": "Temps de cycle médian", // lang: fr-ok
  "project.home.cost": "Coût", // lang: fr-ok
  "project.home.last14": "Les 14 derniers jours", // lang: fr-ok
  "project.home.spendBy": "Dépenses par agent, workflow, dossier", // lang: fr-ok
  "project.home.exportCsv": "Exporter en csv", // lang: fr-ok
  "project.home.readCosts": "les coûts", // lang: fr-ok
  "project.home.noSpend": "Aucune dépense enregistrée.", // lang: fr-ok
  "project.home.total": "Total", // lang: fr-ok
  "project.home.dailyBudget": "Budget quotidien", // lang: fr-ok
  "project.home.toolsOne": "Outils du catalogue · {count} appel", // lang: fr-ok
  "project.home.toolsMany": "Outils du catalogue · {count} appels", // lang: fr-ok
  "project.home.delivery": "Livraison", // lang: fr-ok
  "project.home.readDora": "les mesures de livraison", // lang: fr-ok
  "project.home.noDeployment":
    "Aucun déploiement en production enregistré sur la période.", // lang: fr-ok
  "project.home.deploymentFrequency": "Fréquence de déploiement", // lang: fr-ok
  "project.home.leadTime": "Délai de livraison", // lang: fr-ok
  "project.home.changeFailureRate": "Taux d'échec des changements", // lang: fr-ok
  "project.home.timeToRestore": "Délai de rétablissement", // lang: fr-ok
  "project.home.tickets": "Dossiers", // lang: fr-ok
  "project.home.mostRecent": "Les plus récents", // lang: fr-ok
  "project.home.readTickets": "les dossiers", // lang: fr-ok
  "project.home.noTicket":
    "Aucun dossier pour l'instant — une demande déposée sur le tableau arrive ici.", // lang: fr-ok
  "project.home.ticket": "Dossier", // lang: fr-ok
  "project.home.title": "Titre", // lang: fr-ok
  "project.home.state": "État", // lang: fr-ok
  "project.home.size": "Taille", // lang: fr-ok
  "project.home.levelElite": "Élite", // lang: fr-ok
  "project.home.levelHigh": "Élevé", // lang: fr-ok
  "project.home.levelMedium": "Moyen", // lang: fr-ok
  "project.home.levelLow": "Faible", // lang: fr-ok
  "project.home.noVerdict": "Pas de verdict", // lang: fr-ok
  "project.home.samples": " · {count} échantillon(s)", // lang: fr-ok
  "project.home.notEnoughData": " · données insuffisantes", // lang: fr-ok
  "project.layout.projects": "Projets", // lang: fr-ok
  "project.item.loading": "Chargement…", // lang: fr-ok
  "project.item.board": "Tableau", // lang: fr-ok
  "project.item.heldBy": "Tenu par {person} dans une session de code depuis {when}.", // lang: fr-ok
  "project.item.heldByUnknown": "une personne", // lang: fr-ok
  "project.item.heldByWhy":
    "Ce ticket est en pause pendant qu'elle y travaille en local, dans son propre outil de code. Il reprend quand elle le rend ou que la session se termine.", // lang: fr-ok
  "project.item.pendingMigration":
    "Passe au workflow {workflow} à la reprise : {by} l'a demandé {when}, pendant la pause.", // lang: fr-ok
  "project.item.commentPosted": "Commentaire publié.", // lang: fr-ok
  "project.item.refused": "refusé", // lang: fr-ok
  "project.item.stopQuestion":
    "Arrêter ce dossier ? Son exécution est annulée et il quitte le workflow — il ne reprend pas, il faudra le déposer de nouveau.", // lang: fr-ok
  "project.item.stopConfirm": "Arrêter le dossier", // lang: fr-ok
  "project.item.deadTitle": "Ce dossier est mort.", // lang: fr-ok
  "project.item.deadBody":
    "Son interpréteur s'est arrêté{status}{activity} : il ne bougera plus tant qu'il n'aura pas été redémarré.", // lang: fr-ok
  "project.item.deadIn": " dans {activity}", // lang: fr-ok
  "project.item.brief.title": "Ce que les étapes ont répondu", // lang: fr-ok
  "project.item.brief.suggestions": "{who} suggère", // lang: fr-ok
  "project.item.brief.approve": "Recommandation de {who} : approuver", // lang: fr-ok
  "project.item.brief.sendBack": "Recommandation de {who} : renvoyer", // lang: fr-ok
  "project.item.decisionAwaited": "Décision attendue", // lang: fr-ok
  "project.item.importedDecision":
    "Cette demande a été importée pour une démonstration : y répondre enregistre la décision, auditée ; aucun workflow ne fait tourner ce dossier, donc aucun agent ne tourne et rien n'est écrit hors de Tranibor.", // lang: fr-ok
  "project.item.about": "À propos de ce dossier", // lang: fr-ok
  "project.item.size": "Taille", // lang: fr-ok
  "project.item.risk": "Risque", // lang: fr-ok
  "project.item.filed": "Déposé", // lang: fr-ok
  "project.item.closed": "Clos", // lang: fr-ok
  "project.item.spent": "Dépensé", // lang: fr-ok
  "project.item.ofAbout": "sur environ {amount}", // lang: fr-ok
  "project.item.issue": "Issue liée", // lang: fr-ok
  "project.item.pullRequest": "Demande de fusion", // lang: fr-ok
  "project.item.journey": "Parcours", // lang: fr-ok
  "project.item.journeyUnreadable":
    "Le parcours ne peut pas être lu : {message}", // lang: fr-ok
  "project.item.journeyLoading": "Chargement du parcours…", // lang: fr-ok
  "project.item.history": "Historique et productions", // lang: fr-ok
  "project.item.costPerStage": "Coût par étape", // lang: fr-ok
  "project.item.costExplained":
    "Une ligne par exécution. Une exécution inachevée est relancée — par le workflow jusqu'à sa limite, ou après la réponse d'une personne — et chaque exécution relit le dossier et le dépôt : son coût s'additionne.", // lang: fr-ok
  "project.item.stage": "Étape", // lang: fr-ok
  "project.item.backendModel": "Moteur · modèle", // lang: fr-ok
  "project.item.tokens": "Jetons", // lang: fr-ok
  "project.item.cost": "Coût", // lang: fr-ok
  "project.item.result": "Résultat", // lang: fr-ok
  "project.item.noRun": "Aucune exécution pour l'instant", // lang: fr-ok
  "project.item.total": "Total : {amount}", // lang: fr-ok
  "project.item.estimated": "· estimé {median} (p80 {p80})", // lang: fr-ok
  "project.item.over": "⚠ dépassé", // lang: fr-ok
  "project.item.timeline": "Chronologie", // lang: fr-ok
  "project.item.nothing": "Rien à afficher", // lang: fr-ok
  "project.item.more": "Plus", // lang: fr-ok
  "project.item.files": "Fichiers", // lang: fr-ok
  "project.item.received": "Messages reçus depuis la demande", // lang: fr-ok
  "project.item.missedCall": "Appel manqué", // lang: fr-ok
  "project.item.artifacts": "Artefacts", // lang: fr-ok
  "project.item.artifactsUnreadable":
    "les artefacts ne peuvent pas être lus : {message}", // lang: fr-ok
  "project.item.artifactsLoading": "chargement des artefacts…", // lang: fr-ok
  "project.item.handOffs": "Passations", // lang: fr-ok
  "project.library.title": "Bibliothèque de workflows", // lang: fr-ok
  "project.library.lead":
    "Les workflows que ce projet peut adopter. Adopter en copie un dans le projet — les changements ultérieurs de la bibliothèque sont proposés, jamais appliqués — et installe les agents que fournit la plateforme. Aucun plugin n'est installé d'ici.", // lang: fr-ok
  "project.library.back": "Retour aux workflows du projet", // lang: fr-ok
  "project.library.search": "Rechercher", // lang: fr-ok
  "project.library.repository": "Dépôt", // lang: fr-ok
  "project.library.any": "Tous les workflows", // lang: fr-ok
  "project.library.without": "Ne demande aucun dépôt", // lang: fr-ok
  "project.library.with": "Livre du code depuis un dépôt", // lang: fr-ok
  "project.library.read": "la bibliothèque de workflows", // lang: fr-ok
  "project.library.noneTitle": "Aucun workflow", // lang: fr-ok
  "project.library.none": "Rien dans la bibliothèque ne correspond.", // lang: fr-ok
  "project.library.reading": "Lecture…", // lang: fr-ok
  "project.library.more": "Plus", // lang: fr-ok
  "project.library.needsRepo": "Demande un dépôt", // lang: fr-ok
  "project.library.agentsOf": "Agents de {name}", // lang: fr-ok
  "project.library.people": "Personnes : {groups}", // lang: fr-ok
  "project.library.noRepoHere":
    "Ce projet ne nomme aucun dépôt : ce workflow ne pourrait pas tourner ici.", // lang: fr-ok
  "project.library.cannotAdopt":
    "Ne peut pas être adopté tant qu'un administrateur de l'organisation n'a pas installé le plugin qui fournit {agents}.", // lang: fr-ok
  "project.library.adopt": "Adopter {name}", // lang: fr-ok
  "project.library.refused": "adoption refusée", // lang: fr-ok
  "project.library.needsHere": "Ce dont {name} a besoin ici", // lang: fr-ok
  "project.library.state.configured": "configuré", // lang: fr-ok
  "project.library.state.provided": "fourni", // lang: fr-ok
  "project.library.state.missing": "manquant", // lang: fr-ok
  "project.library.nameHere": "Nom dans ce projet", // lang: fr-ok
  "project.library.makeDefault": "En faire le workflow par défaut du projet", // lang: fr-ok
  "project.library.adoptAs": "Adopter sous le nom {name}", // lang: fr-ok
  "project.library.cancel": "Annuler", // lang: fr-ok
  "project.library.readingLabel": "Lecture de la bibliothèque de workflows", // lang: fr-ok
  "project.map.notRead": "La carte apparaît une fois le workflow lu…", // lang: fr-ok
  "project.map.toolbar": "Modifier le workflow", // lang: fr-ok
  "project.map.addStep": "Ajouter une étape", // lang: fr-ok
  "project.map.actors": "Acteurs", // lang: fr-ok
  "project.map.settings": "Paramètres du workflow", // lang: fr-ok
  "project.map.draftNote":
    "Chaque modification va dans un brouillon ; rien ne tourne avant que vous le publiiez.", // lang: fr-ok
  "project.map.graph": "Graphe", // lang: fr-ok
  "project.map.view": "Vue", // lang: fr-ok
  "project.map.list": "Liste", // lang: fr-ok
  "project.map.diagram": "Diagramme", // lang: fr-ok
  "project.map.newTransitionTo": "Nouvelle transition de {from} vers {to}", // lang: fr-ok
  "project.map.newTransition": "Nouvelle transition depuis {from}", // lang: fr-ok
  "project.map.cancel": "Annuler", // lang: fr-ok
  "project.map.connect": "Relier à…", // lang: fr-ok
  "project.map.outOf": "Une nouvelle transition au départ de {state}", // lang: fr-ok
  "project.map.thisStep": "Cette étape", // lang: fr-ok
  "project.map.thisAgent": "Cet agent", // lang: fr-ok
  "project.map.addAfter": "Ajouter une étape après celle-ci", // lang: fr-ok
  "project.map.changeTitle": "Modifier une étape", // lang: fr-ok
  "project.map.change":
    "Choisissez une étape sur le graphe pour voir ce qu'elle fait, la modifier, ajouter l'étape qui la suit, ou la relier à un autre état (clic, ou Tab puis Entrée). Dans la vue liste, faites glisser un état sur un autre pour tracer une nouvelle transition.", // lang: fr-ok
  "project.memory.decisionRefused": "décision refusée", // lang: fr-ok
  "project.memory.creationRefused": "Création refusée", // lang: fr-ok
  "project.memory.memory": "Mémoire", // lang: fr-ok
  // lang: fr-ok
  "project.memory.failing":
    "La mémoire de ce projet ne répond pas : les runs ne reçoivent aucune mémoire et ce qu'ils apprennent n'est pas enregistré ({detail}).", // lang: fr-ok
  // lang: fr-ok
  "project.memory.failingReader":
    "La mémoire de ce projet est en échec : les runs peuvent ne recevoir aucune mémoire et ce qu'ils apprennent peut ne pas être enregistré. Un administrateur du projet peut voir l'erreur.", // lang: fr-ok
  // lang: fr-ok
  "project.memory.unfed":
    "Aucun des {runs} runs des {weeks} dernières semaines n'a reçu de mémoire : elle est vide, ou rien ne correspondait à leur travail.", // lang: fr-ok
  "project.memory.thisProject": "Ce projet", // lang: fr-ok
  "project.memory.agentOwn": "La mémoire propre d'un agent", // lang: fr-ok
  "project.memory.organisation": "Organisation (lecture seule ici)", // lang: fr-ok
  "project.memory.agent": "L'agent", // lang: fr-ok
  "project.memory.new": "Nouvelle mémoire de projet", // lang: fr-ok
  "project.memory.search": "Rechercher", // lang: fr-ok
  "project.memory.searchLabel": "Rechercher dans la mémoire", // lang: fr-ok
  "project.memory.searchPlaceholder": "Arrondi, incident, convention de test…", // lang: fr-ok
  "project.memory.validFrom": "Valide à partir du {from}", // lang: fr-ok
  "project.memory.validTo": " jusqu'au {to}", // lang: fr-ok
  "project.memory.inForce": " (en vigueur)", // lang: fr-ok
  "project.memory.source": " · origine {source}", // lang: fr-ok
  "project.memory.read": "la mémoire", // lang: fr-ok
  "project.memory.noResult": "Aucune mémoire pour « {query} »", // lang: fr-ok
  "project.memory.proposed": "Faits proposés par les agents", // lang: fr-ok
  "project.memory.globalDecided":
    "Ce que les agents proposent à une mémoire de l'organisation est décidé par un administrateur, dans {registry}.", // lang: fr-ok
  "project.memory.registry": "le registre de l'organisation", // lang: fr-ok
  "project.memory.chooseAgent":
    "Choisissez un agent pour lire sa mémoire propre.", // lang: fr-ok
  "project.memory.proposedBy": "Proposé par l'exécution {run}", // lang: fr-ok
  "project.memory.accept": "Accepter", // lang: fr-ok
  "project.memory.reject": "Rejeter", // lang: fr-ok
  "project.memory.more": "Plus", // lang: fr-ok
  "project.memory.readProposed": "les faits proposés", // lang: fr-ok
  "project.memory.noPending": "Aucun fait en attente", // lang: fr-ok
  "project.memory.readOnly": "Lue par les seules exécutions de ce projet.", // lang: fr-ok
  "project.memory.slug": "Identifiant", // lang: fr-ok
  "project.memory.name": "Nom", // lang: fr-ok
  "project.memory.description": "Descriptif", // lang: fr-ok
  "project.memory.create": "Créer", // lang: fr-ok
  "project.network.title": "Accès réseau", // lang: fr-ok
  "project.network.read": "l'accès réseau", // lang: fr-ok
  "project.network.allowed": "Hôtes autorisés", // lang: fr-ok
  "project.network.noInternet":
    "Pas d'internet : une exécution ne joint aucun hôte hors de la plateforme.", // lang: fr-ok
  "project.network.repository": "{host} · dépôt", // lang: fr-ok
  "project.network.denied": "Hôtes refusés", // lang: fr-ok
  "project.network.none": "Aucun.", // lang: fr-ok
  "project.network.perHost": "Requêtes par minute, par hôte", // lang: fr-ok
  "project.network.perRun": "Requêtes par minute, par exécution", // lang: fr-ok
  "project.network.noCap": "sans plafond", // lang: fr-ok
  "project.network.webTools": "Outils web intégrés", // lang: fr-ok
  "project.network.allowedValue": "Autorisés", // lang: fr-ok
  "project.network.off": "Désactivés", // lang: fr-ok
  "project.network.clamps":
    "L'accès réseau de l'organisation abaisse celui de ce projet :", // lang: fr-ok
  "project.network.capProblem":
    "{label} : un nombre entier à partir de 1, ou vide pour aucun plafond", // lang: fr-ok
  "project.network.perHostCap": "Plafond par hôte (requêtes par minute)", // lang: fr-ok
  "project.network.perRunCap": "Plafond par exécution (requêtes par minute)", // lang: fr-ok
  "project.network.orgCaps": "l'organisation le plafonne à {limit}", // lang: fr-ok
  "project.network.orgSwitchesOff": "l'organisation les désactive", // lang: fr-ok
  "project.network.saved": "Accès réseau enregistré", // lang: fr-ok
  "project.network.thisProject": "L'accès réseau de ce projet", // lang: fr-ok
  "project.network.allowedHint":
    "Un par ligne. Un hôte couvre ses sous-domaines, *.example.com seulement les sous-domaines, * tout hôte public. Aucun : pas d'internet.", // lang: fr-ok
  "project.network.deniedHint":
    "Un par ligne. Un hôte refusé l'emporte sur un hôte autorisé.", // lang: fr-ok
  "project.network.capHint": "Vide : le projet ne fixe pas de plafond propre.", // lang: fr-ok
  "project.network.webToolsLabel":
    "Les agents peuvent utiliser les outils web intégrés de leur CLI (WebFetch, WebSearch)", // lang: fr-ok
  "project.network.flagged":
    "{what} : {reason}. L'enregistrement est refusé tant que ce n'est pas dans les limites.", // lang: fr-ok
  "project.network.savedInto":
    "Enregistré dans la politique du projet, sous {key}. La part de l'organisation est sur la page Administration.", // lang: fr-ok
  "project.network.save": "Enregistrer l'accès réseau", // lang: fr-ok
  "project.connections.title": "Connexions", // lang: fr-ok
  "project.connections.lead":
    "Les systèmes externes dont les workflows de ce projet ont besoin, et pourquoi. Un secret est saisi une fois et stocké chiffré ; la console montre ensuite seulement qu'il est défini. Les systèmes que toute l'organisation partage — un annuaire, des serveurs MCP — sont déclarés dans {admin}. Tous les systèmes auxquels un projet peut se connecter sont dans {types}.", // lang: fr-ok
  "project.connections.adminLink": "Admin › connecteurs", // lang: fr-ok
  "project.connections.typesLink": "les types de connecteurs", // lang: fr-ok
  "project.knowledgeMemory.title": "Connaissances et mémoire", // lang: fr-ok
  "project.knowledgeMemory.lead":
    "Les documents que lisent les exécutions et ce dont le projet se souvient d'une exécution à l'autre.", // lang: fr-ok
  "project.knowledgeMemory.knowledge": "Connaissances", // lang: fr-ok
  "project.knowledgeMemory.basesOne":
    "{count} base de connaissances servie à ce projet.", // lang: fr-ok
  "project.knowledgeMemory.basesMany":
    "{count} bases de connaissances servies à ce projet.", // lang: fr-ok
  "project.knowledgeMemory.reading": "Lecture…", // lang: fr-ok
  "project.knowledgeMemory.openKnowledge": "Ouvrir Connaissances", // lang: fr-ok
  "project.knowledgeMemory.memory": "Mémoire", // lang: fr-ok
  "project.knowledgeMemory.memoryOn":
    "La mémoire est active : les exécutions se souviennent et proposent des notes.", // lang: fr-ok
  "project.knowledgeMemory.memoryOff":
    "La mémoire est désactivée dans la politique de ce projet.", // lang: fr-ok
  "project.knowledgeMemory.openMemory": "Ouvrir Mémoire", // lang: fr-ok
  "project.knowledgeMemory.switched":
    " · activée ou désactivée dans la politique des garde-fous (memory.enabled)", // lang: fr-ok
  "project.danger.title": "Zone de danger", // lang: fr-ok
  "project.danger.lead":
    "Des gestes qui arrêtent le travail du projet. Chacun demande d'abord une confirmation.", // lang: fr-ok
  "project.danger.card": "Suspendre, archiver, supprimer", // lang: fr-ok
  "project.danger.suspend": "Suspendre", // lang: fr-ok
  "project.danger.suspendExplained":
    "— aucune nouvelle exécution ne démarre et rien n'est supprimé ; le projet reste lisible.", // lang: fr-ok
  "project.danger.suspended": " Il est suspendu.", // lang: fr-ok
  "project.danger.suspendConfirm": "Suspendre le projet", // lang: fr-ok
  "project.danger.suspendQuestion":
    "Suspendre {slug} ? Les exécutions en cours se terminent ; aucune nouvelle ne démarre.", // lang: fr-ok
  "project.danger.archive": "Archiver", // lang: fr-ok
  "project.danger.archiveExplained":
    "— retire le projet : il quitte les listes et son travail s'arrête. Cela ne s'annule pas depuis la console.", // lang: fr-ok
  "project.danger.archived": " Il est archivé.", // lang: fr-ok
  "project.danger.archiveConfirm": "Archiver le projet", // lang: fr-ok
  "project.danger.archiveQuestion":
    "Archiver {slug} ? Son travail s'arrête et il quitte les listes de projets.", // lang: fr-ok
  "project.danger.erase": "Supprimer définitivement", // lang: fr-ok
  "project.danger.eraseExplained":
    "— un projet archivé seulement : ses dossiers, exécutions, fichiers et réglages sont supprimés ; ses dépenses restent dans celles de l'organisation ; son identifiant n'est jamais redonné. Rien ne le fait revenir.", // lang: fr-ok
  "project.danger.eraseConfirm": "Supprimer le projet définitivement", // lang: fr-ok
  "project.danger.eraseQuestion":
    "Supprimer {slug} définitivement ? Ses dossiers, exécutions, livrables et toutes les copies qu'on en a faites, ses réglages et ses secrets disparaissent. C'est irréversible.", // lang: fr-ok
  "project.danger.eraseType": "Tapez {slug} pour confirmer", // lang: fr-ok
  "project.danger.erasedLeft": "Supprimé. Reste hors de la plateforme, pour qui l'exploite : {left}", // lang: fr-ok
  "project.confidential.mark": "Confidentiel", // lang: fr-ok
  "project.confidential.markTitle": "Seuls les membres de ce projet l'ouvrent.", // lang: fr-ok
  "project.confidential.title": "Qui peut ouvrir ce projet", // lang: fr-ok
  "project.confidential.switch": "Réserver ce projet à ses membres", // lang: fr-ok
  "project.confidential.lead": "Quand c'est activé, seules les personnes qui ont un rôle sur ce projet peuvent l'ouvrir : un rôle sur l'organisation ne l'ouvre plus.", // lang: fr-ok
  "project.confidential.needsOwnRole": "Pour réserver ce projet à ses membres, ou le rouvrir, donnez-vous d'abord un rôle sur ce projet, depuis la page Membres.", // lang: fr-ok
  "project.confidential.forbidden": "Vous n'avez pas le droit de changer cela. Un responsable de projet ou un administrateur de l'organisation qui a un rôle sur le projet peut le faire.", // lang: fr-ok
  "project.confidential.failed": "Le changement n'a pas été enregistré.", // lang: fr-ok
  "project.confidential.keepTitle": "Réserver {name} à ses membres ?", // lang: fr-ok
  "project.confidential.openTitle": "Rouvrir {name} à l'organisation ?", // lang: fr-ok
  "project.confidential.keepConfirm": "Réserver aux membres", // lang: fr-ok
  "project.confidential.openConfirm": "Ouvrir à l'organisation", // lang: fr-ok
  "project.confidential.cancel": "Annuler", // lang: fr-ok
  "project.confidential.reading": "Lecture des accès…", // lang: fr-ok
  "project.confidential.noList": "La liste des membres n'a pas pu être lue : les personnes concernées ne peuvent pas être affichées.", // lang: fr-ok
  "project.confidential.keeps": "Gardent l'accès, par leur rôle sur ce projet : {n}", // lang: fr-ok
  "project.confidential.alreadyIn": "Ont un rôle sur ce projet : {n}", // lang: fr-ok
  "project.confidential.loses": "Perdent l'accès, car elles n'ont qu'un rôle sur l'organisation : {n}", // lang: fr-ok
  "project.confidential.regains": "Peuvent de nouveau l'ouvrir, par leur rôle sur l'organisation : {n}", // lang: fr-ok
  "project.confidential.losesUnnamed": "Les personnes qui n'ont qu'un rôle sur l'organisation perdent l'accès. Vous ne pouvez pas voir qui elles sont.", // lang: fr-ok
  "project.confidential.regainsUnnamed": "Les personnes qui ont un rôle sur l'organisation peuvent de nouveau l'ouvrir. Vous ne pouvez pas voir qui elles sont.", // lang: fr-ok
  "project.confidential.administrators": "Les administrateurs de l'organisation sans rôle sur ce projet lisent toujours le journal d'audit, les montants dépensés et ses membres. Ils peuvent se donner un rôle sur ce projet, et le journal l'enregistre.", // lang: fr-ok
  "project.people.title": "Personnes", // lang: fr-ok
  "project.people.lead":
    "Les personnes et les groupes du fournisseur d'identité que demandent les workflows. Ils sont gérés dans Membres ; rien n'est dupliqué ici.", // lang: fr-ok
  "project.people.members": "Membres", // lang: fr-ok
  "project.people.none": "Aucun membre n'est encore affecté à ce projet.", // lang: fr-ok
  "project.people.count": "{count} sur ce projet : {roles}.", // lang: fr-ok
  "project.people.countAtLeast":
    "Au moins {count} sur ce projet : {roles} (davantage dans Membres).", // lang: fr-ok
  "project.people.gap": "{title} : {detail}", // lang: fr-ok
  "project.people.rule.title": "Qui répond d'un travail", // lang: fr-ok
  "project.people.rule.lead": "Un travail ouvert a toujours un responsable. Quand personne n'est nommé, cette règle le propose à quelqu'un, qui l'accepte ou non.", // lang: fr-ok
  "project.people.rule.techLead": "Responsable technique", // lang: fr-ok
  "project.people.rule.techLeadAutomatic": "Automatique : le plus ancien responsable de projet", // lang: fr-ok
  "project.people.rule.now": "Aujourd'hui : {detail}", // lang: fr-ok
  "project.people.rule.rule": "Quand personne n'est nommé, le proposer", // lang: fr-ok
  "project.people.rule.ruleHint": "Les mainteneurs sont les responsables de projet et les approbateurs. Celui qui porte le moins de travaux ouverts passe en premier.", // lang: fr-ok
  "project.people.rule.toTechLead": "au responsable technique", // lang: fr-ok
  "project.people.rule.inTurn": "aux mainteneurs, à tour de rôle", // lang: fr-ok
  "project.people.rule.hours": "Délai pour accepter, en heures", // lang: fr-ok
  "project.people.rule.hoursHint": "Passé ce délai, le travail revient au responsable technique. Ce qui est proposé au responsable technique n'expire pas.", // lang: fr-ok
  "project.people.rule.hoursWrong": "Un nombre entier d'heures, de 1 à {ceiling}.", // lang: fr-ok
  "project.people.rule.advance": "Peut être accepté à l'avance", // lang: fr-ok
  "project.people.rule.advanceHint": "Une personne peut accepter à l'avance, dans son compte, ce qu'on lui propose. Ici, pour les travaux ouverts par qui ?", // lang: fr-ok
  "project.people.rule.advance.none": "personne : chacun attend la personne", // lang: fr-ok
  "project.people.rule.advance.mine": "la personne elle-même", // lang: fr-ok
  "project.people.rule.advance.maintainers": "les mainteneurs", // lang: fr-ok
  "project.people.rule.advance.members": "n'importe quel membre du projet", // lang: fr-ok
  "project.people.rule.save": "Enregistrer la règle", // lang: fr-ok
  "project.people.rule.saved": "Règle enregistrée.", // lang: fr-ok
  "project.people.openMembers": "Ouvrir Membres", // lang: fr-ok
  "project.people.role.viewerOne": "lecteur", // lang: fr-ok
  "project.people.role.viewerMany": "lecteurs", // lang: fr-ok
  "project.people.role.contributorOne": "contributeur", // lang: fr-ok
  "project.people.role.contributorMany": "contributeurs", // lang: fr-ok
  "project.people.role.approverOne": "approbateur", // lang: fr-ok
  "project.people.role.approverMany": "approbateurs", // lang: fr-ok
  "project.people.role.project_ownerOne": "responsable de projet", // lang: fr-ok
  "project.people.role.project_ownerMany": "responsables de projet", // lang: fr-ok
  "project.people.role.org_adminOne": "administrateur de l'organisation", // lang: fr-ok
  "project.people.role.org_adminMany": "administrateurs de l'organisation", // lang: fr-ok
  "project.askNotes.refused": "refusé", // lang: fr-ok
  "project.a2a.title": "Un autre agent, via A2A", // lang: fr-ok
  "project.a2a.lead":
    "Les fichiers qu'un agent extérieur peut joindre à un message pour les compétences de ce projet.", // lang: fr-ok
  "project.a2a.positive": "Un nombre positif de Mio", // lang: fr-ok
  "project.a2a.atMost": "Au plus {limit}", // lang: fr-ok
  "project.a2a.saved": "Limite de fichier enregistrée", // lang: fr-ok
  "project.a2a.card": "Fichiers d'un message", // lang: fr-ok
  "project.a2a.label": "Plus gros fichier qu'un message peut porter (Mio)", // lang: fr-ok
  "project.a2a.hint":
    "L'ensemble des fichiers d'un message reste aussi en dessous. {default} sauf si vous le changez, {ceiling} au plus. Un fichier doit aussi être d'un type que liste le workflow.", // lang: fr-ok
  "project.a2a.save": "Enregistrer la limite de fichier", // lang: fr-ok
  "project.guardrails.loadingEditor": "Chargement de l'éditeur…", // lang: fr-ok
  "project.guardrails.budget": "budget de {amount} $ par dossier", // lang: fr-ok
  "project.guardrails.defaults": "valeurs par défaut de l'organisation", // lang: fr-ok
  "project.guardrails.title": "Garde-fous", // lang: fr-ok
  "project.guardrails.lead":
    "Les limites que l'orchestrateur applique aux agents de ce projet, et qui doit approuver ce qu'un connecteur peut faire.", // lang: fr-ok
  "project.guardrails.clamps":
    "Le plafond de l'organisation abaisse cette politique ; ce qui s'exécute est borné :", // lang: fr-ok
  "project.guardrails.policy": "Politique", // lang: fr-ok
  "project.guardrails.saved": "Politique enregistrée", // lang: fr-ok
  "project.guardrails.yamlLabel": "YAML de la politique", // lang: fr-ok
  "project.guardrails.save": "Enregistrer la politique", // lang: fr-ok
  "project.guardrails.explained":
    "Budgets, tentatives, périmètre et bac à sable : la même politique que celle appliquée par l'orchestrateur. Le serveur la valide à l'enregistrement.", // lang: fr-ok
  "project.guardrails.withoutGuards":
    "{approvals} et {risk} sont acceptés mais pas appliqués : personne n'est sollicité. Pour qu'une personne approuve ou relise, déclarez une transition humaine dans le workflow — un acteur humain — ou une action qui porte une {approval}.", // lang: fr-ok
  "project.events.created_work_item": "a démarré un nouveau dossier", // lang: fr-ok
  "project.events.started": "a démarré son workflow", // lang: fr-ok
  "project.events.signalled": "transmis à son workflow", // lang: fr-ok
  "project.events.boarded": "embarqué dans le train de livraison, retiré depuis", // lang: fr-ok
  "project.events.labels_updated": "étiquettes mises à jour", // lang: fr-ok
  "project.events.ignored_no_item_key": "ignoré : ne nomme aucun dossier", // lang: fr-ok
  "project.events.ignored_not_agent_ready": "ignoré : pas étiqueté agent-ready", // lang: fr-ok
  "project.events.already_open": "déjà ouvert : même clé", // lang: fr-ok
  "project.events.appended": "ajouté à l'élément ouvert", // lang: fr-ok
  "project.events.refused": "refusé", // lang: fr-ok
  "project.events.missed": "était prévu et n'a pas tourné", // lang: fr-ok
  "project.events.ignored":
    "ignoré : ne correspond pas au filtre du déclencheur", // lang: fr-ok
  "project.events.responsible_not_applied":
    "changement de responsable non appliqué : le dossier est tenu", // lang: fr-ok
  "project.events.reopened": "rouvert : le dossier terminé a redémarré", // lang: fr-ok
  "project.events.title": "Événements reçus", // lang: fr-ok
  "project.events.lead":
    "Les événements webhook envoyés par les outils du projet (suivi, dépôt, CI, déploiement, alertes), les appels à ses déclencheurs HTTP et les déclenchements de ses planifications, et ce que Tranibor a fait de chacun. Seul ce qui a atteint ce projet est listé ; rien de ce qu'une personne a écrit n'est conservé.", // lang: fr-ok
  "project.events.reading": "Lecture…", // lang: fr-ok
  "project.events.none":
    "Aucun événement reçu pour l'instant. Si le suivi devrait en envoyer, vérifiez son webhook dans la procédure d'installation du connecteur.", // lang: fr-ok
  "project.events.older": "Événements plus anciens", // lang: fr-ok
  "project.notifications.title": "Notifications", // lang: fr-ok
  "project.notifications.lead":
    "Quels canaux ou quelles adresses sont prévenus, et de quoi.", // lang: fr-ok
  "project.notifications.connector": "Connecteur de notification", // lang: fr-ok
  "project.notifications.noConnector":
    "Aucun connecteur de notification n'est configuré.", // lang: fr-ok
  "project.notifications.edit": "Le modifier dans Connexions", // lang: fr-ok
  "project.notifications.configure": "Le configurer dans Connexions", // lang: fr-ok
  "project.notifications.saved": "Paramètres de notification enregistrés", // lang: fr-ok
  "project.notifications.channels": "Canaux", // lang: fr-ok
  "project.notifications.slack": "Canal Slack", // lang: fr-ok
  "project.notifications.slackHint":
    "Par exemple #tranibor-dev. Nécessite un connecteur de notification connecté.", // lang: fr-ok
  "project.notifications.emails": "Adresses e-mail", // lang: fr-ok
  "project.notifications.emailsHint": "Séparées par des virgules.", // lang: fr-ok
  "project.notifications.notAddress": "Adresse invalide : {list}", // lang: fr-ok
  "project.notifications.save": "Enregistrer les paramètres de notification", // lang: fr-ok
  "project.notices.destinations": "Où l'on prévient", // lang: fr-ok
  "project.notices.noConnector": "Aucun connecteur de votre organisation ne peut porter les notifications de ce projet : un administrateur en ajoute un dans Administration, Connecteurs. Vous pouvez tout de même donner un webhook à vous.", // lang: fr-ok
  "project.notices.noDestination": "Aucune destination pour l'instant. Ajoutez-en une pour choisir où prévenir : un canal, ou une liste d'adresses.", // lang: fr-ok
  "project.notices.addDestination": "Ajouter une destination", // lang: fr-ok
  "project.notices.destinationNamed": "Destination « {name} »", // lang: fr-ok
  "project.notices.name": "Nom", // lang: fr-ok
  "project.notices.connector": "Connecteur", // lang: fr-ok
  "project.notices.choose": "Choisir un connecteur", // lang: fr-ok
  "project.notices.connectorNamed": "{label} : {name}", // lang: fr-ok
  "project.notices.connectorNotReady": "{label} : {name}, secret manquant", // lang: fr-ok
  "project.notices.withdrawn": "{name} : plus disponible", // lang: fr-ok
  "project.notices.withdrawnWhy": "Ce connecteur a été supprimé, ou n'est plus ouvert à votre projet : rien n'y est envoyé.", // lang: fr-ok
  "project.notices.noTargetNeeded": "Elle publie là où son connecteur l'indique : rien d'autre à régler.", // lang: fr-ok
  "project.notices.ownWebhook": "Un webhook de ce projet", // lang: fr-ok
  "project.notices.webhookUrl": "URL du webhook", // lang: fr-ok
  "project.notices.webhookHint": "Une adresse https qui reçoit un document JSON signé. Son hôte doit être ouvert dans la liste de sortie de l'organisation. L'URL est lisible par quiconque lit ces paramètres : n'y mettez aucun secret.", // lang: fr-ok
  "project.notices.webhookUrlMissing": "Donnez une URL https.", // lang: fr-ok
  "project.notices.key": "la clé de signature", // lang: fr-ok
  "project.notices.keyMissing": "Rien ne part vers ce webhook tant qu'il n'a pas sa clé de signature.", // lang: fr-ok
  "project.notices.keyCreate": "Créer la clé de signature", // lang: fr-ok
  "project.notices.keyReplace": "Remplacer la clé de signature", // lang: fr-ok
  "project.notices.keyReplaceWhy": "La clé actuelle cesse de signer aussitôt : mettez la nouvelle chez le destinataire.", // lang: fr-ok
  "project.notices.keyOnce": "Copiez cette clé maintenant, elle ne sera plus affichée :", // lang: fr-ok
  "project.notices.badName": "Le nom se compose de minuscules, de chiffres et de tirets.", // lang: fr-ok
  "project.notices.nameTwice": "Une autre destination porte déjà ce nom.", // lang: fr-ok
  "project.notices.chooseConnector": "Choisissez le connecteur qui la porte.", // lang: fr-ok
  "project.notices.targetMissing": "Indiquez où elle publie.", // lang: fr-ok
  "project.notices.test": "Envoyer un test", // lang: fr-ok
  "project.notices.saveFirst": "Enregistrez d'abord : le test part vers ce qui est enregistré.", // lang: fr-ok
  "project.notices.test.sent": "Envoyé : regardez la destination.", // lang: fr-ok
  "project.notices.test.failed": "Non envoyé : {reason}", // lang: fr-ok
  "project.notices.remove": "Retirer", // lang: fr-ok
  "project.notices.rules": "Règles", // lang: fr-ok
  "project.notices.rulesLead": "Toutes les règles qui correspondent s'appliquent, et une destination n'est prévenue qu'une fois. Ce qu'aucune règle ne retient apparaît plus bas, sans destination.", // lang: fr-ok
  "project.notices.noRule": "Aucune règle : ces destinations ne reçoivent rien.", // lang: fr-ok
  "project.notices.addRule": "Ajouter une règle", // lang: fr-ok
  "project.notices.removeRule": "Retirer cette règle", // lang: fr-ok
  "project.notices.ruleNumber": "Règle {n}", // lang: fr-ok
  "project.notices.when": "Quand", // lang: fr-ok
  "project.notices.tell": "Prévenir", // lang: fr-ok
  "project.notices.everyEvent": "N'importe quel événement", // lang: fr-ok
  "project.notices.noEvent": "Choisissez au moins un événement.", // lang: fr-ok
  "project.notices.noTarget": "Choisissez au moins une destination.", // lang: fr-ok
  "project.notices.severity": "Constats, à partir de cette gravité", // lang: fr-ok
  "project.notices.severity.any": "Toutes les gravités", // lang: fr-ok
  "project.notices.severity.low": "Faible", // lang: fr-ok
  "project.notices.severity.medium": "Moyenne", // lang: fr-ok
  "project.notices.severity.high": "Élevée", // lang: fr-ok
  "project.notices.severity.critical": "Critique", // lang: fr-ok
  "project.notices.event.decisionNeeded": "Une décision ou une tâche attend quelqu'un", // lang: fr-ok
  "project.notices.event.decisionReminder": "Une décision attend toujours", // lang: fr-ok
  "project.notices.event.findingRecorded": "Un agent a relevé un constat", // lang: fr-ok
  "project.notices.event.falsePositives": "Trop de constats sont jugés sans intérêt", // lang: fr-ok
  "project.notices.event.agentBudget": "Un agent approche ou atteint son budget mensuel", // lang: fr-ok
  "project.notices.event.assistantBudget": "Un assistant approche ou atteint son budget mensuel", // lang: fr-ok
  "project.notices.event.memoryReport": "Le rapport hebdomadaire sur la mémoire", // lang: fr-ok
  "project.notices.event.modelZeroSpend": "Les appels d’un modèle payant ont été comptés à coût nul", // lang: fr-ok
  "project.notices.save": "Enregistrer les destinations et les règles", // lang: fr-ok
  "project.notices.saved": "Destinations et règles enregistrées", // lang: fr-ok
  "project.notices.ownConnector": "Tant que le projet ne déclare aucune destination ci-dessus, ce connecteur porte toutes les notifications.", // lang: fr-ok
  "project.notices.history": "Dernières notifications", // lang: fr-ok
  "project.notices.reading": "les notifications", // lang: fr-ok
  "project.notices.nothingYet": "Rien n'a encore été annoncé.", // lang: fr-ok
  "project.notices.lostOnly": "Seulement celles qui n'ont prévenu personne ({n})", // lang: fr-ok
  "project.notices.col.when": "Date", // lang: fr-ok
  "project.notices.col.event": "Événement", // lang: fr-ok
  "project.notices.col.subject": "Sujet", // lang: fr-ok
  "project.notices.col.destination": "Destinataire", // lang: fr-ok
  "project.notices.col.outcome": "État", // lang: fr-ok
  "project.notices.status.queued": "En cours d'envoi", // lang: fr-ok
  "project.notices.status.sent": "Envoyée", // lang: fr-ok
  "project.notices.status.moot": "Devenue inutile", // lang: fr-ok
  "project.notices.status.undelivered": "Non remise", // lang: fr-ok
  "project.notices.status.unrouted": "Sans destination", // lang: fr-ok
  "project.notices.attempts": "Tentative {n} : {error}", // lang: fr-ok
  "project.tools.saved": "Outils enregistrés", // lang: fr-ok
  "project.tools.title": "Outils", // lang: fr-ok
  "project.tools.lead":
    "Le catalogue des outils qu'offre le déploiement, et ceux que ce projet peut utiliser.", // lang: fr-ok
  "project.tools.catalogue": "Catalogue d'outils", // lang: fr-ok
  "project.tools.none": "Aucun outil déclaré par le déploiement.", // lang: fr-ok
  "project.tools.tool": "Outil", // lang: fr-ok
  "project.tools.provider": "Fournisseur", // lang: fr-ok
  "project.tools.openTo": "Ouvert à", // lang: fr-ok
  "project.tools.perCall": "Par appel", // lang: fr-ok
  "project.tools.thisProject": "Ce projet", // lang: fr-ok
  "project.tools.remoteMcp": " · MCP distant", // lang: fr-ok
  "project.tools.platformKey": " · clé de la plateforme", // lang: fr-ok
  "project.tools.noKey": " · sans clé", // lang: fr-ok
  "project.tools.everyone": "Tout le monde", // lang: fr-ok
  "project.tools.allow": "Autoriser {name}", // lang: fr-ok
  "project.tools.everything": "Tout", // lang: fr-ok
  "project.tools.allowed": "Autorisé", // lang: fr-ok
  "project.tools.no": "Non", // lang: fr-ok
  "project.tools.openAll":
    "Ouvrir tout le catalogue à ce projet ({star}) : tout ce que le catalogue lui ouvre, maintenant et plus tard", // lang: fr-ok
  "project.tools.save": "Enregistrer les outils", // lang: fr-ok
  "project.tools.groupsReadOnly":
    "Les groupes auxquels un outil est ouvert sont en lecture seule ici : ils sont définis dans les {groups} du projet et seul un détenteur de {grant} peut les changer.", // lang: fr-ok
  "project.toolScripts.enabled": "activés", // lang: fr-ok
  "project.toolScripts.disabled": "désactivés", // lang: fr-ok
  "project.toolScripts.default": "le choix par défaut du déploiement", // lang: fr-ok
  "project.toolScripts.title": "Scripts d'outils", // lang: fr-ok
  "project.toolScripts.readPolicy": "la politique", // lang: fr-ok
  "project.toolScripts.intro":
    "Avec {offer}, un agent peut aussi appeler les outils de son exécution depuis un script qu'il écrit, via le pont d'outils de l'exécuteur, et ne lire que ce que le script affiche. Chaque appel est gouverné comme ceux du modèle : même liste d'autorisation, même plafond, mêmes approbations, même registre.", // lang: fr-ok
  "project.toolScripts.orgDisabledTitle":
    "L'organisation a désactivé les scripts d'outils", // lang: fr-ok
  "project.toolScripts.orgDisabled":
    "Aucune exécution de ce projet ne les reçoit, quoi que dise cette politique, tant qu'un administrateur de l'organisation ne les active pas.", // lang: fr-ok
  "project.toolScripts.forbiddenTitle":
    "L'organisation interdit les scripts d'outils", // lang: fr-ok
  "project.toolScripts.forbidden":
    "Aucune exécution de ce projet ne les reçoit, quoi que dise cette politique : une politique qui les offre est refusée à l'enregistrement.", // lang: fr-ok
  "project.toolScripts.scripts": "Les scripts", // lang: fr-ok
  "project.toolScripts.runsGetOff": "les exécutions reçoivent off", // lang: fr-ok
  "project.toolScripts.notSet":
    "non défini : un agent dont l'entrée du catalogue les offre par défaut les reçoit quand même", // lang: fr-ok
  "project.toolScripts.organisation": "L'organisation", // lang: fr-ok
  "project.toolScripts.operatorChoice":
    "le choix de son opérateur, que cette page ne voit pas", // lang: fr-ok
  "project.toolScripts.callsAtOnce": "Appels simultanés", // lang: fr-ok
  "project.toolScripts.theDefault": " (par défaut)", // lang: fr-ok
  "project.toolScripts.callsExplained":
    "appels d'une exécution que le pont relaie ensemble ; le suivant attend", // lang: fr-ok
  "project.toolScripts.perRole": "Par rôle", // lang: fr-ok
  "project.toolScripts.atOnce": "{count} simultanés", // lang: fr-ok
  "project.toolScripts.asProject": "comme le projet", // lang: fr-ok
  "project.toolScripts.ceilingUnread":
    "Le plafond de l'organisation n'a pas pu être lu : on ne sait pas ici s'il interdit les scripts d'outils.", // lang: fr-ok
  "project.toolScripts.liftBan":
    "Seul un administrateur de l'organisation peut lever l'interdiction, dans le plafond de politique de l'organisation.", // lang: fr-ok
  "project.toolScripts.switchOn":
    "Seul un administrateur de l'organisation peut les activer, dans Administration (Scripts d'outils).", // lang: fr-ok
  "project.toolScripts.setIn":
    "Défini dans la politique du projet, {scripts}, {concurrent} et {perRole} : {edit}.", // lang: fr-ok
  "project.toolScripts.editPolicy": "modifier la politique", // lang: fr-ok
  "project.toolScripts.operatorBrake":
    "L'opérateur du déploiement peut aussi les refuser à toutes les organisations ; cette page ne voit pas ce frein.", // lang: fr-ok
  "project.readiness.done": "fait", // lang: fr-ok
  "project.readiness.check": "à vérifier", // lang: fr-ok
  "project.readiness.todo": "à faire", // lang: fr-ok
  "project.readiness.notNeeded": "inutile", // lang: fr-ok
  "project.readiness.askOwner": "Demandez à un responsable de projet", // lang: fr-ok
  "project.readiness.askAdmin":
    "Demandez à l'administrateur de votre organisation", // lang: fr-ok
  "project.readiness.askOperator": "Demandez à l'opérateur de la plateforme", // lang: fr-ok
  "project.readiness.outside": "Se fait hors de Tranibor", // lang: fr-ok
  "project.readiness.title": "État de préparation", // lang: fr-ok
  "project.readiness.ready": "Prêt à tourner", // lang: fr-ok
  "project.readiness.todoCount": "{count} à faire", // lang: fr-ok
  "project.readiness.summary": "{done} sur {total} prêts", // lang: fr-ok
  "project.readiness.toCheck": ", {count} à vérifier", // lang: fr-ok
  "project.readiness.sectionLabel": "{section}, état de préparation", // lang: fr-ok
  "project.readiness.fix": "Corriger", // lang: fr-ok
  "project.readiness.showReady": "Afficher les points prêts ({count})", // lang: fr-ok
  "project.readiness.hideReady": "Masquer les points prêts ({count})", // lang: fr-ok
  "project.connectorForm.implementation": "Implémentation", // lang: fr-ok
  "project.connectorForm.secrets":
    "Secrets — saisis une fois, jamais réaffichés", // lang: fr-ok
  "project.connectorForm.fromProject": "Les dépôts du projet. Ils se déclarent une seule fois, dans ses paramètres généraux.", // lang: fr-ok
  "project.connectorForm.repoVisible": "visible par l'application", // lang: fr-ok
  "project.connectorForm.repoHidden": "absent des dépôts confiés à l'application", // lang: fr-ok
  "project.connectorForm.changeRepositories": "Modifier les dépôts du projet", // lang: fr-ok
  "project.connectorForm.otherRepository": "Utiliser un autre dépôt pour ce connecteur", // lang: fr-ok
  "project.connectorForm.save": "Enregistrer", // lang: fr-ok
  "project.connectorCard.via": "via l'application Tranibor sur {account}", // lang: fr-ok
  "project.connectorCard.notInstalled":
    "L'application Tranibor n'est pas installée sur {owner}.", // lang: fr-ok
  "project.connectorCard.repositories": "Dépôts couverts par ce connecteur", // lang: fr-ok
  "project.connectorCard.primary": "Principal", // lang: fr-ok
  "project.connectorCard.andMore": "et {count} de plus", // lang: fr-ok
  "project.connectorCard.showFewer": "Afficher moins", // lang: fr-ok
  "project.connectorCard.needAttention": "{count} à vérifier", // lang: fr-ok
  "project.connectorCard.standIn": "Substitut de démonstration", // lang: fr-ok
  "project.connectorCard.neededBy": "Requis par : {workflows}", // lang: fr-ok
  "project.connectorCard.why": "Pourquoi il est requis", // lang: fr-ok
  "project.connectorCard.test": "Tester", // lang: fr-ok
  "project.connectorCard.edit": "Modifier", // lang: fr-ok
  "project.connectorCard.configure": "Configurer", // lang: fr-ok
  "project.machine.title": "Les applications", // lang: fr-ok
  "project.machine.intro":
    "Une application démarre les workflows de ce projet par la porte A2A sous son propre nom, pas celui d'une personne. Elle ne prend jamais de décision, et elle continue de fonctionner quand la personne qui l'a créée s'en va.", // lang: fr-ok
  "project.machine.steps": "En connecter une, pas à pas", // lang: fr-ok
  "project.machine.none": "Aucune application pour l'instant.", // lang: fr-ok
  "project.machine.reading": "Lecture…", // lang: fr-ok
  "project.machine.more": "Plus", // lang: fr-ok
  "project.machine.new": "Nouvelle application", // lang: fr-ok
  "project.machine.newHint": "Lettres minuscules, chiffres et tirets.", // lang: fr-ok
  "project.machine.create": "Créer", // lang: fr-ok
  "project.machine.writesPerDay": "{count} écritures par jour", // lang: fr-ok
  "project.machine.issue": "Émettre un jeton", // lang: fr-ok
  "project.machine.removeConfirm": "Supprimer l'application", // lang: fr-ok
  "project.machine.removeQuestion":
    "Supprimer {name} ? Ses jetons cessent aussitôt de fonctionner, et son nom ne pourra plus être réutilisé.", // lang: fr-ok
  "project.machine.remove": "Supprimer", // lang: fr-ok
  "project.machine.shownOnce": "Jeton, affiché une seule fois :", // lang: fr-ok
  "project.machine.tokenLine":
    "{name} · expire le {expires} · dernier usage {used}", // lang: fr-ok
  "project.machine.never": "jamais", // lang: fr-ok
  "project.machine.revokeConfirm": "Révoquer le jeton", // lang: fr-ok
  "project.machine.revokeQuestion":
    "Révoquer {name} ? Une application qui l'utilise encore est aussitôt refusée.", // lang: fr-ok
  "project.machine.revoke": "Révoquer", // lang: fr-ok
  "project.agentsModels.title": "Agents et modèles", // lang: fr-ok
  "project.agentsModels.lead":
    "Le modèle qu'appelle chaque profil. L'environnement d'exécution des agents est lui-même un connecteur, dans Connexions.", // lang: fr-ok
  "project.agentsModels.profilesCard": "Profils de modèles", // lang: fr-ok
  "project.agentsModels.profilesSaved": "Profils enregistrés", // lang: fr-ok
  "project.agentsModels.evaluated": "Combinaisons évaluées", // lang: fr-ok
  "project.agentsModels.publishedCount":
    "{count} publiées par les évaluations nocturnes", // lang: fr-ok
  "project.agentsModels.published":
    "Publiées par les évaluations nocturnes : une combinaison non validée est refusée à l'enregistrement.", // lang: fr-ok
  "project.agentsModels.readMatrix": "la matrice d'évaluation", // lang: fr-ok
  "project.agentsModels.noEval": "Aucune évaluation publiée pour l'instant", // lang: fr-ok
  "project.agentsModels.inherited": "Hérité : {model}", // lang: fr-ok
  "project.agentsModels.allowUnvalidated":
    "Accepter une combinaison moteur × modèle non validée par les évaluations", // lang: fr-ok
  "project.agentsModels.saveProfiles": "Enregistrer les profils", // lang: fr-ok
  "project.agentsModels.backendProblem":
    "Le moteur par défaut doit faire partie des moteurs autorisés.", // lang: fr-ok
  "project.agentsModels.backendSaved": "Moteur enregistré", // lang: fr-ok
  "project.agentsModels.backendCard": "Moteur des agents", // lang: fr-ok
  "project.agentsModels.defaultBackend": "Moteur par défaut", // lang: fr-ok
  "project.agentsModels.defaultBackendHint":
    "Celui d'une étape quand ni elle ni son agent n'en nomment un. Si le responsable du dossier a prêté son compte Claude, ces étapes passent sur claude-code, s'il est autorisé.", // lang: fr-ok
  "project.agentsModels.notRun": " (non exécuté par ce déploiement)", // lang: fr-ok
  "project.agentsModels.allowed":
    "Moteurs autorisés (aucun coché : la liste du déploiement)", // lang: fr-ok
  "project.agentsModels.saveBackend": "Enregistrer le moteur", // lang: fr-ok
  "project.triggers.created_work_item": "a démarré un nouveau dossier", // lang: fr-ok
  "project.triggers.already_open": "déjà ouvert : même clé", // lang: fr-ok
  "project.triggers.appended": "ajouté à l'élément ouvert", // lang: fr-ok
  "project.triggers.reopened": "rouvert : le dossier terminé a redémarré", // lang: fr-ok
  "project.triggers.title": "Déclencheurs", // lang: fr-ok
  "project.triggers.reading": "Lecture…", // lang: fr-ok
  "project.triggers.more": "Plus", // lang: fr-ok
  "project.triggers.workflow": "le workflow {name}", // lang: fr-ok
  "project.triggers.routing": "le routage du projet", // lang: fr-ok
  "project.triggers.signed": "signé", // lang: fr-ok
  "project.triggers.tokenSet": "jeton défini", // lang: fr-ok
  "project.triggers.chatDoor": "Alimenté par le connecteur de chat {connector} : ni URL, ni jeton, rien à déclencher à la main.", // lang: fr-ok
  "project.triggers.shownOnce":
    "Affiché une seule fois : copiez-le maintenant. L'ancien jeton ne fonctionne plus.", // lang: fr-ok
  "project.triggers.token": "Jeton : {token}", // lang: fr-ok
  "project.triggers.signingSecret":
    "Secret de signature (HMAC-SHA256 du corps, dans {header}) : {secret}", // lang: fr-ok
  "project.triggers.fire": "Déclencher", // lang: fr-ok
  "project.triggers.alreadyReceived": "déjà reçu", // lang: fr-ok
  "project.triggers.in": " dans {workflow}", // lang: fr-ok
  "project.triggers.ignored": "ignoré : l'appel ne remplit pas les conditions du déclencheur", // lang: fr-ok
  "project.triggers.lead": "Un déclencheur donne à un autre outil (un formulaire, une supervision, ServiceNow…) une URL à appeler. Chaque appel ouvre un dossier et démarre son workflow. Le projet doit tenir ses dossiers dans Tranibor.", // lang: fr-ok
  "project.triggers.none": "Aucun autre outil n'ouvre de dossier ici pour l'instant. Ajoutez un déclencheur pour obtenir son URL et son jeton.", // lang: fr-ok
  "project.triggers.noneTitle": "Aucun déclencheur", // lang: fr-ok
  "project.triggers.add": "Ajouter un déclencheur", // lang: fr-ok
  "project.triggers.edit": "Modifier", // lang: fr-ok
  "project.triggers.editNamed": "Modifier {name}", // lang: fr-ok
  "project.triggers.remove": "Supprimer", // lang: fr-ok
  "project.triggers.removeNamed": "Supprimer {name}", // lang: fr-ok
  "project.triggers.removeQuestion": "Supprimer le déclencheur {name} ?", // lang: fr-ok
  "project.triggers.removeExplained": "Son URL cesse de répondre tout de suite : l'outil qui l'appelle sera refusé. Les dossiers déjà ouverts restent.", // lang: fr-ok
  "project.triggers.gone": "Il n'est plus dans la configuration du projet : quelqu'un d'autre l'a modifiée. Fermez, puis relisez la liste.", // lang: fr-ok
  "project.triggers.saved": "Déclencheur enregistré", // lang: fr-ok
  "project.triggers.removed": "Déclencheur supprimé", // lang: fr-ok
  "project.triggers.opens": "Ouvre « {title} »", // lang: fr-ok
  "project.triggers.onePer": "Un seul dossier par {key}", // lang: fr-ok
  "project.triggers.onlyIf": "Seulement si {conditions}", // lang: fr-ok
  "project.triggers.condition": "{pointer} vaut {values}", // lang: fr-ok
  "project.triggers.copyUrl": "Copier l'URL de {name}", // lang: fr-ok
  "project.triggers.copyToken": "Copier le jeton", // lang: fr-ok
  "project.triggers.copySecret": "Copier le secret de signature", // lang: fr-ok
  "project.triggers.mint": "Créer le jeton", // lang: fr-ok
  "project.triggers.mintNew": "Remplacer le jeton", // lang: fr-ok
  "project.triggers.noToken": "jeton à créer", // lang: fr-ok
  "project.triggers.fireLabel": "Message d'exemple", // lang: fr-ok
  "project.triggers.fireTitle": "Essayer", // lang: fr-ok
  "project.triggers.firePaste": "Coller plutôt un message entier", // lang: fr-ok
  "project.triggers.fireFields": "Revenir aux champs", // lang: fr-ok
  "project.triggers.fireSummary": "ouvre un vrai dossier avec les valeurs que vous saisissez", // lang: fr-ok
  "project.triggers.fireHint": "Ce que l'autre outil enverrait : un objet JSON.", // lang: fr-ok
  "project.triggers.payloadMust": "Ce n'est pas un objet JSON : { … }", // lang: fr-ok
  "project.triggers.form.new": "Nouveau déclencheur", // lang: fr-ok
  "project.triggers.form.editing": "Déclencheur {name}", // lang: fr-ok
  "project.triggers.form.name": "Nom", // lang: fr-ok
  "project.triggers.form.nameHint": "Fait partie de son URL : lettres minuscules, chiffres et tirets.", // lang: fr-ok
  "project.triggers.form.nameFixed": "Fait partie de son URL : pour le changer, supprimez le déclencheur et créez-en un autre.", // lang: fr-ok
  "project.triggers.form.source": "Appelé par", // lang: fr-ok
  "project.triggers.form.sourceHttp": "Un autre outil, par une URL", // lang: fr-ok
  "project.triggers.form.sourceChat": "Les messages reçus par {connector}", // lang: fr-ok
  "project.triggers.form.workflow": "Workflow à démarrer", // lang: fr-ok
  "project.triggers.form.workflowRouted": "Choisi par le routage du projet", // lang: fr-ok
  "project.triggers.form.example": "Partir d'un exemple (facultatif)", // lang: fr-ok
  "project.triggers.form.exampleSummary": "les champs ci-dessous proposent alors ses valeurs", // lang: fr-ok
  "project.triggers.form.exampleLabel": "Un message de l'autre outil", // lang: fr-ok
  "project.triggers.form.exampleHint": "Collez ce qu'il envoie (JSON). Il n'est pas enregistré.", // lang: fr-ok
  "project.triggers.form.exampleFound": "{n} valeur(s) trouvée(s) : choisissez-les dans les champs ci-dessous.", // lang: fr-ok
  "project.triggers.form.title": "Titre du dossier", // lang: fr-ok
  "project.triggers.form.titleHint": "{/emplacement} est remplacé par la valeur trouvée à cet endroit du message.", // lang: fr-ok
  "project.triggers.form.body": "Description", // lang: fr-ok
  "project.triggers.form.insert": "Insérer une valeur…", // lang: fr-ok
  "project.triggers.form.insertIn": "Insérer une valeur dans : {field}", // lang: fr-ok
  "project.triggers.form.preview": "Avec l'exemple : {text}", // lang: fr-ok
  "project.triggers.form.key": "Un seul dossier par…", // lang: fr-ok
  "project.triggers.form.keyHint": "L'endroit du message où se trouve son numéro. Un autre appel avec le même numéro n'ouvre rien tant que le dossier est ouvert. Vide : chaque appel en ouvre un.", // lang: fr-ok
  "project.triggers.form.labels": "Étiquettes", // lang: fr-ok
  "project.triggers.form.labelsHint": "Entrée en ajoute une. « trigger:{name} » est toujours ajoutée.", // lang: fr-ok
  "project.triggers.form.fields": "Champs du dossier", // lang: fr-ok
  "project.triggers.form.fieldsSummary": "{n} rempli(s) depuis le message", // lang: fr-ok
  "project.triggers.form.fieldsLead": "Ce que le workflow demande, et où le trouver dans le message.", // lang: fr-ok
  "project.triggers.form.missing": "Le workflow exige {fields} : sans cela, chaque appel est refusé.", // lang: fr-ok
  "project.triggers.form.fieldName": "Champ", // lang: fr-ok
  "project.triggers.form.fieldFrom": "Trouvé à", // lang: fr-ok
  "project.triggers.form.addField": "Ajouter un champ", // lang: fr-ok
  "project.triggers.form.removeRow": "Retirer la ligne {n}", // lang: fr-ok
  "project.triggers.form.when": "Conditions", // lang: fr-ok
  "project.triggers.form.whenAll": "chaque appel ouvre un dossier", // lang: fr-ok
  "project.triggers.form.whenSummary": "{n} à remplir", // lang: fr-ok
  "project.triggers.form.whenLead": "Toutes les conditions doivent être remplies ; sinon l'appel est accepté mais n'ouvre rien.", // lang: fr-ok
  "project.triggers.form.whenAt": "La valeur à", // lang: fr-ok
  "project.triggers.form.whenIs": "est l'une de", // lang: fr-ok
  "project.triggers.form.addWhen": "Ajouter une condition", // lang: fr-ok
  "project.triggers.form.more": "Sécurité et responsable", // lang: fr-ok
  "project.triggers.form.auth": "Comment l'appelant s'identifie", // lang: fr-ok
  "project.triggers.form.authToken": "Un jeton envoyé avec l'appel", // lang: fr-ok
  "project.triggers.form.authSignature": "Une signature du message (HMAC)", // lang: fr-ok
  "project.triggers.form.authHint": "Ne choisissez la signature que si l'autre outil signe ses webhooks.", // lang: fr-ok
  "project.triggers.form.responsible": "Proposer chaque dossier à", // lang: fr-ok
  "project.triggers.form.responsibleHint": "La personne l'accepte ou non. Vide : la règle du projet désigne quelqu'un.", // lang: fr-ok
  "project.triggers.form.nobody": "Personne", // lang: fr-ok
  "project.triggers.form.save": "Enregistrer le déclencheur", // lang: fr-ok
  "project.triggers.form.cancel": "Annuler", // lang: fr-ok
  "project.triggers.form.review": "Certains champs sont à corriger.", // lang: fr-ok
  "project.triggers.form.badName": "Lettres minuscules, chiffres et tirets, 63 au plus.", // lang: fr-ok
  "project.triggers.form.nameTaken": "Un autre déclencheur porte ce nom.", // lang: fr-ok
  "project.triggers.form.needTitle": "Un dossier a besoin d'un titre.", // lang: fr-ok
  "project.triggers.form.tooLong": "Trop long.", // lang: fr-ok
  "project.triggers.form.badPlaceholder": "Un {/emplacement} est mal écrit.", // lang: fr-ok
  "project.triggers.form.badPointer": "Écrivez-le sous la forme /issue/id.", // lang: fr-ok
  "project.triggers.form.tooManyLabels": "20 étiquettes au plus.", // lang: fr-ok
  "project.triggers.form.fieldIncomplete": "Chaque ligne a besoin d'un champ et de l'endroit où le trouver.", // lang: fr-ok
  "project.triggers.form.fieldTwice": "Un champ est rempli deux fois.", // lang: fr-ok
  "project.triggers.form.whenIncomplete": "Chaque condition a besoin d'un emplacement et d'au moins une valeur.", // lang: fr-ok
  "project.triggers.form.whenTwice": "Deux conditions lisent le même emplacement : regroupez leurs valeurs.", // lang: fr-ok
  "project.triggers.form.badEmail": "Ce n'est pas une adresse e-mail.", // lang: fr-ok
  "project.triggers.rules.title": "Démarrage automatique depuis l'outil de suivi", // lang: fr-ok
  "project.triggers.rules.lead": "Avec un outil de suivi externe (Jira, GitHub, ServiceNow…), un ticket démarre tout seul quand il remplit toutes les conditions d'une de ces règles.", // lang: fr-ok
  "project.triggers.rules.noneTitle": "Aucune règle", // lang: fr-ok
  "project.triggers.rules.none": "Seuls les tickets étiquetés agent-ready démarrent.", // lang: fr-ok
  "project.triggers.rules.add": "Ajouter une règle", // lang: fr-ok
  "project.triggers.rules.new": "Nouvelle règle de démarrage", // lang: fr-ok
  "project.triggers.rules.editing": "Règle de démarrage", // lang: fr-ok
  "project.triggers.rules.named": "la règle {n}", // lang: fr-ok
  "project.triggers.rules.type": "type {type}", // lang: fr-ok
  "project.triggers.rules.state": "état {states}", // lang: fr-ok
  "project.triggers.rules.all": "étiqueté {labels}", // lang: fr-ok
  "project.triggers.rules.any": "au moins une étiquette parmi {labels}", // lang: fr-ok
  "project.triggers.rules.starts": "Démarre un ticket : {conditions}", // lang: fr-ok
  "project.triggers.rules.itemType": "Type de ticket", // lang: fr-ok
  "project.triggers.rules.itemTypeHint": "Comme l'outil de suivi le nomme : Incident, Bug…", // lang: fr-ok
  "project.triggers.rules.states": "Dans l'un de ces états", // lang: fr-ok
  "project.triggers.rules.statesHint": "Entrée en ajoute un. Comme l'outil de suivi les nomme : New, To Do…", // lang: fr-ok
  "project.triggers.rules.labelsAll": "Porte toutes ces étiquettes", // lang: fr-ok
  "project.triggers.rules.labelsAny": "Porte au moins une de ces étiquettes", // lang: fr-ok
  "project.triggers.rules.labelsHint": "Entrée en ajoute une.", // lang: fr-ok
  "project.triggers.rules.needOne": "Renseignez au moins une condition : sans aucune, tous les tickets démarreraient.", // lang: fr-ok
  "project.triggers.rules.save": "Enregistrer la règle", // lang: fr-ok
  "project.triggers.rules.saved": "Règle de démarrage enregistrée", // lang: fr-ok
  "project.triggers.rules.removed": "Règle de démarrage supprimée", // lang: fr-ok
  "project.triggers.rules.removeQuestion": "Supprimer cette règle de démarrage ?", // lang: fr-ok
  "project.triggers.rules.removeExplained": "Les tickets qu'elle aurait démarrés attendront une autre règle ou l'étiquette agent-ready.", // lang: fr-ok
  "project.general.needPrimary":
    "Renseignez l'URL du dépôt principal : les autres dépôts ont besoin d'un principal.", // lang: fr-ok
  "project.general.needUrl": "Chaque dépôt a besoin de son URL.", // lang: fr-ok
  "project.general.needName":
    "Chaque dépôt a besoin d'un nom : lettres minuscules, chiffres et tirets.", // lang: fr-ok
  "project.general.twice":
    "Deux dépôts s'appellent {name} : un dossier en nomme un seul.", // lang: fr-ok
  "project.general.title": "Général", // lang: fr-ok
  "project.general.lead":
    "L'identité du projet, le dépôt dans lequel travaillent les exécutions, et les contrôles que l'exécuteur mesure lui-même plutôt que de croire l'agent.", // lang: fr-ok
  "project.general.gestureProvisioning": "Provisionnement…", // lang: fr-ok
  "project.general.gestureResume": "Reprendre", // lang: fr-ok
  "project.general.gestureProvision": "Provisionner", // lang: fr-ok
  "project.general.gestureActivate": "Activer", // lang: fr-ok
  "project.general.refused": "refusé", // lang: fr-ok
  "project.general.status": "Statut", // lang: fr-ok
  "project.general.statusLine":
    "Le projet est {status} : rien ne tourne tant qu'il n'est pas actif.", // lang: fr-ok
  "project.general.provisionExplained":
    " Le provisionnement exécute les étapes de son modèle ; la vue d'ensemble les suit.", // lang: fr-ok
  "project.general.saved": "Paramètres généraux enregistrés", // lang: fr-ok
  "project.general.identity": "Identité", // lang: fr-ok
  "project.general.name": "Nom", // lang: fr-ok
  "project.general.template": "Modèle", // lang: fr-ok
  "project.general.none": "aucun", // lang: fr-ok
  "project.general.newer": "Une version plus récente existe : {version}.", // lang: fr-ok
  "project.general.environments": "Environnements", // lang: fr-ok
  "project.general.removeEnv": "Retirer l'environnement {env}", // lang: fr-ok
  "project.general.newEnv": "Nouvel environnement", // lang: fr-ok
  "project.general.addEnv": "Ajouter l'environnement", // lang: fr-ok
  "project.general.labels": "Étiquettes", // lang: fr-ok
  "project.general.label": "Étiquette", // lang: fr-ok
  "project.general.value": "Valeur", // lang: fr-ok
  "project.general.repository": "Dépôt", // lang: fr-ok
  "project.general.repoUrl": "URL du dépôt", // lang: fr-ok
  "project.general.repoUrlHint": "Laissez vide pour un projet sans dépôt.", // lang: fr-ok
  "project.general.defaultBranch": "Branche par défaut", // lang: fr-ok
  "project.general.language": "Langage", // lang: fr-ok
  "project.general.branchPrefix": "Préfixe de branche", // lang: fr-ok
  "project.general.branchPrefixHint": "Par défaut tranibor/", // lang: fr-ok
  "project.general.cloneDepth": "Profondeur de clonage", // lang: fr-ok
  "project.general.cloneDepthHint": "Par défaut 50", // lang: fr-ok
  "project.general.lfsFetch": "Fichiers Git LFS à récupérer", // lang: fr-ok
  "project.general.lfsFetchHint":
    "Motifs de chemins, séparés par des virgules ; * pour tous. Aucun : l'agent voit les pointeurs, et sait que leur contenu n'est pas là. Exige git-lfs dans l'image du runner", // lang: fr-ok
  "project.general.nameInProject": "Nom dans le projet", // lang: fr-ok
  "project.general.nameInProjectHint":
    "Ce que nomme le champ dépôt d'un dossier ; par défaut {name}", // lang: fr-ok
  "project.general.lastSegment": "le dernier segment de son URL", // lang: fr-ok
  "project.general.others": "Autres dépôts", // lang: fr-ok
  "project.general.othersLead":
    "Un dossier travaille sur un seul dépôt : celui que nomme son champ {field}, sinon le principal ci-dessus. Sa branche, sa demande de fusion, ses contrôles et ses commandes mesurées sont ceux de ce dépôt. Un changement sur plusieurs dépôts, c'est un dossier enfant par dépôt.", // lang: fr-ok
  "project.general.repoName": "Nom du dépôt {n}", // lang: fr-ok
  "project.general.repoUrlN": "URL du dépôt {n}", // lang: fr-ok
  "project.general.defaultBranchN": "Branche par défaut {n}", // lang: fr-ok
  "project.general.testCommandN": "Commande de test {n}", // lang: fr-ok
  "project.general.lintCommandN": "Commande de lint {n}", // lang: fr-ok
  "project.general.testPlaceholder": "commande de test", // lang: fr-ok
  "project.general.lintPlaceholder": "commande de lint", // lang: fr-ok
  "project.general.repositoryN": "dépôt {n}", // lang: fr-ok
  "project.general.makePrimaryLabel": "Faire de {name} le principal", // lang: fr-ok
  "project.general.makePrimary": "Rendre principal", // lang: fr-ok
  "project.general.makePrimaryReadOnly":
    "Un dépôt en lecture seule ne peut pas être le principal : le principal est toujours modifié.", // lang: fr-ok
  "project.general.removeLabel": "Retirer {name}", // lang: fr-ok
  "project.general.remove": "Retirer", // lang: fr-ok
  "project.general.addRepository": "Ajouter un dépôt", // lang: fr-ok
  "project.general.checks": "Contrôles mesurés", // lang: fr-ok
  "project.general.checksLead":
    "L'exécuteur les lance après une étape et écrit lui-même le résultat : le code de sortie 0 vaut vrai. Ils vivent sous le dépôt.", // lang: fr-ok
  "project.general.testCommand": "Commande de test", // lang: fr-ok
  "project.general.lintCommand": "Commande de lint", // lang: fr-ok
  "project.general.typecheckCommand": "Commande de vérification de types", // lang: fr-ok
  "project.general.checksWithoutRepo":
    "Renseignez une URL de dépôt : sans elle, un contrôle n'a rien dans quoi tourner.", // lang: fr-ok
  "project.general.facts": "Faits de la définition de terminé", // lang: fr-ok
  "project.general.factsHint":
    "Un nom de fait et la commande qui le prouve (code de sortie 0 = vrai). Fonctionne sans dépôt.", // lang: fr-ok
  "project.general.fact": "Fait", // lang: fr-ok
  "project.general.command": "Commande", // lang: fr-ok
  "project.general.save": "Enregistrer les paramètres généraux", // lang: fr-ok
  "project.general.rowLabel": "{label} n° {n}", // lang: fr-ok
  "project.general.add": "Ajouter : {what}", // lang: fr-ok
  "project.run.loading": "Chargement…", // lang: fr-ok
  "project.run.board": "Tableau", // lang: fr-ok
  "project.run.ticket": "dossier", // lang: fr-ok
  "project.run.title": "Exécution {stage} · tentative {attempt}", // lang: fr-ok
  "project.run.executor": "{backend} · {model} · exécuteur {executor}", // lang: fr-ok
  "project.run.declaredEnd":
    "L'agent dit avoir terminé ; la plateforme ne l'a pas constaté", // lang: fr-ok
  "project.run.transcript": "Transcription complète", // lang: fr-ok
  "project.run.replayQuestion":
    "Rejouer cette étape ? Un agent la reprend depuis le début — une nouvelle exécution, facturée comme celle-ci ({cost}).", // lang: fr-ok
  "project.run.replayAsked":
    "Relance demandée — la nouvelle exécution apparaît sur le dossier", // lang: fr-ok
  "project.run.cost": "Coût", // lang: fr-ok
  "project.run.tokens":
    "{in} en entrée · {out} en sortie · {cached} en cache · {written} écrits en cache", // lang: fr-ok
  "project.run.duration": "Durée", // lang: fr-ok
  "project.run.turns": "{count} tours d'agent", // lang: fr-ok
  "project.run.phases.title":
    "Où est passé le temps de l'exécution : son attente d'une place de runner, le démarrage de son bac à sable, son propre travail, et son issue appliquée au dossier", // lang: fr-ok
  "project.run.phases.waited": "a attendu {time} une place de runner", // lang: fr-ok
  "project.run.phases.noWait": "sans attente d'une place de runner", // lang: fr-ok
  "project.run.phases.start": "démarrée en {time}", // lang: fr-ok
  "project.run.phases.work": "a travaillé {time}", // lang: fr-ok
  "project.run.phases.settle": "issue appliquée en {time}", // lang: fr-ok
  "project.run.phases.underASecond": "moins d'une seconde", // lang: fr-ok
  "project.run.scope": "Périmètre", // lang: fr-ok
  "project.run.denials": "{count} permission(s) refusée(s)", // lang: fr-ok
  "project.run.plan": "Plan de l'agent", // lang: fr-ok
  "project.run.activity": "Activité", // lang: fr-ok
  "project.run.outputLabel": "sortie de l'exécution", // lang: fr-ok
  "project.run.journal": "Journal ACP", // lang: fr-ok
  "project.run.podLogs": "Journaux du pod", // lang: fr-ok
  "project.run.live": "● En direct", // lang: fr-ok
  "project.run.closed": "Flux fermé", // lang: fr-ok
  "project.run.diff": "Différences", // lang: fr-ok
  "project.run.noFile": "Aucun fichier modifié", // lang: fr-ok
  "project.run.file": "Fichier", // lang: fr-ok
  "project.run.outOfScope": "Hors périmètre", // lang: fr-ok
  "project.section.refused": "refusé", // lang: fr-ok
  "project.knowledge.back": "Connaissances", // lang: fr-ok
  "project.flow.noWorkflow": "Ce projet n'a pas encore de workflow.", // lang: fr-ok
  "project.flow.reading": "Lecture des workflows.", // lang: fr-ok
  "project.flow.switcherLabel": "Workflow du flux", // lang: fr-ok
  "project.settings.readiness": "État de préparation", // lang: fr-ok
  "project.settings.groupsOverview": "Vue d'ensemble des groupes de paramètres", // lang: fr-ok
  "project.settings.groupsNav": "Groupes de paramètres", // lang: fr-ok
  "project.settings.overview": "Vue d'ensemble", // lang: fr-ok
  "project.groups.general": "Général", // lang: fr-ok
  "project.groups.generalLead":
    "Le nom du projet, son statut, son dépôt et les contrôles qu'il exécute.", // lang: fr-ok
  "project.groups.connections": "Connexions", // lang: fr-ok
  "project.groups.connectionsLead":
    "Le suivi, le dépôt, le déploiement continu et l'environnement d'exécution du projet, et où il notifie.", // lang: fr-ok
  "project.groups.notifications": "Notifications", // lang: fr-ok
  "project.groups.agents": "Agents", // lang: fr-ok
  "project.groups.agentsLead":
    "Le moteur et les modèles des agents, les outils qu'ils peuvent appeler, ce qu'ils savent.", // lang: fr-ok
  "project.groups.agentsModels": "Agents et modèles", // lang: fr-ok
  "project.groups.tools": "Outils", // lang: fr-ok
  "project.groups.a2a": "A2A", // lang: fr-ok
  "project.groups.knowledgeMemory": "Connaissances et mémoire", // lang: fr-ok
  "project.groups.askNotes": "Notes pour Ask", // lang: fr-ok
  "project.groups.guardrails": "Garde-fous", // lang: fr-ok
  "project.groups.guardrailsLead":
    "Les limites qu'une exécution ne peut pas franchir et les hôtes qu'elle peut joindre.", // lang: fr-ok
  "project.groups.network": "Réseau", // lang: fr-ok
  "project.groups.people": "Personnes", // lang: fr-ok
  "project.groups.peopleLead":
    "Qui travaille sur le projet, et avec quel rôle.", // lang: fr-ok
  "project.groups.danger": "Zone de danger", // lang: fr-ok
  "project.groups.dangerLead": "Suspendre ou archiver le projet.", // lang: fr-ok
  "project.sections.networkLead":
    "Les hôtes que les exécutions de ce projet peuvent joindre, dans les limites fixées par l'organisation.", // lang: fr-ok
  "project.workflow.graph": "Graphe", // lang: fr-ok
  "project.workflow.flow": "Flux", // lang: fr-ok
  "project.workflow.steps": "Étapes", // lang: fr-ok
  "project.workflow.yaml": "YAML", // lang: fr-ok
  "project.workflow.history": "Historique", // lang: fr-ok
  "project.workflow.spend": "Jetons et coût", // lang: fr-ok
  "project.workflow.default": "Par défaut", // lang: fr-ok
  "project.workflow.viewsOf": "Vues de {name}", // lang: fr-ok
  "project.yaml.loadingEditor": "Chargement de l'éditeur…", // lang: fr-ok
  "project.yaml.reading": "Lecture du workflow…", // lang: fr-ok
  "project.yaml.title": "{name} — fichier YAML", // lang: fr-ok
  "project.yaml.label": "YAML de {name}", // lang: fr-ok
  "project.yaml.oneDraft":
    "Les modifications saisies ici, sur la carte ou dans la vue du processus forment un seul brouillon : la barre ci-dessus le publie.", // lang: fr-ok
  "project.yaml.validation": "Validation", // lang: fr-ok
  "project.yaml.validating": "Validation…", // lang: fr-ok
  "project.yaml.couldNotValidate": "Impossible de valider : {message}.", // lang: fr-ok
  "project.yaml.retry": "Réessayer", // lang: fr-ok
  "project.yaml.valid": "✓ workflow valide", // lang: fr-ok
  "project.yaml.line": "Ligne {line}", // lang: fr-ok
  "project.steps.reading": "Lecture du workflow…", // lang: fr-ok
  "project.steps.add": "Ajouter une étape", // lang: fr-ok
  "project.steps.noTransition": "Aucune transition", // lang: fr-ok
  "project.steps.noStep": "Ce workflow n'a pas encore d'étape.", // lang: fr-ok
  "project.steps.label": "Étapes du processus", // lang: fr-ok
  "project.steps.close": "Fermer", // lang: fr-ok
  "project.steps.edit": "Modifier {id}", // lang: fr-ok
  "project.steps.fromTo": "De → à", // lang: fr-ok
  "project.steps.onlyIf": "Seulement si", // lang: fr-ok
  "project.steps.onFailure": "En cas d'échec", // lang: fr-ok
  "project.steps.onRejection": "En cas de refus", // lang: fr-ok
  "project.steps.atMost": "Au plus", // lang: fr-ok
  "project.knowledgePage.refused": "Création refusée", // lang: fr-ok
  "project.knowledgePage.intro":
    "Les documents que lisent les exécutions de {name}, sans jamais les écrire. Les bases destinées à des groupes de personnes ne sont pas listées ici : une exécution n'en reçoit jamais.", // lang: fr-ok
  "project.knowledgePage.new": "Nouvelle base de connaissances", // lang: fr-ok
  "project.knowledgePage.reading": "Lecture des bases de connaissances…", // lang: fr-ok
  "project.knowledgePage.noOwnTitle":
    "Pas encore de base de connaissances propre", // lang: fr-ok
  "project.knowledgePage.createOne":
    "Créez-en une : elle est servie aux seules exécutions de ce projet, et ses responsables l'entretiennent.", // lang: fr-ok
  "project.knowledgePage.askOwner":
    "Demandez à un responsable de ce projet, ou à un administrateur de l'organisation, d'en créer une.", // lang: fr-ok
  "project.knowledgePage.registry": "registre de l'organisation", // lang: fr-ok
  "project.knowledgePage.servedOnly": "Servie aux seules exécutions de {name}.", // lang: fr-ok
  "project.knowledgePage.slug": "Identifiant", // lang: fr-ok
  "project.knowledgePage.name": "Nom", // lang: fr-ok
  "project.knowledgePage.description": "Descriptif", // lang: fr-ok
  "project.knowledgePage.servedAs": "Servie comme", // lang: fr-ok
  "project.knowledgePage.files": "Fichiers — montés dans l'espace de travail", // lang: fr-ok
  "project.knowledgePage.index": "Index — interrogé, avec citations", // lang: fr-ok
  "project.knowledgePage.create": "Créer", // lang: fr-ok
  "project.knowledgePage.base": "La base", // lang: fr-ok
  "project.knowledgePage.documents": "Les documents", // lang: fr-ok
  "project.knowledgePage.served": "Servies aux exécutions de ce projet", // lang: fr-ok
  "project.knowledgePage.source": "Provenance", // lang: fr-ok
  "project.knowledgePage.sourceOwn": "Ce projet", // lang: fr-ok
  "project.knowledgePage.sourceAlso": "Partagée avec quelques projets", // lang: fr-ok
  "project.knowledgePage.sourceOrg": "Tous les projets", // lang: fr-ok
  "project.knowledgePage.filterAll": "Toutes", // lang: fr-ok
  "project.knowledgePage.filterLabel": "Montrer les bases par provenance", // lang: fr-ok
  "project.knowledgePage.curated":
    "Les bases de l'organisation se gèrent dans le {registry} ; celles de ce projet se gèrent ici.", // lang: fr-ok
  "project.knowledgePage.slugReserved": "{slug} est l'adresse de cette page : choisissez un autre identifiant.", // lang: fr-ok
  "project.knowledgePage.back": "Retour aux connaissances", // lang: fr-ok
  "project.workflows.strategyLabels": "Étiquettes et types", // lang: fr-ok
  "project.workflows.strategyLabelsSays":
    "Les règles seules ; une demande qui n'en satisfait aucune va au workflow par défaut.", // lang: fr-ok
  "project.workflows.strategyRulesLlm": "Les règles, puis un petit modèle", // lang: fr-ok
  "project.workflows.strategyRulesLlmSays":
    "Les règles d'abord ; quand aucune ne correspond, un petit modèle lit la demande et choisit un workflow, sinon le workflow par défaut.", // lang: fr-ok
  "project.workflows.strategyLlm": "Un petit modèle", // lang: fr-ok
  "project.workflows.strategyLlmSays":
    "Un petit modèle lit chaque demande et choisit un workflow, sinon le workflow par défaut ; les règles sont conservées mais pas lues.", // lang: fr-ok
  "project.workflows.labelledAny": "étiqueté {labels}", // lang: fr-ok
  "project.workflows.or": " ou ", // lang: fr-ok
  "project.workflows.and": " et ", // lang: fr-ok
  "project.workflows.ofType": "de type {type}", // lang: fr-ok
  "project.workflows.always": "toujours", // lang: fr-ok
  "project.workflows.intro":
    "Chaque workflow est un processus à part entière. Une demande naît dans l'un d'eux — celui qu'elle nomme, sinon la première règle de routage qu'elle satisfait, sinon le workflow par défaut — et reste attachée à cette version jusqu'à sa fin.", // lang: fr-ok
  "project.workflows.browse": "Parcourir la bibliothèque", // lang: fr-ok
  "project.workflows.new": "Nouveau workflow", // lang: fr-ok
  "project.workflows.noneTitle": "Aucun workflow", // lang: fr-ok
  "project.workflows.none": "Publiez-en un à partir d'un modèle.", // lang: fr-ok
  "project.workflows.label": "Les workflows", // lang: fr-ok
  "project.workflows.routing": "Routage", // lang: fr-ok
  "project.workflows.readRouting": "le routage", // lang: fr-ok
  "project.workflows.readWorkflows": "les workflows", // lang: fr-ok
  "project.workflows.howGood": "La qualité du routage", // lang: fr-ok
  "project.workflows.try": "Essayer le routage", // lang: fr-ok
  "project.workflows.default": "Par défaut", // lang: fr-ok
  "project.workflows.activeVersion": "Version active", // lang: fr-ok
  "project.workflows.openItems": "Dossiers ouverts", // lang: fr-ok
  "project.workflows.routedHere": "Routé ici", // lang: fr-ok
  "project.workflows.whenModel": "quand le modèle le choisit", // lang: fr-ok
  "project.workflows.whatever": "Tout ce qu'aucune règle ne réclame", // lang: fr-ok
  "project.workflows.onlyNamed": "Seulement quand une demande le nomme", // lang: fr-ok
  "project.workflows.published": "Publié", // lang: fr-ok
  "project.workflows.makeDefaultQuestion":
    "Faire de {name} le workflow par défaut ? Une demande qui ne nomme aucun workflow et ne satisfait aucune règle naît désormais dans {name} ; les dossiers déjà en cours restent où ils sont.", // lang: fr-ok
  "project.workflows.makeDefault": "Définir par défaut", // lang: fr-ok
  "project.workflows.deactivate": "Désactiver", // lang: fr-ok
  "project.workflows.share": "Partager dans la bibliothèque", // lang: fr-ok
  "project.workflows.name": "Nom", // lang: fr-ok
  "project.workflows.search": "Rechercher dans les workflows : nom, version, routage, auteur…", // lang: fr-ok
  "project.workflows.shareManyQuestion":
    "Partager ces {n} workflow(s) dans la bibliothèque de l'organisation : {names} ? Chaque projet de {org} pourra alors en adopter une copie ; les changements ultérieurs n'atteignent la bibliothèque que s'il est partagé de nouveau.", // lang: fr-ok
  "project.workflows.deactivateManyQuestion":
    "Désactiver ces {n} workflow(s) : {names} ? Ils ne prennent plus de nouvelle demande ; leurs {count} dossier(s) ouvert(s) finissent sur leur version. En publier un de nouveau le rétablit.", // lang: fr-ok
  "project.workflows.nameTaken": "Un workflow nommé {name} existe déjà", // lang: fr-ok
  "project.workflows.renameRefused": "renommage refusé", // lang: fr-ok
  "project.workflows.renameLabel": "Renommer {name}", // lang: fr-ok
  "project.workflows.hidden":
    "Ce nom est désormais pris par une page de la console : renommez-le pour l'ouvrir. Le nouveau nom reprend son routage ; ses dossiers ouverts finissent sur leur version.", // lang: fr-ok
  "project.workflows.newName": "Nouveau nom", // lang: fr-ok
  "project.workflows.rename": "Renommer {name}", // lang: fr-ok
  "project.workflows.saved":
    "Routage enregistré — il s'applique à la prochaine demande qui arrive", // lang: fr-ok
  "project.workflows.refused": "refusé", // lang: fr-ok
  "project.workflows.strategy": "Stratégie", // lang: fr-ok
  "project.workflows.namedAlways":
    "Une demande qui nomme son workflow y va toujours.", // lang: fr-ok
  "project.workflows.defaultWorkflow": "Workflow par défaut", // lang: fr-ok
  "project.workflows.chooseDefault": "Choisir le workflow par défaut", // lang: fr-ok
  "project.workflows.noRule":
    "Aucune règle — chaque demande qui ne nomme aucun workflow va au workflow par défaut.", // lang: fr-ok
  "project.workflows.rules": "Règles de routage", // lang: fr-ok
  "project.workflows.editRule": "Modifier la règle {n}", // lang: fr-ok
  "project.workflows.edit": "Modifier", // lang: fr-ok
  "project.workflows.upRule": "Monter la règle {n}", // lang: fr-ok
  "project.workflows.up": "Monter", // lang: fr-ok
  "project.workflows.downRule": "Descendre la règle {n}", // lang: fr-ok
  "project.workflows.down": "Descendre", // lang: fr-ok
  "project.workflows.removeRule": "Retirer la règle {n}", // lang: fr-ok
  "project.workflows.remove": "Retirer", // lang: fr-ok
  "project.workflows.newRule": "Nouvelle règle de routage", // lang: fr-ok
  "project.workflows.editRoutingRule": "Modifier la règle de routage {n}", // lang: fr-ok
  "project.workflows.labelledAnyOf": "Étiqueté (l'une de)", // lang: fr-ok
  "project.workflows.labelledAllOf": "Étiqueté (toutes)", // lang: fr-ok
  "project.workflows.ofTypeLabel": "De type", // lang: fr-ok
  "project.workflows.goesTo": "Va vers", // lang: fr-ok
  "project.workflows.addRule": "Ajouter la règle", // lang: fr-ok
  "project.workflows.updateRule": "Mettre à jour la règle {n}", // lang: fr-ok
  "project.workflows.cancel": "Annuler", // lang: fr-ok
  "project.workflows.needsLabel":
    "Une règle a besoin d'une étiquette ou d'un type", // lang: fr-ok
  "project.workflows.modelReads": "Ce que lit le modèle", // lang: fr-ok
  "project.workflows.modelReadsLegend":
    "Ce que le modèle lit de chaque workflow : sa description, et une indication que vous écrivez ici — les demandes qu'il prend, dans les mots qu'emploient les gens.", // lang: fr-ok
  "project.workflows.noDescription": "Pas de description dans son YAML.", // lang: fr-ok
  "project.workflows.hintFor": "Indication de routage pour {name}", // lang: fr-ok
  "project.workflows.hintPlaceholder":
    "nouvelles recrues, arrivées, premier jour", // lang: fr-ok
  "project.workflows.minConfidence": "Confiance minimale", // lang: fr-ok
  "project.workflows.minConfidenceSays":
    "Un modèle de décision (une entrée du catalogue activée pour router et décider) répond avec une probabilité ; en dessous de celle-ci, le workflow par défaut prend la demande. Vide : chaque réponse est retenue. Un modèle de conversation ne donne pas de probabilité et n'y est jamais soumis.", // lang: fr-ok
  "project.workflows.probability": "Une probabilité entre 0 et 1", // lang: fr-ok
  "project.workflows.unsaved":
    "Le routage a des modifications non enregistrées", // lang: fr-ok
  "project.workflows.chooseBeforeSaving":
    "Choisissez un workflow par défaut avant d'enregistrer", // lang: fr-ok
  "project.workflows.discard": "Abandonner", // lang: fr-ok
  "project.workflows.save": "Enregistrer le routage", // lang: fr-ok
  "project.workflows.byExplicit": "nommé dans la demande", // lang: fr-ok
  "project.workflows.byRule": "par une règle", // lang: fr-ok
  "project.workflows.byLlm": "choisi par le modèle", // lang: fr-ok
  "project.workflows.byDefault": "le workflow par défaut", // lang: fr-ok
  "project.workflows.tryLead":
    "Une demande telle qu'elle arriverait, confrontée au routage enregistré. Rien n'est créé ; quand le modèle est sollicité, son appel est imputé aux coûts.", // lang: fr-ok
  "project.workflows.title": "Titre", // lang: fr-ok
  "project.workflows.description": "Descriptif", // lang: fr-ok
  "project.workflows.labels": "Étiquettes", // lang: fr-ok
  "project.workflows.tryButton": "Essayer", // lang: fr-ok
  "project.workflows.noWorkflow": "aucun workflow", // lang: fr-ok
  "project.workflows.confidence": ", confiance {value}", // lang: fr-ok
  "project.guardrails.addRule": "Ajouter une règle de permission", // lang: fr-ok
  "project.guardrails.pasteRule": "Collez ceci sous permissions: dans le YAML", // lang: fr-ok
  "project.guardrails.permissions": "Permissions", // lang: fr-ok
  "project.guardrails.noRule": "aucune règle écrite", // lang: fr-ok
  "project.guardrails.rulesSummary": "{deny} jamais · {ask} sur décision d'une personne · {allow} autorisées", // lang: fr-ok
  "project.guardrails.tryLead": "Demandez ce que les règles disent d'un appel, avant qu'un agent ne le fasse. Rien n'est exécuté.", // lang: fr-ok
  "project.knowledgePage.externalAdminOnly": "Créer une base de connaissances qui est une fenêtre sur un index externe demande un administrateur de l'organisation : son connecteur détient une clé qui peut lire comme n'importe quelle personne. Demandez-en un, ou passez par la page des connaissances de l'organisation.", // lang: fr-ok
  "project.home.discussionsAbout": "Discussions à propos de ce projet ({count})", // lang: fr-ok
};
