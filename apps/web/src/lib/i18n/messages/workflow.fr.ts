// SPDX-License-Identifier: Apache-2.0
// The French messages of workflows, journeys, live boards, tickets, actions and procedures (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { workflow as english } from "./workflow.en";

export const workflow: Record<keyof typeof english, string> = {
  "workflow.actors.title": "Acteurs", // lang: fr-ok
  "workflow.actors.list": "Acteurs du workflow", // lang: fr-ok
  "workflow.actors.editLabel": "Modifier l'acteur {name}", // lang: fr-ok
  "workflow.actors.edit": "Modifier", // lang: fr-ok
  "workflow.actors.removeLabel": "Retirer l'acteur {name}", // lang: fr-ok
  "workflow.actors.remove": "Retirer", // lang: fr-ok
  "workflow.actors.addForm": "Ajouter un acteur", // lang: fr-ok
  "workflow.actors.add": "Ajouter", // lang: fr-ok
  "workflow.actors.kindAgent": "Un agent", // lang: fr-ok
  "workflow.actors.kindHuman": "Les membres d'un groupe", // lang: fr-ok
  "workflow.actors.kindJob": "Un traitement (une commande, sans modèle)", // lang: fr-ok
  "workflow.actors.kindDecision":
    "Une décision (un modèle répond à des questions typées)", // lang: fr-ok
  "workflow.actors.kindSystem": "La plateforme", // lang: fr-ok
  "workflow.actors.agent": "Agent", // lang: fr-ok
  "workflow.actors.inOrg": "dans votre organisation", // lang: fr-ok
  "workflow.actors.installedWhenPublished": "installé à la publication", // lang: fr-ok
  "workflow.actors.role": "Rôle", // lang: fr-ok
  "workflow.actors.group": "Groupe", // lang: fr-ok
  "workflow.actors.slaHours": "Répond sous (heures)", // lang: fr-ok
  "workflow.actors.command": "Commande (des mots, sans shell)", // lang: fr-ok
  "workflow.actors.name": "Nom dans le workflow", // lang: fr-ok
  "workflow.actors.nameTaken": "Un acteur porte déjà ce nom.", // lang: fr-ok
  "workflow.actors.submit": "Ajouter l'acteur", // lang: fr-ok
  "workflow.actor.decisionOne":
    "décision `{role}` par {model}, {count} question", // lang: fr-ok
  "workflow.actor.decisionMany":
    "décision `{role}` par {model}, {count} questions", // lang: fr-ok
  "workflow.actor.agent": "agent `{agent}`, rôle {role}", // lang: fr-ok
  "workflow.actor.agentPlaybook": "agent (playbook), rôle {role}", // lang: fr-ok
  "workflow.actor.humanWithin": "membres de @{group}, sous {hours} h", // lang: fr-ok
  "workflow.actor.human": "membres de @{group}", // lang: fr-ok
  "workflow.actor.humanUserFirst": "{user}, puis les membres de @{group}", // lang: fr-ok
  "workflow.actor.responsible": "le responsable du dossier", // lang: fr-ok
  "workflow.actor.jobOn": "traitement {role} sur {image}", // lang: fr-ok
  "workflow.actor.job": "traitement {role}", // lang: fr-ok
  "workflow.actor.system": "la plateforme", // lang: fr-ok
  "workflow.artifacts.originFeedback": "le motif de refus d'une personne", // lang: fr-ok
  "workflow.artifacts.originField": "un champ du dossier", // lang: fr-ok
  "workflow.artifacts.originAttached": "un fichier joint au dossier", // lang: fr-ok
  "workflow.artifacts.originMissing": "rien ne le produit", // lang: fr-ok
  "workflow.artifacts.title": "Documents", // lang: fr-ok
  "workflow.artifacts.artifact": "Document", // lang: fr-ok
  "workflow.artifacts.type": "Type", // lang: fr-ok
  "workflow.artifacts.producedBy": "Produit par", // lang: fr-ok
  "workflow.artifacts.readBy": "Lu par", // lang: fr-ok
  "workflow.artifacts.context": "contexte de chaque étape d'agent", // lang: fr-ok
  "workflow.artifacts.inPullRequest": "dans la pull request", // lang: fr-ok
  "workflow.artifacts.inline": "en ligne", // lang: fr-ok
  "workflow.artifacts.onRejection": "en cas de refus", // lang: fr-ok
  "workflow.attachments.atMost": "{name} : {max} fichiers au plus", // lang: fr-ok
  "workflow.attachments.dropZone": "Zone de dépôt des fichiers", // lang: fr-ok
  "workflow.attachments.drop": "Déposez des fichiers ici, ou choisissez-les.", // lang: fr-ok
  "workflow.attachments.files": "Fichiers", // lang: fr-ok
  "workflow.attachments.removeLabel": "Retirer {name}", // lang: fr-ok
  "workflow.attachments.remove": "Retirer", // lang: fr-ok
  "workflow.attachments.countRequired":
    "{count} sur {min} requis, {max} au plus", // lang: fr-ok
  "workflow.attachments.countNoneRequired":
    "{count}, aucun requis, {max} au plus", // lang: fr-ok
  "workflow.catalogue.sourceCore": "Plateforme", // lang: fr-ok
  "workflow.catalogue.sourceOrg": "Votre organisation", // lang: fr-ok
  "workflow.catalogue.sourceTemplate": "Modèle {name}", // lang: fr-ok
  "workflow.catalogue.sourcePlugin": "Greffon {name}", // lang: fr-ok
  "workflow.catalogue.resolutionOrg": "dans votre organisation", // lang: fr-ok
  "workflow.catalogue.resolutionPlugin": "installé par un greffon", // lang: fr-ok
  "workflow.catalogue.resolutionRemote": "distant (A2A)", // lang: fr-ok
  "workflow.catalogue.resolutionCatalogue": "installé à l'adoption", // lang: fr-ok
  "workflow.catalogue.resolutionUnresolved":
    "indisponible : installez d'abord son greffon", // lang: fr-ok
  "workflow.board.default": "Par défaut", // lang: fr-ok
  "workflow.board.ticketsOne": "1 dossier", // lang: fr-ok
  "workflow.board.ticketsMany": "{count} dossiers", // lang: fr-ok
  "workflow.board.waiting": " · {count} en attente", // lang: fr-ok
  "workflow.board.paused": " · {count} en pause", // lang: fr-ok
  "workflow.board.notStartedTitle": "Rien ne s'exécute tant qu'une personne ne l'a pas démarré.", // lang: fr-ok
  "workflow.board.onlyThis": "Seulement ce workflow", // lang: fr-ok
  "workflow.board.noItem": "Aucun dossier dans ce workflow.", // lang: fr-ok
  "workflow.board.noItemHidden":
    "Aucun dossier dans ce workflow ({hidden} colonnes vides masquées).", // lang: fr-ok
  "workflow.board.columnsOf": "Colonnes de {name}", // lang: fr-ok
  "workflow.board.latestEvents": "Derniers événements", // lang: fr-ok
  "workflow.board.columnOne": "{column}, {count} dossier", // lang: fr-ok
  "workflow.board.columnMany": "{column}, {count} dossiers", // lang: fr-ok
  "workflow.board.notAState":
    "Pas un état de ce workflow — des dossiers laissés ici par une version antérieure", // lang: fr-ok
  "workflow.board.showAll": "Afficher les {count}", // lang: fr-ok
  "workflow.board.stopped": "Arrêtés", // lang: fr-ok
  "workflow.board.restrictedTitle": "Lisible par les lecteurs de {bases}", // lang: fr-ok
  "workflow.board.restricted": "Restreint", // lang: fr-ok
  "workflow.board.attempt": "{role} · tentative {attempt}", // lang: fr-ok
  "workflow.board.blockedBy": "Bloqué par {keys}", // lang: fr-ok
  "workflow.board.blockerElsewhere": "Un ticket du projet {project}", // lang: fr-ok
  "workflow.board.startsWhenUnblocked": "Il démarre quand ils seront clos.", // lang: fr-ok
  "workflow.board.resumesWhenUnblocked": "Il reprend quand ils seront clos.", // lang: fr-ok
  "workflow.board.readyToStart": "Prêt à démarrer", // lang: fr-ok
  "workflow.board.pausedBy": "Mis en pause par {name} {when}", // lang: fr-ok
  "workflow.board.pausedAt": "Mis en pause {when}", // lang: fr-ok
  "workflow.board.refused": "La plateforme a refusé.", // lang: fr-ok
  "workflow.board.doTask": "Faire la tâche", // lang: fr-ok
  "workflow.live.started": "démarré{stage}", // lang: fr-ok
  "workflow.live.finished": "terminé{stage}", // lang: fr-ok
  "workflow.live.failedWhy": "échoué{stage} ({reason})", // lang: fr-ok
  "workflow.live.failed": "échoué{stage}", // lang: fr-ok
  "workflow.live.cancelled": "annulé{stage}", // lang: fr-ok
  "workflow.live.moved": "passé de {from} à {to}", // lang: fr-ok
  "workflow.live.decided": "{what} décidé", // lang: fr-ok
  "workflow.live.requestDecided": "demande décidée", // lang: fr-ok
  "workflow.live.latestEvents": "Derniers événements", // lang: fr-ok
  "workflow.live.waitingFirst": "En attente du premier événement.", // lang: fr-ok
  "workflow.live.summary": "Résumé", // lang: fr-ok
  "workflow.decision.typeYesNo": "Oui / non", // lang: fr-ok
  "workflow.decision.typeChoice": "Un choix dans une liste", // lang: fr-ok
  "workflow.decision.typeScore": "Une note (niveaux ordonnés)", // lang: fr-ok
  "workflow.decision.problemRole":
    "Le rôle compte de 2 à 32 minuscules, chiffres ou `_`, et commence par une lettre.", // lang: fr-ok
  "workflow.decision.problemModel":
    "Nommez le modèle : une entrée du catalogue avec l'usage `decide`.", // lang: fr-ok
  "workflow.decision.problemNoSource":
    "Nommez au moins une source que le modèle lit.", // lang: fr-ok
  "workflow.decision.problemTooManySources": "{max} sources au plus.", // lang: fr-ok
  "workflow.decision.problemNoQuestion": "Posez au moins une question.", // lang: fr-ok
  "workflow.decision.problemTooManyQuestions": "{max} questions au plus.", // lang: fr-ok
  "workflow.decision.problemQuestionName":
    "Question {n} : son nom est fait de minuscules, chiffres ou `_`, et commence par une lettre.", // lang: fr-ok
  "workflow.decision.problemQuestionTaken":
    "Question {n} : une autre question s'appelle déjà `{name}`.", // lang: fr-ok
  "workflow.decision.problemQuestionCollides":
    "Question {n} : `{name}` entre en conflit avec la probabilité d'une question, `<nom>{suffix}`.", // lang: fr-ok
  "workflow.decision.problemQuestionAsk":
    "Question {n} : dites ce qui est demandé.", // lang: fr-ok
  "workflow.decision.problemQuestionLong":
    "Question {n} : 2000 caractères d'instructions au plus.", // lang: fr-ok
  "workflow.decision.problemChoice":
    "Question {n} : un choix propose de 2 à 100 options.", // lang: fr-ok
  "workflow.decision.problemScore":
    "Question {n} : une note a de 2 à 10 niveaux.", // lang: fr-ok
  "workflow.decision.problemOnce":
    "Question {n} : chaque option n'est nommée qu'une fois.", // lang: fr-ok
  "workflow.decision.problemTimeout":
    "Le délai de réponse est un nombre entier de secondes, de 1 à {max}.", // lang: fr-ok
  "workflow.decision.role": "Rôle", // lang: fr-ok
  "workflow.decision.model":
    "Modèle (une entrée du catalogue avec l'usage decide)", // lang: fr-ok
  "workflow.decision.sends": "Ce qu'elle envoie au modèle, et rien d'autre", // lang: fr-ok
  "workflow.decision.sources": "Sources envoyées au modèle", // lang: fr-ok
  "workflow.decision.removeSource": "Retirer la source {source}", // lang: fr-ok
  "workflow.decision.sendSource": "Envoyer : {source}", // lang: fr-ok
  "workflow.decision.fieldOrOutput":
    "Un champ ou une sortie (fields.nom, outputs.nom)", // lang: fr-ok
  "workflow.decision.addSource": "Ajouter la source", // lang: fr-ok
  "workflow.decision.onlySources":
    "Seuls title, description, labels, type, fields.<nom> ou outputs.<nom> parviennent à une décision.", // lang: fr-ok
  "workflow.decision.questions":
    "Questions (chacune écrit sa réponse et sa probabilité)", // lang: fr-ok
  "workflow.decision.questionName": "Nom de la question {n}", // lang: fr-ok
  "workflow.decision.questionType": "Type de la question {n}", // lang: fr-ok
  "workflow.decision.removeQuestion": "Retirer la question {name}", // lang: fr-ok
  "workflow.decision.remove": "Retirer", // lang: fr-ok
  "workflow.decision.questionInstructions": "Instructions de la question {n}", // lang: fr-ok
  "workflow.decision.questionPlaceholder":
    "Ce qui est demandé, en termes simples", // lang: fr-ok
  "workflow.decision.questionOptions":
    "Options de la question {n} (séparées par des virgules)", // lang: fr-ok
  "workflow.decision.questionLevels":
    "Niveaux de la question {n}, du plus bas au plus haut (séparés par des virgules)", // lang: fr-ok
  "workflow.decision.writes": "Écrit", // lang: fr-ok
  "workflow.decision.writesAnd": "et", // lang: fr-ok
  "workflow.decision.addQuestion": "Ajouter une question", // lang: fr-ok
  "workflow.decision.timeout": "Répond sous (secondes, {seconds} si vide)", // lang: fr-ok
  "workflow.decision.stillNeeds": "Ce qui manque encore à la décision", // lang: fr-ok
  "workflow.decision.editLabel": "Modifier la décision {name}", // lang: fr-ok
  "workflow.decision.save": "Enregistrer la décision", // lang: fr-ok
  "workflow.decision.cancel": "Annuler", // lang: fr-ok
  "workflow.calibration.stepLets":
    "Le workflow laisse passer une réponse à partir de {output} ≥ {value}", // lang: fr-ok
  "workflow.calibration.stepNoneBefore": "Le ", // lang: fr-ok
  "workflow.calibration.stepNoneAfter":
    " du workflow ne fixe aucun seuil sur {output}.", // lang: fr-ok
  "workflow.calibration.stepNamed": "Le seuil du workflow", // lang: fr-ok
  "workflow.calibration.stepEmpty":
    "Aucune décision enregistrée pour l'instant : le registre mesure cette étape dès qu'elle a décidé et que l'issue d'un dossier est connue. D'ici là, un seuil sur la probabilité est une supposition.", // lang: fr-ok
  "workflow.calibration.guess":
    "La probabilité est celle du modèle tant que la plateforme n'a pas mesuré cette étape : un seuil sur elle est une supposition.", // lang: fr-ok
  "workflow.calibration.measured":
    "La probabilité est mesurée par rapport à ce qui s'est passé ensuite : la fréquence des bonnes réponses à chaque seuil figure sous Calibrage.", // lang: fr-ok
  "workflow.calibration.declaredBy": "déclarée par {model}{version}", // lang: fr-ok
  "workflow.calibration.answeredBy": "donnée par {model}{version}", // lang: fr-ok
  "workflow.calibration.measuredAt":
    " (mesuré à {threshold}, le seuil inférieur le plus proche) : ", // lang: fr-ok
  "workflow.calibration.reach":
    "{coverage} des décisions observées l'atteignent ({count}), dont {accuracy} justes.", // lang: fr-ok
  "workflow.calibration.noneReach":
    " : aucune décision observée ne l'atteint encore.", // lang: fr-ok
  "workflow.calibration.below":
    "{named}, {value}, est inférieur au seuil suggéré de {suggested} : les réponses entre les deux passent alors que, mesurées, elles sont justes moins souvent que l'objectif.", // lang: fr-ok
  "workflow.calibration.reliability": "Fiabilité de {question}", // lang: fr-ok
  "workflow.calibration.probability": "Probabilité", // lang: fr-ok
  "workflow.calibration.decisions": "Décisions", // lang: fr-ok
  "workflow.calibration.said": "Annoncé", // lang: fr-ok
  "workflow.calibration.right": "Juste", // lang: fr-ok
  "workflow.calibration.barNote":
    "La barre indique la fréquence des bonnes réponses, le trait ce que le modèle annonçait : la barre d'un modèle calibré atteint son trait.", // lang: fr-ok
  "workflow.calibration.observedOne":
    "{count} décision observée ; il en faut {needed}", // lang: fr-ok
  "workflow.calibration.observedMany":
    "{count} décisions observées ; il en faut {needed}", // lang: fr-ok
  "workflow.calibration.noTarget": "aucun seuil n'atteint la justesse visée", // lang: fr-ok
  "workflow.calibration.of": "Calibrage de {question}, {who}", // lang: fr-ok
  "workflow.calibration.observed": "{observed} décisions observées sur {count}", // lang: fr-ok
  "workflow.calibration.rightAndError":
    " · dont {accuracy} justes · erreur de calibrage attendue {ece}", // lang: fr-ok
  "workflow.calibration.suggested":
    "Seuil suggéré pour une justesse de {target} : {threshold}, le plus bas qui l'atteint.", // lang: fr-ok
  "workflow.calibration.noSuggestion": "Aucun seuil suggéré : {reason}.", // lang: fr-ok
  "workflow.routingCalibration.lets":
    "Le routage retient la réponse du modèle à partir d'une probabilité ≥ {value}, la confiance minimale", // lang: fr-ok
  "workflow.routingCalibration.none":
    "Aucune confiance minimale n'est fixée : le routage retient toutes les réponses du modèle.", // lang: fr-ok
  "workflow.routingCalibration.named": "La confiance minimale", // lang: fr-ok
  "workflow.routingCalibration.empty":
    "Aucun routage enregistré pour l'instant : le registre le mesure dès qu'un modèle de décision a routé un dossier et qu'une personne a changé son workflow, ou qu'il s'est terminé. D'ici là, la confiance minimale est une supposition.", // lang: fr-ok
  "workflow.routingCalibration.intro":
    "Un routage est juste quand personne n'a changé le workflow du dossier avant sa fin, ou quand le workflow vers lequel une personne l'a déplacé est celui que le modèle avait répondu. Un dossier annulé sans changement n'est pas compté.", // lang: fr-ok
  "workflow.decisionChip.label": "Décision", // lang: fr-ok
  "workflow.decisionChip.oneOf": "l'une de {values}", // lang: fr-ok
  "workflow.decisionChip.oneOfLowest":
    "l'une de {values}, de la plus basse à la plus haute", // lang: fr-ok
  "workflow.decisionChip.trueFalse": "true ou false", // lang: fr-ok
  "workflow.decisionChip.kindChoice": "choix", // lang: fr-ok
  "workflow.decisionChip.kindScore": "note", // lang: fr-ok
  "workflow.decisionChip.kindYesNo": "oui/non", // lang: fr-ok
  "workflow.draftBar.pendingOne": "{count} modification pas encore publiée", // lang: fr-ok
  "workflow.draftBar.pendingMany": "{count} modifications pas encore publiées", // lang: fr-ok
  "workflow.draftBar.resumed": " — conservées depuis votre dernière visite", // lang: fr-ok
  "workflow.draftBar.validating": " — validation…", // lang: fr-ok
  "workflow.draftBar.invalid": " — le workflow serait invalide", // lang: fr-ok
  "workflow.draftBar.undo": "Annuler", // lang: fr-ok
  "workflow.draftBar.discardQuestionOne":
    "Abandonner {count} modification non publiée ? Le workflow revient à la v{version} — annuler ne pourra pas la rétablir.", // lang: fr-ok
  "workflow.draftBar.discardQuestionMany":
    "Abandonner {count} modifications non publiées ? Le workflow revient à la v{version} — annuler ne pourra pas les rétablir.", // lang: fr-ok
  "workflow.draftBar.discardConfirm": "Abandonner mes modifications", // lang: fr-ok
  "workflow.draftBar.discard": "Abandonner", // lang: fr-ok
  "workflow.draftBar.publish": "Publier la v{version}", // lang: fr-ok
  "workflow.draftBar.unreachable":
    "Impossible de valider le texte : {message} — la publication attend un verdict.", // lang: fr-ok
  "workflow.draftBar.retry": "Réessayer", // lang: fr-ok
  "workflow.draftBar.conflict":
    "Quelqu'un a publié une version plus récente entre-temps : vous êtes parti de la v{read}, le workflow est maintenant en v{published}.", // lang: fr-ok
  "workflow.draftBar.reload":
    "Recharger la v{version} (abandonner mes modifications)", // lang: fr-ok
  "workflow.draftBar.overwrite": "Publier par-dessus la v{version}", // lang: fr-ok
  "workflow.draftBar.lastChange": "Dernière modification", // lang: fr-ok
  "workflow.draft.noAnswer": "le serveur n'a pas répondu", // lang: fr-ok
  "workflow.draft.editRefused": "modification refusée", // lang: fr-ok
  "workflow.draft.undoRefused": "annulation refusée", // lang: fr-ok
  "workflow.draft.published":
    "{name} v{version} publiée — les dossiers en cours se terminent sur leur version", // lang: fr-ok
  "workflow.draft.publishRefused": "publication refusée", // lang: fr-ok
  "workflow.fields.typeText": "Texte", // lang: fr-ok
  "workflow.fields.typeNumber": "Nombre", // lang: fr-ok
  "workflow.fields.typeInteger": "Nombre entier", // lang: fr-ok
  "workflow.fields.typeBoolean": "Oui / non", // lang: fr-ok
  "workflow.fields.typeDate": "Date", // lang: fr-ok
  "workflow.fields.name": "Nom du champ {n}", // lang: fr-ok
  "workflow.fields.label": "Libellé du champ {n}", // lang: fr-ok
  "workflow.fields.kept": "conservé tel quel", // lang: fr-ok
  "workflow.fields.type": "Type du champ {n}", // lang: fr-ok
  "workflow.fields.required": "obligatoire", // lang: fr-ok
  "workflow.fields.removeLabel": "Retirer le champ {name}", // lang: fr-ok
  "workflow.fields.remove": "Retirer", // lang: fr-ok
  "workflow.fields.nameRule":
    "Minuscules, chiffres et `_`, en commençant par une lettre.", // lang: fr-ok
  "workflow.fields.add": "Ajouter un champ", // lang: fr-ok
  "workflow.newItem.refused": "demande refusée", // lang: fr-ok
  "workflow.newItem.externalWhere":
    "Crée le ticket dans {tracker} ({where}) et le démarre ici.", // lang: fr-ok
  "workflow.newItem.external":
    "Crée le ticket dans {tracker} et le démarre ici.", // lang: fr-ok
  "workflow.newItem.internal":
    "Créé dans Tranibor : la plateforme lui donne sa clé.", // lang: fr-ok
  "workflow.newItem.workflow": "Workflow", // lang: fr-ok
  "workflow.newItem.fields": "Champs du dossier", // lang: fr-ok
  "workflow.newItem.title": "Titre", // lang: fr-ok
  "workflow.newItem.titlePlaceholder":
    "Chef de projet data pour une mission de 6 mois", // lang: fr-ok
  "workflow.newItem.description": "Description", // lang: fr-ok
  "workflow.newItem.descriptionPlaceholder":
    "Client, date de début, résultat attendu, contraintes…", // lang: fr-ok
  "workflow.newItem.size": "Taille", // lang: fr-ok
  "workflow.newItem.sizeEmpty": "Taille ?", // lang: fr-ok
  "workflow.newItem.budget": "Budget en USD", // lang: fr-ok
  "workflow.newItem.budgetPlaceholder": "budget max, $", // lang: fr-ok
  "workflow.newItem.budgetNote":
    "Un budget ne fait que resserrer celui du workflow.", // lang: fr-ok
  "workflow.newItem.startNow": "Démarrer maintenant", // lang: fr-ok
  "workflow.newItem.sendRest": "Envoyer le reste", // lang: fr-ok
  "workflow.newItem.create": "Créer et démarrer", // lang: fr-ok
  "workflow.newItem.exists":
    "Le dossier existe, et les fichiers restant à envoyer sont conservés ici :", // lang: fr-ok
  "workflow.newItem.open": "ouvrir {key}", // lang: fr-ok
  "workflow.newItem.required": "{label} (obligatoire)", // lang: fr-ok
  "workflow.newItem.list": "{label}, séparés par des virgules", // lang: fr-ok
  "workflow.panels.state": "État {id}", // lang: fr-ok
  "workflow.panels.label": "Libellé", // lang: fr-ok
  "workflow.panels.setLabel": "Définir le libellé", // lang: fr-ok
  "workflow.panels.name": "Nom (toutes les références suivent)", // lang: fr-ok
  "workflow.panels.rename": "Renommer", // lang: fr-ok
  "workflow.panels.removeState": "Supprimer cet état", // lang: fr-ok
  "workflow.panels.newTransitionFrom": "Nouvelle transition depuis {from}", // lang: fr-ok
  "workflow.panels.newStep": "Nouvelle étape", // lang: fr-ok
  "workflow.panels.from": "De", // lang: fr-ok
  "workflow.panels.newTransitionTo": "Nouvelle transition vers", // lang: fr-ok
  "workflow.panels.to": "Vers", // lang: fr-ok
  "workflow.panels.newState": "Un nouvel état…", // lang: fr-ok
  "workflow.panels.newStateName": "Nom du nouvel état", // lang: fr-ok
  "workflow.panels.by": "Par", // lang: fr-ok
  "workflow.panels.add": "Ajouter", // lang: fr-ok
  "workflow.panels.actorPerson": "personne", // lang: fr-ok
  "workflow.panels.actorAgent": "agent {agent}", // lang: fr-ok
  "workflow.panels.actorBuiltIn": "agent intégré", // lang: fr-ok
  "workflow.panels.actorJob": "traitement", // lang: fr-ok
  "workflow.panels.actorSystem": "la plateforme", // lang: fr-ok
  "workflow.panels.actorDecision": "décision", // lang: fr-ok
  "workflow.panels.transition": "Transition", // lang: fr-ok
  "workflow.panels.noId":
    "Cette flèche n'est pas une transition avec un identifiant : modifiez-la dans le YAML.", // lang: fr-ok
  "workflow.panels.transitionId": "Transition {id}", // lang: fr-ok
  "workflow.panels.whoMoves": "Qui la fait avancer", // lang: fr-ok
  "workflow.panels.set": "Définir", // lang: fr-ok
  "workflow.panels.onlyIf": "Seulement si", // lang: fr-ok
  "workflow.panels.removeGuarantee": "Retirer la garantie {name}", // lang: fr-ok
  "workflow.panels.guaranteeToAdd": "Garantie à ajouter", // lang: fr-ok
  "workflow.panels.atMost": "Au plus (heures, vide : la valeur par défaut)", // lang: fr-ok
  "workflow.panels.removeTransition": "Supprimer cette transition", // lang: fr-ok
  "workflow.activity.minutes": "{n} min", // lang: fr-ok
  "workflow.activity.hours": "{n} h", // lang: fr-ok
  "workflow.activity.days": "{n} j", // lang: fr-ok
  "workflow.activity.longest": ", le plus ancien depuis {wait}", // lang: fr-ok
  "workflow.activity.waitingOne":
    "{count} dossier attend dans « {state} »{longest}.", // lang: fr-ok
  "workflow.activity.waitingMany":
    "{count} dossiers attendent dans « {state} »{longest}.", // lang: fr-ok
  "workflow.activity.noRun": "Aucune exécution ces {days} derniers jours.", // lang: fr-ok
  "workflow.activity.runsOne": "{count} exécution", // lang: fr-ok
  "workflow.activity.runsMany": "{count} exécutions", // lang: fr-ok
  "workflow.activity.succeeded": "{count} réussies", // lang: fr-ok
  "workflow.activity.failed": "{count} échouées", // lang: fr-ok
  "workflow.activity.median": "médiane {minutes} min", // lang: fr-ok
  "workflow.activity.lastDays": "{days} derniers jours : {parts}.", // lang: fr-ok
  "workflow.activity.inGroup": "Dans le groupe", // lang: fr-ok
  "workflow.activity.nobodyCarries":
    "personne n'a le groupe {group} (les groupes de l'organisation, et ceux du fournisseur d'identité à la dernière connexion de chaque membre) : une étape qui lui est adressée attend un administrateur de l'organisation", // lang: fr-ok
  "workflow.activity.struck":
    " — barrés : dans le groupe, mais leur rôle ici ne permet pas de répondre", // lang: fr-ok
  "workflow.activity.nobodyMay":
    "aucun de ses membres ne peut répondre dans ce projet : un administrateur de l'organisation devra le faire", // lang: fr-ok
  "workflow.timing.backAsRejected":
    "revient à « {state} » comme s'il était refusé", // lang: fr-ok
  "workflow.timing.goesTo": "passe à « {state} »", // lang: fr-ok
  "workflow.timing.staysIn":
    "reste dans « {state} » jusqu'à ce qu'une personne le prenne", // lang: fr-ok
  "workflow.timing.itsState": "son état", // lang: fr-ok
  "workflow.timing.reminded": "Le groupe reçoit un rappel après {sla} h.", // lang: fr-ok
  "workflow.timing.remindedDefault":
    "Le groupe reçoit un rappel après {sla} h (aucun SLA fixé : {default} h).", // lang: fr-ok
  "workflow.timing.noDecision":
    "Sans décision après {timeout} h, le dossier {where}.", // lang: fr-ok
  "workflow.timing.noDecisionDefault":
    "Sans décision après {timeout} h (aucune limite fixée : {times} × le SLA), le dossier {where}.", // lang: fr-ok
  "workflow.timing.train": "Il attend le train de livraison jusqu'à {hours} h.", // lang: fr-ok
  "workflow.timing.trainDefault":
    "Il attend le train de livraison jusqu'à {hours} h (aucune limite fixée).", // lang: fr-ok
  "workflow.timing.gates": "Il attend {names} jusqu'à {hours} h.", // lang: fr-ok
  "workflow.timing.gatesDefault":
    "Il attend {names} jusqu'à {hours} h (aucune limite fixée).", // lang: fr-ok
  "workflow.timing.nothingWaits":
    "Rien dans cette étape n'attend un événement extérieur : la limite de {hours} h ne s'applique encore à rien.", // lang: fr-ok
  "workflow.timing.defaultHint":
    "Le workflow par défaut du projet : un dossier le suit, sauf s'il en nomme un autre ou qu'une règle de routage l'envoie ailleurs.", // lang: fr-ok
  "workflow.unreadable.text":
    "Le YAML du brouillon ne se lit pas comme un workflow : la dernière version valide est affichée.", // lang: fr-ok
  "workflow.unreadable.fix": "Corrigez-le dans l'onglet YAML", // lang: fr-ok
  "workflow.settings.title": "Workflow", // lang: fr-ok
  "workflow.settings.description": "Description", // lang: fr-ok
  "workflow.settings.startsIn": "Une demande démarre dans", // lang: fr-ok
  "workflow.settings.firstState": "Le premier état (par défaut)", // lang: fr-ok
  "workflow.settings.fields": "Champs d'une demande", // lang: fr-ok
  "workflow.settings.save": "Enregistrer les champs du workflow", // lang: fr-ok
  "workflow.step.notInstalled":
    "non installé : s'installe à la publication de ce workflow", // lang: fr-ok
  "workflow.step.unknownAgent": "agent inconnu", // lang: fr-ok
  "workflow.step.unavailable": "indisponible : {reason}", // lang: fr-ok
  "workflow.step.wouldNotStart": "une exécution ne démarrerait pas", // lang: fr-ok
  "workflow.step.missingPaths":
    "sauf si le dossier a été créé avec des chemins autorisés, l'agent peut modifier n'importe quel fichier du dépôt (`**`), et `scope_respected` n'a rien pour l'en empêcher", // lang: fr-ok
  "workflow.step.readsEmpty": "l'étape le lit vide", // lang: fr-ok
  "workflow.step.originFeedback": "le motif de refus d'une personne", // lang: fr-ok
  "workflow.step.originField": "un champ du dossier", // lang: fr-ok
  "workflow.step.nothingProduces": "rien ne le produit — {consequence}", // lang: fr-ok
  "workflow.step.from": "de", // lang: fr-ok
  "workflow.step.theAnswer": "la réponse, {words}", // lang: fr-ok
  "workflow.step.itsProbability": "sa probabilité, de 0 à 1", // lang: fr-ok
  "workflow.step.who": "Qui", // lang: fr-ok
  "workflow.step.builtIn": "agent intégré, absent du registre", // lang: fr-ok
  "workflow.step.role": "rôle {role}", // lang: fr-ok
  "workflow.step.inImage": "dans {image}", // lang: fr-ok
  "workflow.step.model": "Modèle", // lang: fr-ok
  "workflow.step.answersWithin":
    "— répond sous {seconds} s, via la passerelle du projet", // lang: fr-ok
  "workflow.step.sends": "Envoie", // lang: fr-ok
  "workflow.step.nothingElse":
    "rien d'autre ne parvient au modèle : ni le dépôt, ni la mémoire", // lang: fr-ok
  "workflow.step.asks": "Demande", // lang: fr-ok
  "workflow.step.reads": "Lit", // lang: fr-ok
  "workflow.step.produces": "Produit", // lang: fr-ok
  "workflow.step.readBy": " — lu par {readers}", // lang: fr-ok
  "workflow.step.branch": "des modifications sur la branche du dossier", // lang: fr-ok
  "workflow.step.compares":
    "Une transition depuis l'état suivant les compare :", // lang: fr-ok
  "workflow.step.calibration": "Calibrage", // lang: fr-ok
  "workflow.transition.listExpected":
    'une liste est attendue : `[{"effect": …}]`', // lang: fr-ok
  "workflow.transition.notJson": "pas du JSON", // lang: fr-ok
  "workflow.transition.title": "Titre", // lang: fr-ok
  "workflow.transition.nothing": "Rien", // lang: fr-ok
  "workflow.transition.openPr": "Ouvre une pull request", // lang: fr-ok
  "workflow.transition.mergePr": "Fusionne la pull request", // lang: fr-ok
  "workflow.transition.goesThroughTrain": "Passe par un train de livraison, qui est retiré : un workflow qui en prend un ne se publie plus. Sortez l'étape du train, puis remplissez Déployer avec Argo CD.", // lang: fr-ok
  "workflow.transition.inputsOutputs": "Entrées et sorties", // lang: fr-ok
  "workflow.transition.reads": "Lit (noms, séparés par des virgules)", // lang: fr-ok
  "workflow.transition.writes": "Écrit (noms, séparés par des virgules)", // lang: fr-ok
  "workflow.transition.whenFails": "En cas d'échec ou de refus", // lang: fr-ok
  "workflow.transition.backTo": "Retour à", // lang: fr-ok
  "workflow.transition.attempts": "Tentatives", // lang: fr-ok
  "workflow.transition.thenTo": "Puis vers", // lang: fr-ok
  "workflow.transition.refusalTo": "Le refus d'une personne mène à", // lang: fr-ok
  "workflow.transition.platformDoes": "Ce que fait la plateforme", // lang: fr-ok
  "workflow.transition.effect": "Effet d'une étape de la plateforme", // lang: fr-ok
  "workflow.transition.approvedBy": "Approuvé par", // lang: fr-ok
  "workflow.deploy.title": "Déployer avec Argo CD", // lang: fr-ok
  "workflow.deploy.explain": "La plateforme lit ce que la synchronisation changerait, une personne l'approuve, puis la plateforme synchronise exactement ce commit et attend que les applications l'exécutent et soient en bonne santé. Aucun agent. Il faut un connecteur GitOps (le plugin `gitops-argocd`) ouvert à ce projet.", // lang: fr-ok
  "workflow.deploy.applications": "Applications (séparées par des virgules ; vide : celles du projet)", // lang: fr-ok
  "workflow.deploy.waits": "Attend la bonne santé, au plus (heures)", // lang: fr-ok
  "workflow.deploy.failsTo": "En cas d'échec, va vers", // lang: fr-ok
  "workflow.deploy.save": "Enregistrer le déploiement", // lang: fr-ok
  "workflow.transition.task": "Une tâche faite par une personne", // lang: fr-ok
  "workflow.transition.instructions": "Consignes", // lang: fr-ok
  "workflow.transition.fillIn": "Ce qu'elle remplit (champs du dossier)", // lang: fr-ok
  "workflow.transition.attest": "Ce qu'elle atteste", // lang: fr-ok
  "workflow.transition.action": "Une action gouvernée", // lang: fr-ok
  "workflow.transition.kind": "Nature", // lang: fr-ok
  "workflow.transition.justification": "Justification", // lang: fr-ok
  "workflow.transition.effects": "Effets (liste JSON)", // lang: fr-ok
  "workflow.transition.fanOut": "Un dossier enfant par élément (fan-out)", // lang: fr-ok
  "workflow.transition.childWorkflow": "Workflow de chaque enfant", // lang: fr-ok
  "workflow.transition.forEach": "Pour chaque élément de", // lang: fr-ok
  "workflow.transition.childTitle": "Titre d'un enfant", // lang: fr-ok
  "workflow.transition.atMost": "Au plus", // lang: fr-ok
  "workflow.transition.saveIo": "Enregistrer les entrées et sorties", // lang: fr-ok
  "workflow.transition.saveFailure": "Enregistrer le chemin d'échec", // lang: fr-ok
  "workflow.transition.saveRefusal": "Enregistrer le chemin de refus", // lang: fr-ok
  "workflow.transition.saveEffect": "Enregistrer l'effet", // lang: fr-ok
  "workflow.transition.leaveTrain": "Sortir du train de livraison", // lang: fr-ok
  "workflow.transition.saveTask": "Enregistrer la tâche", // lang: fr-ok
  "workflow.transition.saveAction": "Enregistrer l'action", // lang: fr-ok
  "workflow.transition.saveFanOut": "Enregistrer le fan-out", // lang: fr-ok
  "workflow.changeWorkflow.moveTo": "Déplacer ce dossier vers", // lang: fr-ok
  "workflow.changeWorkflow.explain":
    "Il quitte {current} et repart de la première étape de {target} ; la demande en attente d'une personne est close, sans rien juger. Refusé pendant qu'un agent tourne : arrêtez le dossier ou laissez d'abord l'exécution se terminer.", // lang: fr-ok
  "workflow.changeWorkflow.itsWorkflow": "son workflow", // lang: fr-ok
  "workflow.changeWorkflow.confirm": "Changer le workflow", // lang: fr-ok
  "workflow.changeWorkflow.why":
    "Pourquoi (facultatif, conservé dans le journal d'audit)", // lang: fr-ok
  "workflow.changeWorkflow.button": "Changer de workflow", // lang: fr-ok
  "workflow.draftCard.viaAsk": "l'assistant d'une discussion", // lang: fr-ok
  "workflow.draftCard.theClient": "le client {client}", // lang: fr-ok
  "workflow.draftCard.aClient": "un client", // lang: fr-ok
  "workflow.draftCard.withAgent": "{client} (agent externe {agent})", // lang: fr-ok
  "workflow.draftCard.approve": "approuver", // lang: fr-ok
  "workflow.draftCard.sendBack": "renvoyer", // lang: fr-ok
  "workflow.draftCard.answer": "répondre", // lang: fr-ok
  "workflow.draftCard.doTask": "faire la tâche", // lang: fr-ok
  "workflow.draftCard.notDiscarded": "brouillon non abandonné", // lang: fr-ok
  "workflow.draftCard.draft": "Brouillon", // lang: fr-ok
  "workflow.draftCard.proposesTo": " — propose de", // lang: fr-ok
  "workflow.draftCard.preparedBy": "· préparé par {via} pour {by},", // lang: fr-ok
  "workflow.draftCard.nothingDecided":
    "Rien n'est encore décidé : reprenez le brouillon dans le formulaire ci-dessous et décidez-y, ou abandonnez-le.", // lang: fr-ok
  "workflow.draftCard.take": "Reprendre", // lang: fr-ok
  "workflow.draftCard.discard": "Abandonner", // lang: fr-ok
  "workflow.files.anApplication": "une application", // lang: fr-ok
  "workflow.files.aPerson": "une personne", // lang: fr-ok
  "workflow.files.refused": "demande refusée", // lang: fr-ok
  "workflow.files.none": "aucun fichier joint à ce dossier pour l'instant.", // lang: fr-ok
  "workflow.files.handedBy": "joint par {who}", // lang: fr-ok
  "workflow.files.revision": "révision {version}", // lang: fr-ok
  "workflow.files.send": "Envoyer les fichiers", // lang: fr-ok
  "workflow.files.cancel": "Annuler", // lang: fr-ok
  "workflow.files.add": "Ajouter des fichiers", // lang: fr-ok
  "workflow.nextStep.label": "Prochaine étape", // lang: fr-ok
  "workflow.nextStep.due": " Échéance : {when}.", // lang: fr-ok
  "workflow.assignee.userThenGroup":
    "{user}, puis le groupe {group} une fois le SLA dépassé", // lang: fr-ok
  "workflow.assignee.group": "le groupe {group}", // lang: fr-ok
  "workflow.assignee.assignedTo": "Attribué à", // lang: fr-ok
  "workflow.assignee.reassigned": " (réattribué)", // lang: fr-ok
  "workflow.assignee.searchPlaceholder": "Rechercher par e-mail", // lang: fr-ok
  "workflow.assignee.person": "Personne", // lang: fr-ok
  "workflow.assignee.groupLabel": "Groupe", // lang: fr-ok
  "workflow.assignee.both":
    "Avec les deux, la personne est sollicitée d'abord et le groupe peut répondre une fois le SLA dépassé.", // lang: fr-ok
  "workflow.assignee.reassign": "Réattribuer", // lang: fr-ok
  "workflow.assignee.why": "Pourquoi (conservé dans le journal d'audit)", // lang: fr-ok
  "workflow.assignee.choose": "choisissez une personne, un groupe, ou les deux", // lang: fr-ok
  "workflow.runOutcome.maxTurns": "arrêtée à sa limite d'appels d'outils", // lang: fr-ok
  "workflow.runOutcome.maxMinutes": "arrêtée à sa limite de temps", // lang: fr-ok
  "workflow.runOutcome.limit": "arrêtée à une limite", // lang: fr-ok
  "workflow.runOutcome.budget": "arrêtée : budget épuisé", // lang: fr-ok
  "workflow.runOutcome.tests": "tests en échec", // lang: fr-ok
  "workflow.runOutcome.lint": "lint en échec", // lang: fr-ok
  "workflow.runOutcome.typecheck": "vérification des types en échec", // lang: fr-ok
  "workflow.runOutcome.ci": "CI en échec", // lang: fr-ok
  "workflow.runOutcome.scope": "a écrit hors de ses chemins autorisés", // lang: fr-ok
  "workflow.runOutcome.invalidResult": "n'a renvoyé aucun résultat valide", // lang: fr-ok
  "workflow.runOutcome.agentError": "l'agent a échoué", // lang: fr-ok
  "workflow.runOutcome.question": "a sollicité une personne", // lang: fr-ok
  "workflow.runOutcome.configuration": "configuration refusée", // lang: fr-ok
  "workflow.runOutcome.done": "terminée", // lang: fr-ok
  "workflow.runOutcome.failed": "échouée", // lang: fr-ok
  "workflow.runOutcome.running": "en cours", // lang: fr-ok
  "workflow.scope.label": "Dépôts", // lang: fr-ok
  "workflow.scope.all": "Les {count} dépôts", // lang: fr-ok
  "workflow.changeSet.title": "Ensemble de changements", // lang: fr-ok
  "workflow.changeSet.open": "Demande de fusion de {workspace} ({ref}), s'ouvre dans un nouvel onglet", // lang: fr-ok
  "workflow.changeSet.state.open": "ouverte", // lang: fr-ok
  "workflow.changeSet.state.merged": "fusionnée", // lang: fr-ok
  "workflow.changeSet.state.closed": "fermée", // lang: fr-ok
  "workflow.changeSet.partial.title": "Fusion partielle", // lang: fr-ok
  "workflow.changeSet.partial.body": // lang: fr-ok
    "Certaines demandes de fusion sont fusionnées, d'autres pas encore. Ce qui est fusionné le reste ; le reste doit encore être fusionné ou fermé.", // lang: fr-ok
  "workflow.action.refused": "refusé", // lang: fr-ok
  "workflow.action.approve": "Approuver", // lang: fr-ok
  "workflow.action.approveForLater": "Approuver, envoyer à cette date", // lang: fr-ok
  "workflow.action.sendAt": "Envoyer le (facultatif)", // lang: fr-ok
  "workflow.action.sendAtHelp": "À votre heure ({zone}). Sans date, l'envoi part dès l'approbation.", // lang: fr-ok
  "workflow.action.askedFor": "à envoyer le {date}", // lang: fr-ok
  "workflow.action.leavesOn": "Approuvée. L'envoi part le {date}.", // lang: fr-ok
  "workflow.action.leavesNote": "Rien n'est encore envoyé. D'ici là, un approbateur peut l'arrêter, et arrêter le ticket l'arrête aussi.", // lang: fr-ok
  "workflow.action.leavesSoon": "La date est venue : l'envoi part dans la minute, ou à la reprise du ticket en pause.", // lang: fr-ok
  "workflow.action.reasonToStop": "Raison de ne pas l'envoyer", // lang: fr-ok
  "workflow.action.doNotSend": "Ne pas envoyer", // lang: fr-ok
  "workflow.action.reasonToReject": "Motif du refus", // lang: fr-ok
  "workflow.action.reject": "Refuser", // lang: fr-ok
  "workflow.action.stepUp":
    "Approuver demande une connexion récente (dans les {minutes} dernières minutes).", // lang: fr-ok
  "workflow.action.cannotDecide":
    "La personne qui l'a proposée, ou qui possède l'agent qui l'a fait, ne peut pas décider.", // lang: fr-ok
  "workflow.action.calledAsApprover": "Si vous approuvez, l'envoi part de votre propre compte sur {services}.", // lang: fr-ok
  "workflow.action.accountToConnect": "Rien n'est décidé : votre compte {service} n'est pas connecté.", // lang: fr-ok
  "workflow.action.connectAccount": "Le connecter, puis approuver", // lang: fr-ok
  "workflow.action.accountConnected": "Votre compte {service} est connecté. Vous pouvez approuver.", // lang: fr-ok
  "workflow.action.agentReadsReason": "L'agent qui a proposé cet appel lit votre raison, et peut proposer à nouveau.", // lang: fr-ok
  "workflow.action.approveWithChanges": "Approuver avec des modifications", // lang: fr-ok
  "workflow.action.changedArguments": "Les arguments de l'appel, tels qu'ils partiront", // lang: fr-ok
  "workflow.action.secondPerson": "Votre approbation compte une fois : une autre personne doit confirmer l'appel modifié avant qu'il ne s'exécute.", // lang: fr-ok
  "workflow.action.approveChanged": "Approuver l'appel modifié", // lang: fr-ok
  "workflow.action.cancelChanges": "Garder l'appel tel que proposé", // lang: fr-ok
  "workflow.action.oneApprovalNoChange": "Cet appel demande une seule approbation, donc personne ne confirmerait une modification : pour le corriger, rejetez-le avec un message ; l'agent le lit et propose à nouveau.", // lang: fr-ok
  "workflow.inDoubt.title":
    "Incertain : cette écriture a été envoyée, et personne ne sait si elle a été faite", // lang: fr-ok
  "workflow.inDoubt.explain":
    "Une instance de l'avant-poste a pris l'écriture et sa réponse n'est jamais revenue. Tranibor ne la renvoie pas et n'a rien annulé : les effets déjà faits le restent, ceux d'après n'ont pas été exécutés.", // lang: fr-ok
  "workflow.inDoubt.explainAwaited":
    "C'est parti, et rien n'a confirmé que c'était fait. Tranibor ne le renvoie pas et n'a rien défait : les effets déjà faits le restent, les suivants n'ont pas été joués. Une preuve qui arrive plus tard tranche.", // lang: fr-ok
  "workflow.inDoubt.explainServer":
    "Le serveur a répondu qu'il ne peut pas dire s'il l'a fait. Tranibor ne le renvoie pas et n'a rien défait : les effets déjà faits le restent, les suivants n'ont pas été joués.", // lang: fr-ok
  "workflow.inDoubt.nextElsewhere":
    "Vérifiez là où c'était envoyé si c'est fait, puis enregistrez ci-dessous ce que vous avez trouvé. Fait, l'action reprend après cet effet ; pas fait, elle échoue et défait ce qu'elle avait fait avant. D'ici là elle reste incertaine, et un travail qui l'attend patiente.", // lang: fr-ok
  "workflow.inDoubt.where":
    "à l'avant-poste {outpost}, point d'accès {endpoint}", // lang: fr-ok
  "workflow.inDoubt.taken": "prise {when} par l'instance {instance}", // lang: fr-ok
  "workflow.inDoubt.unknownTime": "à une heure inconnue", // lang: fr-ok
  "workflow.inDoubt.arguments": "arguments {sha}", // lang: fr-ok
  "workflow.inDoubt.whatToDo": "Que faire.", // lang: fr-ok
  "workflow.inDoubt.next":
    "Vérifiez dans le système derrière l'avant-poste si l'écriture a été faite, puis consignez ci-dessous ce que vous avez constaté. Faite, l'action reprend après elle ; non faite, elle échoue et annule ce qu'elle avait fait avant. D'ici là, elle reste incertaine, et un dossier qui l'attend attend.", // lang: fr-ok
  "workflow.status.pendingApproval": "en attente d'approbation", // lang: fr-ok
  "workflow.status.approved": "approuvée", // lang: fr-ok
  "workflow.status.running": "en cours", // lang: fr-ok
  "workflow.status.awaitingEvidence": "en attente de preuves", // lang: fr-ok
  "workflow.status.succeeded": "réussie", // lang: fr-ok
  "workflow.status.rejected": "refusée", // lang: fr-ok
  "workflow.status.failed": "échouée", // lang: fr-ok
  "workflow.status.inDoubt": "incertaine", // lang: fr-ok
  "workflow.status.done": "faite", // lang: fr-ok
  "workflow.status.started": "démarrée", // lang: fr-ok
  "workflow.status.compensated": "compensée", // lang: fr-ok
  "workflow.status.compensationFailed": "compensation échouée", // lang: fr-ok
  "workflow.status.leftAsIs": "laissée telle quelle", // lang: fr-ok
  "workflow.status.byAgent": "l'agent {agent}", // lang: fr-ok
  "workflow.status.byJob": "l'étape de traitement {job}", // lang: fr-ok
  "workflow.settle.refused": "refusé", // lang: fr-ok
  "workflow.settle.question":
    "Qu'avez-vous constaté dans le système visé par l'écriture ?", // lang: fr-ok
  "workflow.settle.made": "L'écriture a été faite.", // lang: fr-ok
  "workflow.settle.madeText":
    "L'effet est enregistré comme fait et l'action reprend : les effets suivants s'exécutent.", // lang: fr-ok
  "workflow.settle.notMade": "L'écriture n'a pas été faite.", // lang: fr-ok
  "workflow.settle.notMadeText":
    "L'action échoue, et ce qu'elle avait fait avant est annulé.", // lang: fr-ok
  "workflow.settle.note": "Ce que vous avez vérifié, et où (obligatoire)", // lang: fr-ok
  "workflow.settle.result":
    "Ce que l'écriture a renvoyé, tel que vous l'avez lu (facultatif) : les effets suivants peuvent le citer", // lang: fr-ok
  "workflow.settle.record": "Consigner mon constat", // lang: fr-ok
  "workflow.settle.stepUp":
    "Demande une connexion récente (dans les {minutes} dernières minutes), comme pour approuver.", // lang: fr-ok
  "workflow.settle.cannotSettle":
    "La personne qui a proposé l'action, ou qui possède l'agent qui l'a fait, ne peut pas la trancher.", // lang: fr-ok
  "workflow.settle.recordedMade": "Enregistrée comme faite", // lang: fr-ok
  "workflow.settle.recordedNotMade": "Enregistrée comme non faite", // lang: fr-ok
  "workflow.settle.by": " par {by}", // lang: fr-ok
  "workflow.settle.effect": " — effet {position}", // lang: fr-ok
  "workflow.settle.resultStated": "Résultat déclaré :", // lang: fr-ok
  "workflow.procedure.howTo": "Comment configurer", // lang: fr-ok
  "workflow.procedure.versionReviewed":
    "version {version} · revue le {reviewed}", // lang: fr-ok
  "workflow.procedure.readOnSite": "Lire sur le site de documentation", // lang: fr-ok
  "workflow.procedure.close": "Fermer", // lang: fr-ok
  "workflow.procedure.values": "Valeurs pour cette plateforme", // lang: fr-ok
  "workflow.procedure.fields": "Ce qui va dans chaque champ", // lang: fr-ok
  "workflow.procedure.network": "Accès réseau", // lang: fr-ok
  "workflow.procedure.mustReach":
    "La plateforme doit être autorisée à joindre :", // lang: fr-ok
  "workflow.procedure.fullPage": "Ouvrir la page complète", // lang: fr-ok
  "workflow.procedure.vendorDocs": "Documentation de l'éditeur", // lang: fr-ok
  "workflow.procedure.copyLabel": "Copier {what}", // lang: fr-ok
  "workflow.procedure.copied": "Copié", // lang: fr-ok
  "workflow.procedure.copy": "Copier", // lang: fr-ok
  "workflow.stepPanel.kindAgent": "agent", // lang: fr-ok
  "workflow.stepPanel.kindHuman": "personne", // lang: fr-ok
  "workflow.stepPanel.kindPlatform": "plateforme", // lang: fr-ok
  "workflow.stepPanel.kindTrain": "train de livraison", // lang: fr-ok
  "workflow.stepPanel.kindDecision": "décision", // lang: fr-ok
  "workflow.stepPanel.close": "Fermer le panneau", // lang: fr-ok
  "workflow.stepPanel.whatItDoes": "Ce que fait cette étape", // lang: fr-ok
  "workflow.stepPanel.transition": "Transition", // lang: fr-ok
  "workflow.stepPanel.produces": "Produit {outputs}", // lang: fr-ok
  "workflow.stepPanel.platformOnIt":
    "La plateforme s'en charge : cette étape n'a pas d'exécution d'agent propre.", // lang: fr-ok
  "workflow.stepPanel.doneByPlatform":
    "Faite par la plateforme, sans exécution d'agent.", // lang: fr-ok
  "workflow.stepPanel.notReached": "Pas encore atteinte.", // lang: fr-ok
  "workflow.stepPanel.attempts": "Tentatives", // lang: fr-ok
  "workflow.stepPanel.attempt": "Tentative {attempt} · {status}", // lang: fr-ok
  "workflow.stepPanel.status": "Statut", // lang: fr-ok
  "workflow.stepPanel.started": "Démarrée", // lang: fr-ok
  "workflow.stepPanel.took": "Durée", // lang: fr-ok
  "workflow.stepPanel.model": "Modèle", // lang: fr-ok
  "workflow.stepPanel.cost": "Coût", // lang: fr-ok
  "workflow.stepPanel.decidedBy": "Décidé par", // lang: fr-ok
  "workflow.stepPanel.due": "Échéance", // lang: fr-ok
  "workflow.stepPanel.tests": "tests", // lang: fr-ok
  "workflow.stepPanel.testsRun": "{run} exécutés, {failed} en échec", // lang: fr-ok
  "workflow.stepPanel.testsNotRun": "{run} exécutés, {failed} en échec, {notRun} impossibles à exécuter ici", // lang: fr-ok
  "workflow.stepPanel.coverage": "couverture", // lang: fr-ok
  "workflow.stepPanel.evidence": "Preuves", // lang: fr-ok
  "workflow.stepPanel.verdict": "Verdict : {verdict}", // lang: fr-ok
  "workflow.stepPanel.agentDid": "Ce que l'agent a fait", // lang: fr-ok
  "workflow.stepPanel.whatItDid": "Ce qu'il a fait", // lang: fr-ok
  "workflow.stepPanel.logLive": "Journal · en direct", // lang: fr-ok
  "workflow.stepPanel.log": "Journal", // lang: fr-ok
  "workflow.stepPanel.openRun": "Ouvrir l'exécution complète →", // lang: fr-ok
  "workflow.stepPanel.agentPlan": "Plan de l'agent", // lang: fr-ok
  "workflow.stepPanel.gates": "Garanties", // lang: fr-ok
  "workflow.stepPanel.noGate": "Aucune garantie évaluée sur cette exécution.", // lang: fr-ok
  "workflow.stepPanel.pending": "En attente", // lang: fr-ok
  "workflow.stepPanel.passed": "Validée", // lang: fr-ok
  "workflow.stepPanel.refused": "Refusé", // lang: fr-ok
  "workflow.stepPanel.access": "Accès", // lang: fr-ok
  "workflow.stepPanel.accessCounts":
    "· {events} événements, {refusals} refusés", // lang: fr-ok
  "workflow.stepPanel.noAccess": "Aucun accès enregistré.", // lang: fr-ok
  "workflow.stepPanel.refusedWhy": "Refusé : {reasons}", // lang: fr-ok
  "workflow.stepPanel.filesChanged": "Fichiers modifiés", // lang: fr-ok
  "workflow.stepPanel.noFile": "Aucun fichier modifié", // lang: fr-ok
  "workflow.stepPanel.outOfScope": "Hors périmètre", // lang: fr-ok
  "workflow.stepPanel.decisionElsewhere":
    "Cette décision se prend en haut de la page, avec ce que l'agent propose.", // lang: fr-ok
  "workflow.stepPanel.goToDecision": "Aller à la décision", // lang: fr-ok
  "workflow.stepPanel.decideHere": "Décider ici", // lang: fr-ok
  "workflow.stepPanel.by": " par {who}", // lang: fr-ok
  "workflow.stepPanel.openAction": "Ouvrir l'action gouvernée →", // lang: fr-ok
  "workflow.map.kindAgent": "agent", // lang: fr-ok
  "workflow.map.kindHuman": "humain", // lang: fr-ok
  "workflow.map.kindPlatform": "plateforme", // lang: fr-ok
  "workflow.map.kindTrain": "train de livraison", // lang: fr-ok
  "workflow.map.kindDecision": "décision", // lang: fr-ok
  "workflow.map.kindWaiting": "attente", // lang: fr-ok
  "workflow.map.kindEnd": "fin", // lang: fr-ok
  "workflow.map.ifRejected": "si refusé", // lang: fr-ok
  "workflow.map.on": "sur {label}", // lang: fr-ok
  "workflow.map.by": "par {actor}", // lang: fr-ok
  "workflow.map.next": "ensuite", // lang: fr-ok
  "workflow.map.onFailureUpTo":
    "en cas d'échec (jusqu'à {bound} nouvelles tentatives)", // lang: fr-ok
  "workflow.map.onFailure": "en cas d'échec", // lang: fr-ok
  "workflow.map.default": "par défaut", // lang: fr-ok
  "workflow.map.terminal": "{kind}, final", // lang: fr-ok
  "workflow.map.noOutgoing": "{head} : aucune transition sortante.", // lang: fr-ok
  "workflow.map.byThe": "par le {via}", // lang: fr-ok
  "workflow.map.gates": "garanties {gates}", // lang: fr-ok
  "workflow.map.describe": "{head} : → {targets}.", // lang: fr-ok
  "workflow.journey.roleTriage": "dimensionne le dossier", // lang: fr-ok
  "workflow.journey.roleSpecify": "rédige la spécification", // lang: fr-ok
  "workflow.journey.rolePlan": "planifie le travail", // lang: fr-ok
  "workflow.journey.roleImplement": "rédige la modification", // lang: fr-ok
  "workflow.journey.roleVerify": "lance les vérifications", // lang: fr-ok
  "workflow.journey.roleReview": "relit la modification", // lang: fr-ok
  "workflow.journey.roleAddressReview": "traite la relecture", // lang: fr-ok
  "workflow.journey.roleReleaseNotes": "rédige les notes de version", // lang: fr-ok
  "workflow.journey.roleFixCi": "répare la CI", // lang: fr-ok
  "workflow.journey.roleVerifyProd": "vérifie la production", // lang: fr-ok
  "workflow.journey.roleResearch": "rassemble les options", // lang: fr-ok
  "workflow.journey.roleArchitect": "rédige la décision", // lang: fr-ok
  "workflow.journey.roleDocument": "rédige le document", // lang: fr-ok
  "workflow.journey.works": "travaille", // lang: fr-ok
  "workflow.journey.deploysTo": "déploie en {env}", // lang: fr-ok
  "workflow.journey.deploys": "déploie", // lang: fr-ok
  "workflow.journey.approves": "approuve → {state}", // lang: fr-ok
  "workflow.journey.decidesWhat": "décide : {what}", // lang: fr-ok
  "workflow.journey.decides": "décide", // lang: fr-ok
  "workflow.journey.opensPr": "ouvre la pull request", // lang: fr-ok
  "workflow.journey.mergesPr": "fusionne la pull request", // lang: fr-ok
  "workflow.journey.deploysWithArgo": "déploie avec Argo CD", // lang: fr-ok
  "workflow.journey.checks": "vérifie {gates}", // lang: fr-ok
  "workflow.journey.movesOn": "avance → {state}", // lang: fr-ok
  "workflow.journey.releaseTrain": "Train de livraison", // lang: fr-ok
  "workflow.journey.platform": "Plateforme", // lang: fr-ok
  "workflow.journey.backTo": "Retour à {state}", // lang: fr-ok
  "workflow.journey.arrives": "Le dossier arrive dans {to}.", // lang: fr-ok
  "workflow.journey.movedBy": "{who} l'a fait passer à {to}.", // lang: fr-ok
  "workflow.journey.moved": "Il est passé à {to}.", // lang: fr-ok
  "workflow.journey.changesRequested":
    "{who} a demandé des modifications : retour à {to}.", // lang: fr-ok
  "workflow.journey.aReviewer": "Un relecteur", // lang: fr-ok
  "workflow.journey.sentBack": "{who} l'a renvoyé à {to}.", // lang: fr-ok
  "workflow.journey.aPerson": "Une personne", // lang: fr-ok
  "workflow.journey.retried":
    "{who} a échoué : retour à {to} pour un nouveau tour.", // lang: fr-ok
  "workflow.journey.theStep": "L'étape", // lang: fr-ok
  "workflow.journey.escalated": "Plus de nouvelles tentatives : {to}.", // lang: fr-ok
  "workflow.journey.went": "Il est allé à {to}.", // lang: fr-ok
  "workflow.journey.resumed": "Une personne a répondu : il reprend dans {to}.", // lang: fr-ok
  "workflow.journeyMap.statusUpcoming": "pas atteinte", // lang: fr-ok
  "workflow.journeyMap.statusRunning": "en cours", // lang: fr-ok
  "workflow.journeyMap.statusWaiting": "en attente d'une personne", // lang: fr-ok
  "workflow.journeyMap.statusDone": "terminée", // lang: fr-ok
  "workflow.journeyMap.statusSentBack": "renvoyée", // lang: fr-ok
  "workflow.journeyMap.statusFailed": "en échec", // lang: fr-ok
  "workflow.journeyMap.journeyOf": "Parcours de {key}", // lang: fr-ok
  "workflow.journeyMap.theWorkItem": "le dossier", // lang: fr-ok
  "workflow.journeyMap.replayTitle": "Rejouer ce dossier", // lang: fr-ok
  "workflow.journeyMap.replaySummary":
    "Sa vie rejouée, événement par événement", // lang: fr-ok
  "workflow.journeyMap.legendAgent": "Agent", // lang: fr-ok
  "workflow.journeyMap.legendHuman": "Personne", // lang: fr-ok
  "workflow.journeyMap.legendPlatform": "Plateforme", // lang: fr-ok
  "workflow.journeyMap.legendTrain": "Train de livraison", // lang: fr-ok
  "workflow.journeyMap.legendDecision": "Décision", // lang: fr-ok
  "workflow.journeyMap.diagram": "Diagramme du workflow", // lang: fr-ok
  "workflow.journeyMap.whoCarries": "Qui porte chaque étape", // lang: fr-ok
  "workflow.journeyMap.sentBackOrDetour": "renvoi, ou détour", // lang: fr-ok
  "workflow.journeyMap.nowIn": "Actuellement dans", // lang: fr-ok
  "workflow.journeyMap.awaited": "{who} attendu", // lang: fr-ok
  "workflow.journeyMap.working": "{who} au travail", // lang: fr-ok
  "workflow.journeyMap.spent": "· {cost} dépensés par les agents", // lang: fr-ok
  "workflow.journeyMap.replayJourney": "Rejouer le parcours", // lang: fr-ok
  "workflow.journeyMap.pauseReplay": "Mettre la relecture en pause", // lang: fr-ok
  "workflow.journeyMap.pause": "Pause", // lang: fr-ok
  "workflow.journeyMap.playReplay": "Lancer la relecture", // lang: fr-ok
  "workflow.journeyMap.replay": "Rejouer", // lang: fr-ok
  "workflow.journeyMap.play": "Lire", // lang: fr-ok
  "workflow.journeyMap.restartReplay": "Recommencer la relecture", // lang: fr-ok
  "workflow.journeyMap.restart": "recommencer", // lang: fr-ok
  "workflow.journeyMap.speed": "Vitesse", // lang: fr-ok
  "workflow.journeyMap.liveFollow": "En direct : suivre le dossier", // lang: fr-ok
  "workflow.journeyMap.live": "En direct", // lang: fr-ok
  "workflow.journeyMap.moment": "Moment du parcours", // lang: fr-ok
  "workflow.journeyMap.liveStory":
    "En direct : la carte suit le dossier. Rejouer retrace sa vie, événement par événement.", // lang: fr-ok
  "workflow.journeyMap.legend": "Légende", // lang: fr-ok
  "workflow.journeyMap.now": "maintenant · {state}", // lang: fr-ok
  "workflow.journeyMap.open": "{count} ouverts · {state}", // lang: fr-ok
  "workflow.journeyMap.workItemIn": "Entrée du dossier", // lang: fr-ok
  "workflow.journeyMap.endOfPath": "La fin du chemin", // lang: fr-ok
  "workflow.checks.tests": "Tests",
  "workflow.checks.lint": "Lint",
  "workflow.checks.typecheck": "Typage", // lang: fr-ok
  "workflow.journeyMap.approvedTick": "✓ approuvé", // lang: fr-ok
  "workflow.journeyMap.testsFail": "✗ {failures} tests sur {run} échouent", // lang: fr-ok
  "workflow.journeyMap.testsPass": "✓ {run} tests réussis", // lang: fr-ok
  "workflow.journeyMap.testsPartial": "◐ {run} exécutés, {notRun} impossibles à exécuter ici", // lang: fr-ok
  "workflow.journeyMap.approvedPartial": "✓ approuvé, {notRun} tests non exécutés ici", // lang: fr-ok
  "workflow.journeyMap.unrunWaitingCi": "◐ {notRun} tests non exécutés ici, en attente de la CI", // lang: fr-ok
  "workflow.journeyMap.unrunCiGreen": "✓ CI verte, {notRun} tests non exécutés ici", // lang: fr-ok
  "workflow.journeyMap.unrunCiRed": "✗ CI rouge, {notRun} tests non exécutés ici", // lang: fr-ok
  "workflow.journeyMap.due": "échéance {when}", // lang: fr-ok
  "workflow.journeyMap.statusBy": "{status} par {who}", // lang: fr-ok
  "workflow.journeyMap.approvedBy": "approuvé par {who}", // lang: fr-ok
  "workflow.journeyMap.waitsFor": "attend : {gates}", // lang: fr-ok
  "workflow.journeyMap.approvedInRound": "approuvé au tour {round}", // lang: fr-ok
  "workflow.journeyMap.passedInRound": "validé au tour {round}", // lang: fr-ok
  "workflow.journeyMap.round": "tour {round}", // lang: fr-ok
  "workflow.journeyMap.roundOf": "tour {round} sur {max}", // lang: fr-ok
  "workflow.journeyMap.roundPast":
    "tour {round} ({max} par passage, repris par une personne)", // lang: fr-ok
  "workflow.journeyMap.attemptsOne": "{count} tentative", // lang: fr-ok
  "workflow.journeyMap.attemptsMany": "{count} tentatives", // lang: fr-ok
  "workflow.journeyMap.whenWrong": "En cas de problème :", // lang: fr-ok
  "workflow.journeyMap.hereNow": " — ici maintenant", // lang: fr-ok
  "workflow.journeyMap.wentThrough": " — déjà passé", // lang: fr-ok
  "workflow.journeyMap.stages": "Étapes du parcours", // lang: fr-ok
  "workflow.journeyMap.phaseDone": " (terminée)", // lang: fr-ok
  "workflow.journeyMap.phaseCurrent": " (en cours)", // lang: fr-ok
  "workflow.journeyMap.clickStage": "Cliquez sur une étape pour vous y rendre", // lang: fr-ok
  "workflow.mapView.within": ", sous {hours} h", // lang: fr-ok
  "workflow.mapView.terminal": "État final", // lang: fr-ok
  "workflow.mapView.produces": "Produit {outputs}", // lang: fr-ok
  "workflow.mapView.onlyIf": "Seulement si {gates}", // lang: fr-ok
  "workflow.mapView.gatesHold": "{count} garanties tiennent", // lang: fr-ok
  "workflow.mapView.timesOut": "Expire après {hours} h", // lang: fr-ok
  "workflow.mapView.ifRejected": "Si refusé → {state}", // lang: fr-ok
  "workflow.mapView.also": "Aussi → {state}", // lang: fr-ok
  "workflow.mapView.together": "En même temps → {state}", // lang: fr-ok
  "workflow.mapView.byActor": " (par {actor})", // lang: fr-ok
  "workflow.mapView.reachedFrom": "Atteint depuis {from}", // lang: fr-ok
  "workflow.mapView.byTrain": "par le train de livraison", // lang: fr-ok
  "workflow.mapView.gatesOne": "{count} garantie", // lang: fr-ok
  "workflow.mapView.gatesMany": "{count} garanties", // lang: fr-ok
  "workflow.mapView.opensPr": "ouvre la PR", // lang: fr-ok
  "workflow.mapView.mergesPr": "fusionne la PR", // lang: fr-ok
  "workflow.mapView.transition": "Transition {id} : de {from} à {to}", // lang: fr-ok
  "workflow.mapView.keyboard":
    "Tab atteint les états et les flèches ; les flèches du clavier parcourent le workflow ; Entrée en ouvre un.", // lang: fr-ok
  "workflow.mapView.label": "Carte du workflow", // lang: fr-ok
  "workflow.mapView.nominalPath": "Chemin nominal", // lang: fr-ok
  "workflow.mapView.offPath": "Hors du chemin principal", // lang: fr-ok
  "workflow.mapView.whoMoves": "Qui fait avancer le dossier", // lang: fr-ok
  "workflow.mapView.fromAnyState": "Depuis tout état d'agent", // lang: fr-ok
  "workflow.mapView.fromStates": " (depuis {states})", // lang: fr-ok
  "workflow.mapView.fromAnyStep": "Depuis toute étape d'agent → {state}", // lang: fr-ok
  "workflow.mapView.showAll":
    "Afficher chaque nouvelle tentative, refus et escalade ({count}) — ou survolez un état pour voir les siens", // lang: fr-ok
  "workflow.flow.failed": "Échec : {reason}", // lang: fr-ok
  "workflow.flow.waiting": "En attente : {what}", // lang: fr-ok
  "workflow.flow.stationOne": "{station}, {kind}, {count} dossier", // lang: fr-ok
  "workflow.flow.stationMany": "{station}, {kind}, {count} dossiers", // lang: fr-ok
  "workflow.flow.today": "{count} aujourd'hui", // lang: fr-ok
  "workflow.flow.more": "+{count} de plus", // lang: fr-ok
  "workflow.flowScreen.reading": "Lecture du workflow.", // lang: fr-ok
  "workflow.flowScreen.noStates": "Ce workflow n'a aucun état à dessiner.", // lang: fr-ok
  "workflow.flowScreen.wallMode": "Mode mur", // lang: fr-ok
  "workflow.flowScreen.tickets": "{station}, dossiers", // lang: fr-ok
  "workflow.flowScreen.itemsOne": "{count} dossier", // lang: fr-ok
  "workflow.flowScreen.itemsMany": "{count} dossiers", // lang: fr-ok
  "workflow.flowScreen.clear": "Effacer le filtre de station", // lang: fr-ok
  "workflow.flowScreen.nothing": "Rien ici pour l'instant.", // lang: fr-ok
  "workflow.flowScreen.leaveWall": "Quitter le mode mur", // lang: fr-ok
  "workflow.request.title": "La demande", // lang: fr-ok
  "workflow.request.titleOnly":
    "La demande a été déposée avec un titre seulement.", // lang: fr-ok
  "workflow.request.fields": "Champs de la demande", // lang: fr-ok
  "workflow.request.yes": "Oui", // lang: fr-ok
  "workflow.request.no": "Non", // lang: fr-ok
  "workflow.request.trackerKnows": "Ce que sait l'outil de suivi", // lang: fr-ok
  "workflow.request.tracker": "Outil de suivi", // lang: fr-ok
  "workflow.request.filedBy": "Déposée par", // lang: fr-ok
  "workflow.request.createdBy": " (créée par {who})", // lang: fr-ok
  "workflow.request.labels": "Étiquettes", // lang: fr-ok
  "workflow.request.showAll": "Tout afficher", // lang: fr-ok
  "workflow.request.showLess": "Afficher moins", // lang: fr-ok
  "workflow.journeyMap.path": "Le chemin du dossier", // lang: fr-ok
  "workflow.calibration.readWhat": "le calibrage", // lang: fr-ok
  "workflow.journeyMap.model": "modèle {model}", // lang: fr-ok
  "workflow.journeyMap.effortFact": "effort {effort}", // lang: fr-ok
  "workflow.journeyMap.within": "sous {hours} h", // lang: fr-ok
  "workflow.journeyMap.decides": "décide {what}", // lang: fr-ok
  "workflow.actor.effort": ", effort de raisonnement {effort}", // lang: fr-ok
  "workflow.responsible.title": "Responsable", // lang: fr-ok
  "workflow.responsible.nobody": "Personne", // lang: fr-ok
  "workflow.responsible.heldBy": "{name}", // lang: fr-ok
  "workflow.responsible.offeredTo": "{name} (proposé, pas encore accepté)", // lang: fr-ok
  "workflow.responsible.inAdvance": "{name} (accepté automatiquement, par son accord du {when})", // lang: fr-ok
  "workflow.responsible.byToken": "{name} (accepté par son assistant ou un jeton d'API)", // lang: fr-ok
  "workflow.responsible.acceptMyself": "L'accepter moi-même", // lang: fr-ok
  "workflow.responsible.byDefault": "{name} (par défaut, pas encore accepté)", // lang: fr-ok
  "workflow.responsible.cannotHold": "{name}, qui ne peut plus le porter", // lang: fr-ok
  "workflow.responsible.takeCharge": "Prendre en charge", // lang: fr-ok
  "workflow.responsible.accept": "Accepter", // lang: fr-ok
  "workflow.responsible.refuse": "Refuser", // lang: fr-ok
  "workflow.responsible.refuseQuestion": "Refuser ce travail ? Il revient au responsable technique du projet.", // lang: fr-ok
  "workflow.responsible.refuseConfirm": "Refuser", // lang: fr-ok
  "workflow.responsible.release": "Lâcher", // lang: fr-ok
  "workflow.responsible.releaseQuestion": "Lâcher ce travail ? Il revient au responsable technique du projet.", // lang: fr-ok
  "workflow.responsible.releaseConfirm": "Lâcher", // lang: fr-ok
  "workflow.responsible.handOver": "Passer la main", // lang: fr-ok
  "workflow.responsible.assign": "Attribuer", // lang: fr-ok
  "workflow.responsible.handOverQuestion": "Proposer ce travail à un membre de l'organisation : il le porte une fois qu'il l'a accepté.", // lang: fr-ok
  "workflow.responsible.handOverTo": "E-mail du membre", // lang: fr-ok
  "workflow.responsible.handOverWhy": "Pourquoi", // lang: fr-ok
  "workflow.responsible.handOverConfirm": "Le proposer", // lang: fr-ok
  "workflow.responsible.reasonOptional": "Pourquoi (facultatif)", // lang: fr-ok
  "workflow.responsible.board.filter": "Les travaux de qui", // lang: fr-ok
  "workflow.responsible.board.mine": "Les miens", // lang: fr-ok
  "workflow.responsible.board.unheld": "À prendre", // lang: fr-ok
  "workflow.responsible.board.all": "Tous", // lang: fr-ok
  "workflow.responsible.board.heldBy": "Porté par {name}", // lang: fr-ok
  "workflow.responsible.board.offeredTo": "Proposé à {name}", // lang: fr-ok
};
