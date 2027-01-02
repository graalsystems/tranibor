// SPDX-License-Identifier: Apache-2.0
// The French Ask catalogue: its accents are the point (ADR 0236, S63-53). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
/** The French message catalogue (S63-53): exactly the keys of `en.ts`, checked by a test. */
import type { Messages } from "./en";
import { project } from "./messages/project.fr";
import { workflow } from "./messages/workflow.fr";
import { agents } from "./messages/agents.fr";
import { admin } from "./messages/admin.fr";
import { assistants } from "./messages/assistants.fr";
import { partsA } from "./messages/partsA.fr";
import { partsB } from "./messages/partsB.fr";
import { shell } from "./messages/shell.fr";
import { lib } from "./messages/lib.fr";
import { home } from "./messages/home.fr";
import { statusbar } from "./messages/statusbar.fr";
import { appsAdmin } from "./messages/appsAdmin.fr";
import { myApps } from "./messages/myApps.fr";
import { appsRollouts } from "./messages/appsRollouts.fr";

export const fr: Messages = {
  "common.close": "Fermer", // lang: fr-ok
  "confirm.failed": "Cela n'a pas abouti. Réessayez dans un instant.", // lang: fr-ok
  "confirm.details": "Détails", // lang: fr-ok
  "common.dismiss": "Ignorer", // lang: fr-ok
  "dataTable.search": "Rechercher", // lang: fr-ok
  "dataTable.selected": "{n} sélectionné(s)", // lang: fr-ok
  "dataTable.confirm": "Confirmer", // lang: fr-ok
  "dataTable.create": "Créer", // lang: fr-ok
  "dataTable.empty": "Rien pour l'instant.", // lang: fr-ok
  "dataTable.selectPage": "Sélectionner toutes les lignes de cette page", // lang: fr-ok
  "dataTable.selectRow": "Sélectionner cette ligne", // lang: fr-ok
  "dataTable.noMatch": "Aucune ligne ne correspond à cette recherche.", // lang: fr-ok
  "dataTable.pages": "Pagination", // lang: fr-ok
  "dataTable.pagesOf": "Pages de {caption}", // lang: fr-ok
  "dataTable.range": "{from}–{to} sur {total}", // lang: fr-ok
  "dataTable.previous": "Précédent", // lang: fr-ok
  "dataTable.next": "Suivant", // lang: fr-ok
  "dataTable.page": "Page {page} sur {pages}", // lang: fr-ok
  "dataTable.bulkDone": "Fait pour {n}.", // lang: fr-ok
  "dataTable.bulkRefused": "{key} : {reason}", // lang: fr-ok
  "dataTable.rangeMore": "{from}–{to} sur {total}+", // lang: fr-ok
  "dataTable.pageMore": "Page {page} sur {pages}+", // lang: fr-ok
  "dataTable.searchLoaded": "(la recherche porte sur les {n} lignes chargées : Suivant en charge d'autres)", // lang: fr-ok
  "common.resize": "Redimensionner le panneau", // lang: fr-ok
  "common.unsavedHint": "Modifications non enregistrées : fermez avec Fermer ou Échap pour les abandonner.", // lang: fr-ok
  "common.skipToContent": "Aller au contenu", // lang: fr-ok
  "common.notifications": "Notifications", // lang: fr-ok
  "ask.stepsRead": "Consulté {n} éléments", // lang: fr-ok
  "ask.stepsReadOne": "Consulté 1 élément", // lang: fr-ok
  "ask.searched": "Recherché : {what}", // lang: fr-ok
  "ask.reachProjects": "{n} projets", // lang: fr-ok
  "ask.reachProjectsOne": "1 projet", // lang: fr-ok
  "ask.reachWorkItems": "{n} tickets", // lang: fr-ok
  "ask.reachWorkItemsOne": "1 ticket", // lang: fr-ok
  "ask.reachBases": "{n} bases de connaissances", // lang: fr-ok
  "ask.reachBasesOne": "1 base de connaissances", // lang: fr-ok
  "ask.reachWebPages": "{n} pages web", // lang: fr-ok
  "ask.reachWebPagesOne": "1 page web", // lang: fr-ok
  "ask.changeWhat": "Ce qui changerait", // lang: fr-ok
  "ask.changeNone": "rien", // lang: fr-ok
  "ask.changeYes": "oui", // lang: fr-ok
  "ask.changeNo": "non", // lang: fr-ok
  "ask.title": "Demander", // lang: fr-ok
  "ask.placeholder": "Demandez…", // lang: fr-ok
  "ask.send": "Envoyer", // lang: fr-ok
  "ask.effort": "Effort de raisonnement", // lang: fr-ok
  "ask.effortAgents": "Par défaut", // lang: fr-ok
  "ask.model": "Modèle", // lang: fr-ok
  "ask.mode": "Mode", // lang: fr-ok
  "ask.modeChip": "Mode : {name}", // lang: fr-ok
  "ask.mode.fast": "Rapide", // lang: fr-ok
  "ask.mode.balanced": "Équilibré", // lang: fr-ok
  "ask.mode.thorough": "Approfondi", // lang: fr-ok
  "ask.mode.custom": "Personnalisé", // lang: fr-ok
  "ask.modeHint.fast": "Un choix plus léger : des réponses plus vives et moins chères, avec moins de soin.", // lang: fr-ok
  "ask.modeHint.balanced": "Ce que l'assistant utilise de lui-même.", // lang: fr-ok
  "ask.modeHint.thorough": "Le plus capable, avec plus de soin : plus lent, et plus cher.", // lang: fr-ok
  "ask.modePrecise": "Choisir un modèle précis…", // lang: fr-ok
  "ask.modelDefault": "Par défaut", // lang: fr-ok
  "ask.modelDefaultNamed": "Par défaut ({name})", // lang: fr-ok
  "ask.modelDefaultHint": "Ce que l'assistant utilise si vous ne choisissez pas.", // lang: fr-ok
  "ask.modelProfile.fast": "Rapide et léger : des réponses vives, le coût le plus bas.", // lang: fr-ok
  "ask.modelProfile.balanced": "Équilibré : de bonnes réponses à un coût raisonnable.", // lang: fr-ok
  "ask.modelProfile.most_capable": "Le plus capable : les questions les plus difficiles, plus lent et plus cher.", // lang: fr-ok
  "ask.modelChangeCost": "En changer maintenant peut faire relire toute la discussion : la prochaine réponse coûte alors plus cher.", // lang: fr-ok
  "ask.modelRefused": "Celui-ci ne peut pas servir dans cette discussion : choisissez-en un autre, ou celui par défaut.", // lang: fr-ok
  "effort.auto": "Auto", // lang: fr-ok
  "effort.low": "Faible", // lang: fr-ok
  "effort.medium": "Moyen", // lang: fr-ok
  "effort.high": "Élevé", // lang: fr-ok
  "effort.max": "Max", // lang: fr-ok
  "effort.autoHint": "L'assistant décide du temps de réflexion.", // lang: fr-ok
  "effort.lowHint": "Des réponses rapides, le moins de réflexion.", // lang: fr-ok
  "effort.mediumHint": "Un équilibre entre vitesse et soin.", // lang: fr-ok
  "effort.highHint": "Plus de réflexion : plus lent et plus cher.", // lang: fr-ok
  "effort.maxHint": "Le maximum possible : le plus lent et le plus cher.", // lang: fr-ok
  "ask.newDiscussion": "Nouvelle discussion", // lang: fr-ok
  "ask.thinking": "Réflexion en cours…", // lang: fr-ok
  "ask.empty":
    "Posez une question sur votre travail. Les réponses citent leurs sources.", // lang: fr-ok
  "ask.openFullPage": "Ouvrir en pleine page", // lang: fr-ok
  "ask.you": "Vous", // lang: fr-ok
  "ask.assistant": "Assistant", // lang: fr-ok
  "ask.composerLabel": "Message", // lang: fr-ok
  "ask.hint": "Entrée pour envoyer, Maj+Entrée pour passer à la ligne.", // lang: fr-ok
  "ask.assist.count": "Résultats : {n}", // lang: fr-ok
  "ask.mention.list": "Objets à nommer", // lang: fr-ok
  "ask.mention.type": "Tapez un nom pour trouver quoi mentionner.", // lang: fr-ok
  "ask.mention.failed": "La recherche a échoué. Continuez à écrire pour réessayer.", // lang: fr-ok
  "ask.slash.failed": "Les compétences n'ont pas pu être lues. Les gestes restent disponibles.", // lang: fr-ok
  "ask.mention.full": "Un message nomme dix objets au plus.", // lang: fr-ok
  "ask.error.mention_unreadable": "Un des objets nommés avec @ n'est plus lisible. Retirez-le du message et renvoyez-le.", // lang: fr-ok
  "ask.error.usage_confirm": "Votre organisation vous demande de confirmer cet usage avant que l'assistant lise le message.", // lang: fr-ok
  "ask.error.usage_stopped": "Votre organisation n'autorise pas cet usage de l'assistant. Rien n'a été envoyé.", // lang: fr-ok
  "ask.usage.notice": "De votre organisation : {says}", // lang: fr-ok
  "ask.usage.stopped": "Votre organisation n'autorise pas cet usage. {says} Rien n'a été envoyé : votre message est revenu dans la zone de saisie.", // lang: fr-ok
  "ask.usage.title": "Vérifiez ce message avant l'envoi", // lang: fr-ok
  "ask.usage.why": "Pourquoi l'envoyer ? (facultatif)", // lang: fr-ok
  "ask.usage.reason.for_work": "C'est pour mon travail", // lang: fr-ok
  "ask.usage.reason.agreed": "C'est convenu", // lang: fr-ok
  "ask.usage.reason.one_time": "Juste cette fois", // lang: fr-ok
  "ask.usage.goOn": "Envoyer quand même", // lang: fr-ok
  "ask.usage.takeBack": "Modifier mon message", // lang: fr-ok
  "ask.usage.private": "L'assistant ne l'a pas encore lu. Si vous l'envoyez, votre nom n'est pas gardé avec ce choix.", // lang: fr-ok
  "ask.slash.group": "Gestes", // lang: fr-ok
  "ask.slash.research": "recherche", // lang: fr-ok
  "ask.slash.research.text": "Activer l'option Recherche", // lang: fr-ok
  "ask.slash.ticket": "ticket", // lang: fr-ok
  "ask.slash.ticket.text": "Crée un ticket : ", // lang: fr-ok
  "ask.slash.document": "document", // lang: fr-ok
  "ask.slash.document.text": "Rédige un document sur ", // lang: fr-ok
  "ask.slash.summary": "résumé", // lang: fr-ok
  "ask.slash.summary.text": "Résume ", // lang: fr-ok
  "ask.slash.blocked": "bloqué", // lang: fr-ok
  "ask.slash.blocked.text": "Qu'est-ce qui est bloqué, et pourquoi ?", // lang: fr-ok
  "ask.slash.waiting": "attente", // lang: fr-ok
  "ask.slash.waiting.text": "Qu'est-ce qui m'attend ?", // lang: fr-ok
  "ask.slash.explain": "expliquer", // lang: fr-ok
  "ask.slash.explain.text": "Explique @", // lang: fr-ok
  "ask.slash.changes": "nouveautés", // lang: fr-ok
  "ask.slash.changes.text": "Qu'est-ce qui a changé depuis le ", // lang: fr-ok
  "ask.slash.decision": "décision", // lang: fr-ok
  "ask.slash.decision.text": "Prépare une décision sur @", // lang: fr-ok
  "ask.slash.skill": "compétence", // lang: fr-ok
  "ask.slash.skill.text": "Crée une compétence qui ", // lang: fr-ok
  "ask.mention.all": "Tout", // lang: fr-ok
  "ask.mention.archived": "archivé", // lang: fr-ok
  "ask.mention.dismissed": "écarté", // lang: fr-ok
  "ask.mention.question": "question", // lang: fr-ok
  "ask.mention.capability": "demande de capacité", // lang: fr-ok
  "ask.mention.kinds": "Filtre", // lang: fr-ok
  "ask.mention.more": "Plus : {kind}", // lang: fr-ok
  "ask.mention.opens": "Peut être ouvert", // lang: fr-ok
  "ask.mention.inside": "Dans {name}", // lang: fr-ok
  "ask.mention.back": "Retour", // lang: fr-ok
  "ask.mention.keys": "Entrée nomme · Tab ou → regarde dedans · ← revient · Échap ferme", // lang: fr-ok
  "ask.kind.run": "Exécutions", // lang: fr-ok
  "ask.kind.document": "Documents", // lang: fr-ok
  "ask.kind.group": "Groupes", // lang: fr-ok
  "ask.kind.discussion": "Discussions", // lang: fr-ok
  "ask.kind.automation": "Automatisations", // lang: fr-ok
  "ask.kind.decision": "Décisions", // lang: fr-ok
  "ask.kind.finding": "Constats", // lang: fr-ok
  "ask.kind.plugin": "Plugins", // lang: fr-ok
  "ask.kind.file": "Fichiers", // lang: fr-ok
  "ask.skill.version": "v{n}", // lang: fr-ok
  "ask.slash.label": "Gestes et compétences", // lang: fr-ok
  "ask.slash.mine": "Mes compétences", // lang: fr-ok
  "ask.slash.project": "Compétences des projets", // lang: fr-ok
  "ask.slash.org": "Compétences de l'organisation", // lang: fr-ok
  "ask.slash.more": "Plus", // lang: fr-ok
  "ask.slash.manage": "Gérer mes compétences", // lang: fr-ok
  "ask.slash.ownerMine": "Moi", // lang: fr-ok
  "ask.slash.ownerOrg": "Organisation", // lang: fr-ok
  "ask.slash.none": "Aucune compétence. Une compétence est une façon de faire, écrite une fois et nommée avec /.", // lang: fr-ok
  "ask.slash.create": "En créer une avec Ask", // lang: fr-ok
  "ask.slash.keys": "Écrivez pour chercher · Entrée choisit · Échap ferme", // lang: fr-ok
  "ask.stop": "Arrêter", // lang: fr-ok
  "ask.queue": "Envoyer à la fin de la réponse", // lang: fr-ok
  "ask.queued": "En attente : envoyée à la fin de la réponse", // lang: fr-ok
  "ask.queued.already": "Une question attend déjà.", // lang: fr-ok
  "ask.queued.back": "Non envoyée : elle est revenue dans la zone de saisie.", // lang: fr-ok
  "ask.mayLeave": "Vous pouvez quitter cette page : la réponse continue.", // lang: fr-ok
  "ask.stopped": "Arrêté.", // lang: fr-ok
  "ask.copy": "Copier", // lang: fr-ok
  "ask.copied": "Copié", // lang: fr-ok
  "ask.copyFailed": "Copie impossible : sélectionnez le texte", // lang: fr-ok
  "ask.details": "Détails de cette réponse", // lang: fr-ok
  "ask.detailsModel": "Modèle", // lang: fr-ok
  "ask.detailsCalls": "Appels", // lang: fr-ok
  "ask.detailsTokensIn": "Jetons en entrée", // lang: fr-ok
  "ask.detailsCacheRead": "lus dans le cache", // lang: fr-ok
  "ask.detailsCacheWrite": "écrits dans le cache", // lang: fr-ok
  "ask.detailsUncached": "hors cache", // lang: fr-ok
  "ask.detailsContext": "Contexte au dernier appel", // lang: fr-ok
  "ask.detailsContextNote": "Le total est exact ; sa répartition est estimée.", // lang: fr-ok
  "ask.detailsTokensOut": "Jetons en sortie", // lang: fr-ok
  "ask.detailsTools": "Outils appelés", // lang: fr-ok
  "ask.detailsCost": "Coût", // lang: fr-ok
  "ask.detailsWithoutResult": "Cette tentative a coûté {cost} et n'a rien produit.", // lang: fr-ok
  "ask.detailsPaidBy": "Répondu sur", // lang: fr-ok
  "ask.detailsMyAccount": "votre propre compte IA", // lang: fr-ok
  "ask.detailsDuration": "Durée", // lang: fr-ok
  "ask.detailsSeconds": "{n} s", // lang: fr-ok
  "ask.detailsUnknown": "inconnu", // lang: fr-ok
  "ask.fieldLabel": "Rechercher", // lang: fr-ok
  "ask.fieldPlaceholder": "Rechercher ou demander…", // lang: fr-ok
  "ask.fieldShortcut": "Ctrl K", // lang: fr-ok
  "ask.focusLabel": "À propos de", // lang: fr-ok
  "ask.focusEverything": "Tout", // lang: fr-ok
  "ask.focusThisTicket": "Ce ticket", // lang: fr-ok
  "ask.focusChanged": "Désormais à propos de : {focus}", // lang: fr-ok
  "ask.continuingToday": "Reprise de la discussion d'aujourd'hui", // lang: fr-ok
  "ask.continuingYesterday": "Reprise de la discussion d'hier", // lang: fr-ok
  "ask.continuingEarlier": "Reprise d'une discussion précédente", // lang: fr-ok
  "ask.panelOpenFailed": "La discussion n'a pas pu être ouverte.", // lang: fr-ok
  "ask.panelOpening": "Ouverture…", // lang: fr-ok
  "ask.aboutThisTitle": "Vos discussions à ce sujet", // lang: fr-ok
  "ask.aboutThisNone": "Aucune pour l'instant. Posez une question pour en ouvrir une.", // lang: fr-ok
  "ask.aboutThisLoading": "Chargement…", // lang: fr-ok
  "ask.aboutThisFailed": "La liste n'a pas pu être chargée.", // lang: fr-ok
  "ask.untitled": "Discussion sans titre", // lang: fr-ok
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
  "ask.sourceN": "Source n° {n}", // lang: fr-ok
  "ask.placement.runner": "Tourne sur votre runner, avec votre abonnement Claude. Aucun montant en dollars : rien n'est facturé à votre organisation.", // lang: fr-ok
  "ask.source.whats_waiting": "Ce qui vous attend", // lang: fr-ok
  "ask.source.decisions_waiting": "Décisions qui vous attendent", // lang: fr-ok
  "ask.source.tickets_found": "Tickets trouvés", // lang: fr-ok
  "ask.source.tickets_waiting": "Tickets qui attendent une personne", // lang: fr-ok
  "ask.source.projects": "Vos projets", // lang: fr-ok
  "ask.source.workflows_found": "Workflows trouvés", // lang: fr-ok
  "ask.source.tickets_found_in": "Tickets trouvés dans {project}", // lang: fr-ok
  "ask.source.ticket_found": "Ticket trouvé : {key}", // lang: fr-ok
  "ask.source.no_ticket_found": "Aucun ticket trouvé", // lang: fr-ok
  "ask.source.no_ticket_found_in": "Aucun ticket trouvé dans {project}", // lang: fr-ok
  "ask.source.tickets_waiting_in": "Tickets de {project} qui attendent une personne", // lang: fr-ok
  "ask.source.workflows_in": "Workflows de {project}", // lang: fr-ok
  "ask.source.workflow_found": "Workflow {workflow} du projet {project}", // lang: fr-ok
  "ask.source.no_workflow_found": "Aucun workflow trouvé", // lang: fr-ok
  "ask.source.project": "Projet {project}", // lang: fr-ok
  "ask.source.workflow_of": "Fonctionnement de {project}", // lang: fr-ok
  "ask.source.changes_since": "Ce qui a changé depuis le {since}", // lang: fr-ok
  "ask.source.changes": "Ce qui a changé", // lang: fr-ok
  "ask.source.code_read": "Fichier {path} de {repository}", // lang: fr-ok
  "ask.source.docs_page": "{title} (documentation de Tranibor {version})", // lang: fr-ok
  "ask.source.product_docs_page": "{title} (documentation de {product})", // lang: fr-ok
  "ask.source.code_searched": "Recherche dans le code de {repository}", // lang: fr-ok
  "ask.source.code_listed": "Fichiers de {repository}", // lang: fr-ok
  "ask.source.run": "Exécution {stage} ({status})", // lang: fr-ok
  "ask.source.run_no_stage": "Exécution ({status})", // lang: fr-ok
  "ask.source.status.queued": "en attente", // lang: fr-ok
  "ask.source.status.running": "en cours", // lang: fr-ok
  "ask.source.status.succeeded": "réussie", // lang: fr-ok
  "ask.source.status.failed": "échouée", // lang: fr-ok
  "ask.source.status.cancelled": "annulée", // lang: fr-ok
  "ask.source.status.timed_out": "expirée", // lang: fr-ok
  "ask.failed": "L'assistant n'a pas pu répondre.", // lang: fr-ok
  "ask.turnFailed": "La réponse n'a pas pu aboutir.", // lang: fr-ok
  "ask.error.budget_exceeded": "L'enveloppe mensuelle de cet assistant est épuisée. Demandez à un administrateur de la relever, ou réessayez le mois prochain.", // lang: fr-ok
  "ask.error.space_spend_refused": "Votre espace ne peut plus dépenser : le plafond mensuel par personne est atteint, ou la politique des espaces de l'organisation ne vous inclut pas. Demandez à un administrateur de l'organisation.", // lang: fr-ok
  "ask.error.budget_exhausted": "L'enveloppe mensuelle de cet assistant est épuisée : la question n'a pas été lancée. Demandez à un administrateur de la relever, ou réessayez le mois prochain.", // lang: fr-ok
  "ask.budget.line": "{spent} dépensés sur {cap} dans cette discussion", // lang: fr-ok
  "ask.budget.lineMonth": "{spent} dépensés sur {cap} dans cette discussion · {monthSpent} sur {monthCap} ce mois-ci", // lang: fr-ok
  "ask.budget.nearConversation": "Cette discussion approche de sa limite : prolongez-la pour continuer.", // lang: fr-ok
  "ask.budget.reduced": "Cet assistant approche de son budget du mois : les réponses viennent maintenant de {model} au lieu de {instead}.", // lang: fr-ok
  "ask.budget.nearMonth": "Votre mois avec cet assistant approche de sa limite : un administrateur peut la relever, sinon elle repart le 1er.", // lang: fr-ok
  "ask.budget.refused.conversation": "Cette discussion a atteint sa limite de dépense : la question n'a pas été lancée. Prolongez-la ci-dessous, puis renvoyez votre question.", // lang: fr-ok
  "ask.budget.extend": "Ajouter {amount} à cette discussion", // lang: fr-ok
  "ask.budget.extendFailed": "La limite n'a pas pu être relevée. Réessayez dans un instant.", // lang: fr-ok
  "ask.budget.refused.person_month": "Vous avez atteint votre limite mensuelle pour cet assistant : la question n'a pas été lancée. Attendez le mois prochain, ou demandez à un administrateur de la relever.", // lang: fr-ok
  "ask.budget.refused.installation_month": "Cet assistant a atteint sa limite mensuelle pour l'organisation : la question n'a pas été lancée. Attendez le mois prochain, ou demandez à un administrateur de la relever.", // lang: fr-ok
  "ask.error.model_error": "L'assistant n'a pas pu terminer cette réponse. Réessayez dans un instant ; si cela continue, prévenez un administrateur.", // lang: fr-ok
  "ask.error.max_turns": "L'assistant s'est arrêté avant d'avoir une réponse : la question demandait trop d'étapes. Posez une question plus précise.", // lang: fr-ok
  "ask.error.output_cut": "L'assistant s'est arrêté : ce qu'il écrivait (un script ou un long texte) était trop long pour une seule réponse, deux fois de suite. Demandez une première version plus courte, puis complétez-la.", // lang: fr-ok
  "ask.error.tool_calls_exceeded": "L'assistant a atteint le nombre de recherches permis pour une question. Posez une question plus précise, ou scindez-la en deux.", // lang: fr-ok
  "ask.error.cancelled": "La réponse a été arrêtée. Renvoyez la question si vous la voulez toujours.", // lang: fr-ok
  "ask.error.no_assistant_available": "Aucun assistant n'est disponible pour vous pour l'instant. Demandez à un administrateur d'en installer ou d'en ouvrir un.", // lang: fr-ok
  "ask.error.assistant_unavailable": "Cet assistant est arrêté ou pas prêt, par exemple parce qu'un administrateur l'a arrêté. Votre discussion est conservée ; voyez avec un administrateur, puis réessayez.", // lang: fr-ok
  "ask.error.turn_limit_reached": "Cette discussion a atteint sa longueur maximale. Ouvrez une nouvelle discussion pour continuer.", // lang: fr-ok
  "ask.error.turn_running": "Une réponse est déjà en cours dans cette discussion. Attendez qu'elle se termine, ou arrêtez-la.", // lang: fr-ok
  "ask.error.turn_on_another_replica": "Cette réponse est en cours d'écriture sur un autre serveur : elle ne peut pas s'afficher en direct. Elle apparaîtra ici dès qu'elle sera terminée.", // lang: fr-ok
  "ask.error.model_not_choosable": "Celui choisi pour répondre dans cette discussion ne peut plus être utilisé. Choisissez-en un autre, ou celui par défaut, puis renvoyez la question.", // lang: fr-ok
  "ask.error.conversation_closed": "Cette discussion est fermée ou a expiré : elle n'accepte plus de messages. Ouvrez une nouvelle discussion pour continuer.", // lang: fr-ok
  "ask.error.nothing_to_replace": "Il ne reste aucun message de vous à relancer ou à modifier dans cette discussion. Envoyez plutôt un nouveau message.", // lang: fr-ok
  "ask.error.model_without_vision": "L'assistant ne peut pas voir les images dans cette discussion. Envoyez le message sans l'image.", // lang: fr-ok
  "ask.error.network_lost": "La connexion a été perdue. Vérifiez votre réseau et renvoyez la question.", // lang: fr-ok
  "ask.error.tool_failed": "Cette recherche a échoué, ou une source n'a pas pu être lue. La réponse peut être incomplète : dites-le si cela compte, ou réessayez.", // lang: fr-ok
  "ask.error.runner_offline": "Votre runner ne répond pas : aucune de vos machines n'a pris cette question. Démarrez le runner sur votre ordinateur, puis renvoyez la question. Rien n'a été conservé.", // lang: fr-ok
  "ask.error.runner_lost": "Votre runner a cessé de répondre pendant qu'il écrivait cette réponse, qui a été abandonnée. Vérifiez que votre ordinateur est allumé et que le runner tourne, puis renvoyez la question.", // lang: fr-ok
  "ask.error.runner_exited": "Le programme de votre runner s'est arrêté avant d'avoir une réponse. Renvoyez la question ; si cela continue, regardez le journal du runner.", // lang: fr-ok
  "ask.error.runner_not_offered": "Cette question n'a pas pu être confiée à votre runner, qui n'est pas prêt à la prendre. Vérifiez le runner dans vos réglages, puis renvoyez la question.", // lang: fr-ok
  "ask.error.runner_unsupported": "Votre runner ne peut pas répondre à cette question : il ne gère pas une fonction de cette discussion. Mettez à jour le runner sur votre ordinateur, puis réessayez.", // lang: fr-ok
  "ask.error.timeout": "La réponse a pris trop de temps et a été arrêtée. Renvoyez la question, ou demandez quelque chose de plus petit.", // lang: fr-ok
  "ask.error.not_ready": "L'assistant n'était pas prêt à répondre. Patientez un instant, puis renvoyez la question.", // lang: fr-ok
  "ask.error.agent_error": "L'assistant a échoué ou n'a rien répondu. Renvoyez la question ; si cela continue, regardez le journal du runner.", // lang: fr-ok
  "ask.error.lease_lost": "Cette réponse a été abandonnée parce que la question avait déjà été close avant son arrivée. Renvoyez la question.", // lang: fr-ok
  "ask.error.subscription_limited": "Votre forfait Claude a atteint sa limite d'usage : il n'y a pas eu de réponse. Attendez la réinitialisation de la limite, puis renvoyez la question. Elle n'a été envoyée nulle part ailleurs.", // lang: fr-ok
  "ask.error.subscription_unauthorized": "Votre abonnement Claude est déconnecté sur votre runner. Reconnectez-vous à Claude sur votre ordinateur avec `tranibor-outpost personal login claude`, puis renvoyez la question.", // lang: fr-ok
  "ask.error.lent_account_limited": "Votre compte Claude a atteint sa limite d'utilisation : il n'y a pas eu de réponse. Attendez la remise à zéro, ou laissez le compte de votre organisation répondre à sa place dans Mon compte, Mes comptes IA, puis renvoyez la question.", // lang: fr-ok
  "ask.error.lent_account_signed_out": "Claude a refusé votre compte : il n'y a pas eu de réponse. Reconnectez-le dans Mon compte, Mes comptes IA, puis renvoyez la question.", // lang: fr-ok
  "ask.error.lent_account_failed": "Votre compte Claude n'a pas terminé cette réponse. Renvoyez la question ; si cela continue, décochez la case d'Ask dans Mon compte, Mes comptes IA : le compte de votre organisation répondra alors.", // lang: fr-ok
  "ask.error.no_access": "Vous n'avez pas accès à cette discussion ni à l'une de ses sources. Demandez à son propriétaire ou à un administrateur.", // lang: fr-ok
  "ask.error.not_found": "Cette discussion est introuvable ou n'est plus disponible. Revenez à vos discussions et démarrez-en une nouvelle.", // lang: fr-ok
  "ask.error.unknown": "Un problème est survenu et la réponse n'a pas pu aboutir. Réessayez ; si cela continue, prévenez un administrateur.", // lang: fr-ok
  "ask.prepareMessage": "Prépare ma réponse pour {key}", // lang: fr-ok
  "ask.decisionDraftKept": "Le brouillon n'a pas pu être écarté.", // lang: fr-ok
  "ask.following": "Une réponse arrive…", // lang: fr-ok
  "ask.connectTitle": "Connectez votre compte {name}", // lang: fr-ok
  "ask.connectBody":
    "{name} n'a pas été lu pour cette réponse : votre propre compte n'y est pas connecté, et rien n'est lu sous une autre identité.", // lang: fr-ok
  "ask.connectAction": "Connecter {name}", // lang: fr-ok
  "ask.stepNotConnected":
    "Lecture de {name} impossible : votre compte n'est pas connecté", // lang: fr-ok
  "ask.step.knowledge_search.doing": "Recherche : {what}", // lang: fr-ok
  "ask.step.knowledge_search.done": "Recherche terminée : {what}", // lang: fr-ok
  "ask.step.knowledge_get.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.knowledge_get.done": "Lu : {what}", // lang: fr-ok
  "ask.step.knowledge_list.doing": "Liste en cours : {what}", // lang: fr-ok
  "ask.step.knowledge_list.done": "Liste établie : {what}", // lang: fr-ok
  "ask.step.web_search.doing": "Recherche sur le web", // lang: fr-ok
  "ask.stepSearchedWith": "Recherche sur le web avec {engine}", // lang: fr-ok
  "ask.step.web_search.done": "Recherche sur le web terminée", // lang: fr-ok
  "ask.step.web_fetch.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.web_fetch.done": "Lu : {what}", // lang: fr-ok
  "ask.step.get_work_item.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.get_work_item.done": "Lu : {what}", // lang: fr-ok
  "ask.step.search_work_items.doing": "Recherche dans les tickets", // lang: fr-ok
  "ask.step.search_work_items.done": "Recherche dans les tickets terminée", // lang: fr-ok
  "ask.step.list_projects.doing": "Consultation des projets", // lang: fr-ok
  "ask.step.list_projects.done": "Projets consultés", // lang: fr-ok
  "ask.step.project_overview.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.project_overview.done": "Lu : {what}", // lang: fr-ok
  "ask.step.whats_waiting.doing": "Vérification de ce qui vous attend", // lang: fr-ok
  "ask.step.whats_waiting.done": "Ce qui vous attend a été vérifié", // lang: fr-ok
  "ask.step.whats_changed.doing": "Vérification de ce qui a changé", // lang: fr-ok
  "ask.step.whats_changed.done": "Ce qui a changé a été vérifié", // lang: fr-ok
  "ask.step.read_artifact.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.read_artifact.done": "Lu : {what}", // lang: fr-ok
  "ask.step.open_object.doing": "Ouverture : {what}", // lang: fr-ok
  "ask.step.open_object.done": "Ouvert : {what}", // lang: fr-ok
  "ask.step.docs_search.doing": "Recherche dans la documentation", // lang: fr-ok
  "ask.step.docs_search.done": "Recherche dans la documentation terminée", // lang: fr-ok
  "ask.step.docs_read.doing": "Lecture de la documentation", // lang: fr-ok
  "ask.step.docs_read.done": "Documentation lue", // lang: fr-ok
  "ask.step.search_code.doing": "Recherche dans le code", // lang: fr-ok
  "ask.step.search_code.done": "Recherche dans le code terminée", // lang: fr-ok
  "ask.step.list_code.doing": "Consultation des fichiers du code", // lang: fr-ok
  "ask.step.list_code.done": "Fichiers du code consultés", // lang: fr-ok
  "ask.step.read_code.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.read_code.done": "Lu : {what}", // lang: fr-ok
  "ask.step.summarize_run.doing": "Lecture de l'exécution", // lang: fr-ok
  "ask.step.summarize_run.done": "Exécution lue", // lang: fr-ok
  "ask.step.list_pending_decisions.doing": "Consultation des décisions en attente", // lang: fr-ok
  "ask.step.list_pending_decisions.done": "Décisions en attente consultées", // lang: fr-ok
  "ask.step.get_pending_decision.doing": "Lecture de la décision", // lang: fr-ok
  "ask.step.get_pending_decision.done": "Décision lue", // lang: fr-ok
  "ask.step.draft_decision.doing": "Préparation de votre réponse", // lang: fr-ok
  "ask.step.draft_decision.done": "Votre réponse est préparée", // lang: fr-ok
  "ask.step.write_artifact.doing": "Rédaction de {what}", // lang: fr-ok
  "ask.step.write_artifact.done": "{what} : rédigé", // lang: fr-ok
  "ask.step.edit_artifact.doing": "Modification de {what}", // lang: fr-ok
  "ask.step.edit_artifact.done": "{what} : modifié", // lang: fr-ok
  "ask.step.write_records.doing": "Travail sur les enregistrements de {what}", // lang: fr-ok
  "ask.step.write_records.done": "{what} : enregistrements traités", // lang: fr-ok
  "ask.step.use_skill.doing": "Lecture d'une compétence", // lang: fr-ok
  "ask.step.use_skill.done": "Compétence utilisée : {what}", // lang: fr-ok
  "ask.step.find_skill.doing": "Recherche d'une compétence", // lang: fr-ok
  "ask.step.find_skill.done": "Compétences recherchées", // lang: fr-ok
  "ask.step.propose_skill.doing": "Préparation d'une compétence", // lang: fr-ok
  "ask.step.propose_skill.done": "Compétence préparée", // lang: fr-ok
  "ask.step.run_task.doing": "Démarrage de la tâche", // lang: fr-ok
  "ask.step.run_task.done": "Tâche lancée", // lang: fr-ok
  "ask.step.launch_status.doing": "Vérification de ce qui a été lancé", // lang: fr-ok
  "ask.step.launch_status.done": "Ce qui a été lancé a été vérifié", // lang: fr-ok
  "ask.step.family.memory.doing": "Vérification de ce dont je me souviens", // lang: fr-ok
  "ask.step.family.memory.done": "Souvenirs vérifiés", // lang: fr-ok
  "ask.step.family.proposal.doing": "Préparation : {what}", // lang: fr-ok
  "ask.step.family.proposal.done": "Préparé : {what}", // lang: fr-ok
  "ask.step.family.launch.doing": "Préparation : {what}", // lang: fr-ok
  "ask.step.family.launch.done": "Préparé : {what}", // lang: fr-ok
  "ask.step.family.connector.doing": "Lecture : {what}", // lang: fr-ok
  "ask.step.family.connector.done": "Lu : {what}", // lang: fr-ok
  "ask.step.what.documents": "les documents", // lang: fr-ok
  "ask.step.what.document": "un document", // lang: fr-ok
  "ask.step.what.ticket": "le ticket", // lang: fr-ok
  "ask.step.what.project": "le projet", // lang: fr-ok
  "ask.step.what.projectNamed": "le projet {project}", // lang: fr-ok
  "ask.step.what.file": "un fichier", // lang: fr-ok
  "ask.step.what.webPage": "une page web", // lang: fr-ok
  "ask.step.what.something": "quelque chose", // lang: fr-ok
  "ask.step.what.proposal": "une proposition", // lang: fr-ok
  "ask.step.what.proposalTitled": "une proposition « {title} »", // lang: fr-ok
  "ask.step.what.request": "une demande", // lang: fr-ok
  "ask.step.lookingUp": "Recherche d'une information", // lang: fr-ok
  "ask.step.titled": "{title}", // lang: fr-ok
  "ask.step.used": "{title} utilisé", // lang: fr-ok
  "ask.conversation": "Conversation", // lang: fr-ok
  "ask.discussions": "Vos discussions", // lang: fr-ok
  "ask.search": "Chercher dans vos discussions", // lang: fr-ok
  "ask.filters": "Filtrer les discussions", // lang: fr-ok
  "ask.filter.all": "Toutes", // lang: fr-ok
  "ask.filter.project": "Projets", // lang: fr-ok
  "ask.filter.work_item": "Tickets", // lang: fr-ok
  "ask.filter.needs_ok": "À valider", // lang: fr-ok
  "ask.filter.pinned": "Épinglées", // lang: fr-ok
  "ask.group.pinned": "Épinglées", // lang: fr-ok
  "ask.group.today": "Aujourd'hui", // lang: fr-ok
  "ask.group.week": "7 derniers jours", // lang: fr-ok
  "ask.group.older": "Plus anciennes", // lang: fr-ok
  "ask.noDiscussion": "Aucune discussion pour l'instant. Posez une question pour en démarrer une.", // lang: fr-ok
  "ask.noMatch": "Aucune discussion ne correspond.", // lang: fr-ok
  "ask.listFailed": "Vos discussions n'ont pas pu être chargées.", // lang: fr-ok
  "ask.loadMore": "Afficher plus", // lang: fr-ok
  "ask.needsOk": "Attend votre accord", // lang: fr-ok
  "ask.pin": "Épingler", // lang: fr-ok
  "ask.unpin": "Désépingler", // lang: fr-ok
  "ask.rename": "Renommer", // lang: fr-ok
  "ask.renameLabel": "Titre de la discussion", // lang: fr-ok
  "ask.renameEmpty": "Un titre ne peut pas être vide.", // lang: fr-ok
  "ask.renameFailed": "La discussion n'a pas pu être renommée.", // lang: fr-ok
  "ask.save": "Enregistrer", // lang: fr-ok
  "ask.cancel": "Annuler", // lang: fr-ok
  "ask.delete": "Supprimer", // lang: fr-ok
  "ask.assistants": "Assistants", // lang: fr-ok
  "ask.newShortcut": "Ctrl+Maj+O", // lang: fr-ok
  "ask.searchShort": "Rechercher", // lang: fr-ok
  "ask.rowActions": "Plus d'actions pour {title}", // lang: fr-ok
  "ask.deleteTitle": "Supprimer cette discussion ?", // lang: fr-ok
  "ask.deleteBody": "Ses messages et ses fichiers sont supprimés avec elle. C'est définitif.", // lang: fr-ok
  "ask.deleteFailed": "La discussion n'a pas pu être supprimée. Réessayez dans un instant.", // lang: fr-ok
  "ask.expiresIn": "Expire dans {n} j", // lang: fr-ok
  "ask.expiresInLong": "Cette discussion sera supprimée dans {n} jours.", // lang: fr-ok
  "ask.ageNow": "À l'instant", // lang: fr-ok
  "ask.ageMinutes": "{n} min", // lang: fr-ok
  "ask.ageHours": "{n} h", // lang: fr-ok
  "ask.ageDays": "{n} j", // lang: fr-ok
  "ask.home.hello": "Bonjour {name}", // lang: fr-ok
  "ask.home.helloAnonymous": "Que puis-je faire pour vous ?", // lang: fr-ok
  "ask.home.placeholder": "Demandez n'importe quoi…", // lang: fr-ok
  "ask.home.opening": "Ouverture de la discussion…", // lang: fr-ok
  "ask.home.openFailed": "La discussion n'a pas pu être ouverte. Réessayez.", // lang: fr-ok
  "ask.home.suggestions": "Idées pour commencer", // lang: fr-ok
  "ask.home.suggest.waiting": "Qu'est-ce qui attend mon accord ?", // lang: fr-ok
  "ask.home.suggest.week": "Qu'est-ce qui a changé sur mes projets cette semaine ?", // lang: fr-ok
  "ask.home.suggest.find": "Retrouver un document", // lang: fr-ok
  "ask.home.suggest.draft": "M'aider à rédiger un message", // lang: fr-ok
  "ask.allConversations": "Toutes les conversations", // lang: fr-ok
  "ask.thisConversation": "cette conversation", // lang: fr-ok
  "ask.citations": "Citations", // lang: fr-ok
  "ask.attach": "Ajouter des fichiers", // lang: fr-ok
  "ask.plus": "Ajouter", // lang: fr-ok
  "ask.plusWarn": "Ajouter, {missing} à connecter", // lang: fr-ok
  "ask.plusMention": "Mentionner un objet", // lang: fr-ok
  "ask.research.off": "Retirer Recherche", // lang: fr-ok
  "ask.attachHint": "Déposez, collez ou joignez des documents et des images (PNG, JPEG, WebP, GIF) : 25 Mo au plus chacun, 20 par discussion.", // lang: fr-ok
  "ask.dropHere": "Déposez les fichiers pour les joindre", // lang: fr-ok
  "ask.fileUploading": "Envoi…", // lang: fr-ok
  "ask.fileReading": "Lecture…", // lang: fr-ok
  "ask.fileReady": "Prêt", // lang: fr-ok
  "ask.fileFailed": "Lecture impossible", // lang: fr-ok
  "ask.fileFailedUpload": "L'envoi n'a pas abouti. Vérifiez votre connexion et réessayez.", // lang: fr-ok
  "ask.fileFailedRead": "Le texte de ce fichier n'a pas pu être lu. Essayez un autre fichier.", // lang: fr-ok
  "ask.fileRefused.image_unrecognised": "Ce fichier n'est pas une image PNG, JPEG, WebP ou GIF, quel que soit son nom. Essayez un autre fichier.", // lang: fr-ok
  "ask.fileRefused.image_unreadable": "Cette image est endommagée et n'a pas pu être ouverte. Enregistrez-la de nouveau et réessayez.", // lang: fr-ok
  "ask.fileRefused.image_too_large": "Cette image a trop de pixels : {max} mégapixels au plus. Réduisez-la et réessayez.", // lang: fr-ok
  "ask.fileRefused.image_webp_too_large": "Cette image WebP a trop de pixels : {max} mégapixels au plus pour un WebP. Réduisez-la, ou envoyez-la en JPEG.", // lang: fr-ok
  "ask.fileRemove": "Retirer {name}", // lang: fr-ok
  "ask.fileWait": "En attente des fichiers…", // lang: fr-ok
  "ask.refuseType": "{name} : ce type de fichier ne peut pas être lu ici. Acceptés : {types} et d'autres.", // lang: fr-ok
  "ask.refuseSize": "{name} : plus de {max} Mo.", // lang: fr-ok
  "ask.refuseCount": "{name} : une discussion contient {max} fichiers au plus.", // lang: fr-ok
  "ask.alsoAdd": "Ajouter aussi à {ticket}", // lang: fr-ok
  "ask.alsoAddNote": "Une copie va au ticket, où son workflow la lit.", // lang: fr-ok
  "ask.ticketAdded": "{n} ajouté(s) à {ticket}.", // lang: fr-ok
  "ask.ticketSkipped": "{name} : non ajouté à {ticket}, son workflow n'accepte pas ce type de fichier.", // lang: fr-ok
  "ask.ticketRefused": "Rien n'a été ajouté à {ticket} : le ticket n'a pas accepté les fichiers. Ils restent dans cette discussion.", // lang: fr-ok
  "ask.imageOpen": "Agrandir {name}", // lang: fr-ok
  "ask.imageClose": "Fermer l'image", // lang: fr-ok
  "ask.imagesOfMessage": "{n} images jointes", // lang: fr-ok
  "ask.imageUnnamed": "Image",
  "interface.of": "{title}, affiché par {name}", // lang: fr-ok
  "interface.widen": "Afficher en pleine fenêtre", // lang: fr-ok
  "interface.reduce": "Revenir à la discussion", // lang: fr-ok
  "interface.opening": "Ouverture de la carte…", // lang: fr-ok
  "interface.again": "Réessayer", // lang: fr-ok
  "interface.stopped": "Cette carte a envoyé trop de messages et a été arrêtée.", // lang: fr-ok
  "interface.use": "Utiliser la carte", // lang: fr-ok
  "interface.leave": "Quitter la carte", // lang: fr-ok
  "interface.keyboard": "Cette carte prenait sans cesse le clavier à la console : elle a été arrêtée.", // lang: fr-ok
  "interface.silent": "Cette carte n’a pas démarré. La réponse ci-dessus contient ce que le service a renvoyé.", // lang: fr-ok
  "interface.missing": "Cette carte demande des adresses qu’aucun administrateur n’a approuvées, il peut donc en manquer des parties : {domains}", // lang: fr-ok
  "interface.link": "Cette carte demande à ouvrir un lien :", // lang: fr-ok
  "interface.linkOpen": "Ouvrir", // lang: fr-ok
  "interface.linkLeave": "Ne pas ouvrir", // lang: fr-ok
  "interface.refused.interfaces_off": "Les cartes de ce service ne sont plus affichées ici.", // lang: fr-ok
  "interface.refused.no_browser_session": "Reconnectez-vous pour voir cette carte.", // lang: fr-ok
  "interface.refused.no_content_origin": "Cette installation n’a pas d’adresse d’où afficher des cartes.", // lang: fr-ok
  "interface.refused.too_many": "Trop de cartes ont été ouvertes en une minute. Réessayez dans un instant.", // lang: fr-ok
  "interface.refused.interface_unreadable": "Le service n’a pas donné sa carte.", // lang: fr-ok
  "ask.artifacts": "Documents rédigés", // lang: fr-ok
  "ask.artifactPreview": "Aperçu de {name}, version {n}", // lang: fr-ok
  "ask.artifactPreviewed": "{name}, version {n}, affiché dans l’aperçu", // lang: fr-ok
  "ask.artifactDownload": "Télécharger {name} en {format}", // lang: fr-ok
  "ask.artifactPanel": "Aperçu de {name}", // lang: fr-ok
  "ask.artifactMeta": "{layout} · version {n}", // lang: fr-ok
  "ask.artifactLayout.slides": "Diapositives", // lang: fr-ok
  "ask.artifactLayout.document": "Document", // lang: fr-ok
  "ask.artifactLayout.sheet": "Feuille de calcul", // lang: fr-ok
  "ask.artifactLayout.page": "Page", // lang: fr-ok
  "ask.artifactLayout.diagram": "Diagramme", // lang: fr-ok
  "ask.artifactVersion": "Version", // lang: fr-ok
  "ask.artifactVersionN": "Version {n}", // lang: fr-ok
  "ask.artifactVersionLatest": "Version {n} (la dernière)", // lang: fr-ok
  "ask.artifactRestricted": "Restreint", // lang: fr-ok
  "ask.artifactRestrictedWhy": "Cette version a été écrite après la lecture de contenu restreint par la discussion.", // lang: fr-ok
  "ask.renderCheck.passed": "Ouvert avant la livraison", // lang: fr-ok
  "ask.renderCheck.passedWhy": "La plateforme a ouvert cette version dans un bac à sable avant de la livrer et n'y a rien vu d'anormal.", // lang: fr-ok
  "ask.renderCheck.running": "Ouverture en cours…", // lang: fr-ok
  "ask.renderCheck.notChecked": "Non ouvert avant la livraison", // lang: fr-ok
  "ask.renderCheck.findings": "Ce que l'ouverture a montré", // lang: fr-ok
  "ask.renderCheck.failed": "Livré avec ce que l'ouverture avant la livraison a montré ({n}) :", // lang: fr-ok
  "ask.renderCheck.kind.script_error": "Erreur de script", // lang: fr-ok
  "ask.renderCheck.kind.policy_refusal": "Refusé par la politique de la page", // lang: fr-ok
  "ask.renderCheck.kind.overflow": "Plus large que la fenêtre", // lang: fr-ok
  "ask.renderCheck.kind.empty_chart": "Graphique vide", // lang: fr-ok
  "ask.renderCheck.kind.low_contrast": "Contraste insuffisant", // lang: fr-ok
  "ask.renderCheck.kind.overlap": "Formes qui se chevauchent", // lang: fr-ok
  "ask.renderCheck.kind.render_failed": "Non dessiné", // lang: fr-ok
  "ask.renderCheck.light": "mode clair", // lang: fr-ok
  "ask.renderCheck.dark": "mode sombre", // lang: fr-ok
  "ask.renderCheck.width": "{width} px de large", // lang: fr-ok
  "ask.renderCheck.slide": "diapositive {n}", // lang: fr-ok
  "ask.artifactTabs": "Ce qui est affiché", // lang: fr-ok
  "ask.artifactTab.preview": "Aperçu", // lang: fr-ok
  "ask.artifactTab.source": "Source", // lang: fr-ok
  "ask.artifactLoading": "Chargement…", // lang: fr-ok
  "ask.artifactUnavailable": "Lecture impossible : {reason}", // lang: fr-ok
  "ask.artifactDownloadFile": "Télécharger {name}", // lang: fr-ok
  "ask.artifactKeep": "Conserver", // lang: fr-ok
  "ask.artifactKeepHint": "Conservé, il reste après l’effacement de sa discussion ; sinon il est effacé avec elle.", // lang: fr-ok
  "ask.artifactKeptHint": "Conservé : il reste sur votre page Artefacts après l’effacement de sa discussion.", // lang: fr-ok
  "ask.artifactUnkeepRefused": "Sa discussion n’existe plus : il ne peut pas cesser d’être conservé. Effacez-le plutôt.", // lang: fr-ok
  "ask.artifactUnkeepShared": "D’autres le lisent, il reste donc conservé : cessez d’abord de le partager.", // lang: fr-ok
  "ask.artifactKeptShared": "Conservé tant que d’autres le lisent : cessez de le partager avant de cesser de le conserver.", // lang: fr-ok
  "ask.artifactKeptTicket": "Une copie d’une sortie de ticket : elle reste sur votre page Artefacts jusqu’à ce que vous l’effaciez.", // lang: fr-ok
  "ask.artifactKeptTask": "Écrit par l’une de vos tâches : il reste sur votre page Artefacts jusqu’à ce que vous l’effaciez.", // lang: fr-ok
  "ask.artifactPublishLatest": "Publier la version {n}", // lang: fr-ok
  "ask.artifactPublishFailed": "Publication impossible : {reason}", // lang: fr-ok
  "ask.artifactKeepFailed": "Modification impossible : {reason}", // lang: fr-ok
  "ask.artifactShare": "Partager", // lang: fr-ok
  "ask.artifactShareHint": "Vous seul le lisez.", // lang: fr-ok
  "ask.artifactSharedThis": "Partagé : ses lecteurs voient cette version.", // lang: fr-ok
  "ask.artifactSharedOther": "Partagé : ses lecteurs voient la version {n}, pas celle-ci.", // lang: fr-ok
  "ask.artifactShareOff": "Votre organisation ne laisse pas ses membres partager des artefacts.", // lang: fr-ok
  "pages.by.assistant": "Un assistant a écrit cette page.", // lang: fr-ok
  "pages.by.run": "Une étape du workflow de ce ticket a écrit cette page.", // lang: fr-ok
  "pages.generated": "Son contenu a été généré : vérifiez ses chiffres avant de vous y fier. Elle s’exécute à part de la console et ne peut pas lire votre session. N’y tapez jamais de mot de passe.", // lang: fr-ok
  "pages.generatedShort": "Contenu généré, exécuté à part de la console. Cliquez sur la page pour l’utiliser, et n’y tapez jamais de mot de passe.", // lang: fr-ok
  "pages.run": "Exécuter la page", // lang: fr-ok
  "pages.draw": "Dessiner le diagramme", // lang: fr-ok
  "pages.drawReport": "Dessiner le rapport", // lang: fr-ok
  "pages.stop": "Arrêter la page", // lang: fr-ok
  "pages.hide": "Retirer le diagramme", // lang: fr-ok
  "pages.hideReport": "Retirer le rapport", // lang: fr-ok
  "pages.again": "Réessayer", // lang: fr-ok
  "pages.opening": "Ouverture…", // lang: fr-ok
  "pages.skip": "Passer après la page", // lang: fr-ok
  "pages.use": "Utiliser la page", // lang: fr-ok
  "pages.setting": "Choisir les pages qui s’exécutent", // lang: fr-ok
  "pages.settingElsewhere": "Un administrateur de votre organisation peut changer ce réglage.", // lang: fr-ok
  "pages.height": "Hauteur", // lang: fr-ok
  "pages.inert": "Ses scripts ne s’exécutent pas ici : elle a été écrite après la lecture d’un fichier, ou tirée de sources dont votre organisation n’exécute pas les pages. Ce qu’elle montre est affiché sans eux, donc une partie qui a besoin d’un script peut manquer.", // lang: fr-ok
  "pages.frame": "{name}, contenu généré", // lang: fr-ok
  "pages.refused.not_a_page": "Seuls une page, un diagramme ou un rapport s’exécutent ici. Voici sa source.", // lang: fr-ok
  "pages.refused.no_content_origin": "Ce déploiement n’a pas d’hôte pour exécuter des pages : voici sa source. Un opérateur peut en déclarer un.", // lang: fr-ok
  "pages.refused.pages_off": "Votre organisation n’exécute pas de pages : voici sa source.", // lang: fr-ok
  "pages.refused.restricted": "Elle a été écrite après la lecture de contenu restreint et ne s’exécute donc jamais : une page qui s’exécute peut envoyer ce qu’elle montre. Voici sa source.", // lang: fr-ok
  "pages.refused.tainted": "Elle a été écrite après la lecture d’un fichier et ne s’exécute donc jamais : une page qui s’exécute peut envoyer ce qu’elle montre. Voici sa source.", // lang: fr-ok
  "pages.refused.provenance_unknown": "Ce dont elle est tirée n’est pas entièrement enregistré : elle ne s’exécute pas. Voici sa source.", // lang: fr-ok
  "pages.refused.handed_file": "Un fichier a été remis à ce ticket et peut se trouver dans chacune de ses sorties : aucune ne s’exécute, car une page qui s’exécute peut envoyer ce qu’elle montre. Voici sa source.", // lang: fr-ok
  "pages.refused.sourced": "Elle est tirée de sources extérieures à la discussion (un connecteur, une base de connaissances, le web, un ticket), et votre organisation n’exécute pas ces pages : une page qui s’exécute peut envoyer ce qu’elle montre. Voici sa source.", // lang: fr-ok
  "pages.refused.invalid_report": "Ce rapport ne peut pas être dessiné : {reason} Voici sa source.", // lang: fr-ok
  "pages.refused.too_many": "Vous avez ouvert beaucoup de pages en une minute : réessayez dans un instant. Voici sa source.", // lang: fr-ok
  "pages.refused.keyboard": "La page prenait sans cesse le clavier à la console : elle a été arrêtée. Voici sa source.", // lang: fr-ok
  "pages.refused.too_large": "Une page de plus de 2 Mio ne s’exécute pas. Voici sa source.", // lang: fr-ok
  "pages.refused.no_browser_session": "Votre session ne peut plus ouvrir de pages : reconnectez-vous. Voici sa source.", // lang: fr-ok
  "pages.refused.altered": "Son contenu stocké n’est pas celui qui a été écrit : elle ne s’exécute pas.", // lang: fr-ok
  "pages.refused.closed": "La page ne s’est pas ouverte, ou a été fermée : son adresse dure cinq minutes et prend fin avec votre accès. Voici sa source.", // lang: fr-ok
  "pages.refused.failed": "Elle n’a pas pu être ouverte : {reason}. Voici sa source.", // lang: fr-ok
  "pages.records.closed.flood": "La page a envoyé trop de messages à la fois : la console a fermé son canal vers les enregistrements. Relancez-la pour le rouvrir.", // lang: fr-ok
  "pages.records.closed.refused": "La page envoyait sans cesse des messages que la console refuse : elle a fermé son canal vers les enregistrements. Relancez-la pour le rouvrir.", // lang: fr-ok
  "pages.records.ownerNotOpened": "Le propriétaire n’a pas encore ouvert cette version : ses enregistrements s’ouvriront quand il l’aura fait.", // lang: fr-ok
  "next.dead.title": "Arrêté par une erreur", // lang: fr-ok
  "next.dead.detail": "Il ne bougera plus tant qu'il n'est pas relancé.", // lang: fr-ok
  "next.dead.detailIn":
    "Il ne bougera plus tant qu'il n'est pas relancé (dans {activity}).", // lang: fr-ok
  "next.stopped.title": "Arrêté", // lang: fr-ok
  "next.stopped.detail":
    "Il a été arrêté dans l'état {state}, avant la fin de son workflow. Le relancer le reprend à cet endroit.", // lang: fr-ok
  "next.closed.title": "Clos", // lang: fr-ok
  "next.done.title": "Terminé", // lang: fr-ok
  "next.ended.detail": "Il s'est terminé dans l'état {state}.", // lang: fr-ok
  "next.request.thisTicket": "ce dossier", // lang: fr-ok
  "next.request.approval": "Approuver ou renvoyer : {subject}", // lang: fr-ok
  "next.request.question": "Répondre à la question sur : {subject}", // lang: fr-ok
  "next.request.scopeChange":
    "Accepter ou refuser un changement de périmètre : {subject}", // lang: fr-ok
  "next.request.task": "Faire la tâche : {subject}", // lang: fr-ok
  "next.request.expected": "Une personne est attendue.", // lang: fr-ok
  "next.request.expectedFrom":
    "Une personne est attendue · attendue de {actor}.", // lang: fr-ok
  "next.action.decide": "Décider", // lang: fr-ok
  "next.action.answer": "Répondre", // lang: fr-ok
  "next.action.task": "Faire la tâche", // lang: fr-ok
  "next.escalated.title": "Escaladé : personne n'y travaille", // lang: fr-ok
  "next.escalated.detail": "Rejouez l'étape, ou reprenez-la vous-même.", // lang: fr-ok
  "next.escalated.detailWhy":
    "{reason}. Rejouez l'étape, ou reprenez-la vous-même.", // lang: fr-ok
  "next.paused.title": "En pause", // lang: fr-ok
  "next.paused.detail": "Rien ne bouge tant qu'il n'est pas repris.", // lang: fr-ok
  "next.working.anAgent": "un agent", // lang: fr-ok
  "next.working.title": "Un agent y travaille", // lang: fr-ok
  "next.working.detail": "Rien n'est attendu de vous pour l'instant ({role}).", // lang: fr-ok
  "next.working.detailAttempt":
    "Rien n'est attendu de vous pour l'instant ({role}, tentative {attempt}).", // lang: fr-ok
  "next.notStarted.title": "Pas démarré", // lang: fr-ok
  "next.notStarted.detail":
    "Il est dans l'état {state} et rien ne tourne tant qu'une personne ne le démarre pas : rien n'est dépensé avant.", // lang: fr-ok
  "next.platform.title": "En attente d'un service de la plateforme", // lang: fr-ok
  "next.platform.detail":
    "{service} ne répond pas. La reprise est automatique : rien à faire.", // lang: fr-ok
  "next.waiting.title": "En attente de sa prochaine étape", // lang: fr-ok
  "next.waiting.detail":
    "Il est dans l'état {state} ; rien n'est attendu de vous pour l'instant.", // lang: fr-ok
  "decision.answer": "Répondre", // lang: fr-ok
  "decision.answerLabel": "Réponse", // lang: fr-ok
  "decision.recommended": "Recommandée", // lang: fr-ok
  "decision.recommendedWhy": "Pourquoi :", // lang: fr-ok
  "decision.answerPlaceholder": "Votre réponse…", // lang: fr-ok
  "decision.approve": "Approuver", // lang: fr-ok
  "decision.sendBackReason": "Motif du renvoi", // lang: fr-ok
  "decision.sendBackPlaceholder": "Motif (en cas de renvoi)", // lang: fr-ok
  "decision.giveUp": "Approuver, et abandonner le dossier", // lang: fr-ok
  "decision.giveUpQuestion": "Abandonner ce dossier ? Il se termine sans son résultat et ne pourra pas reprendre.", // lang: fr-ok
  "decision.sendBack": "Renvoyer", // lang: fr-ok
  "decision.parkedWhy": "L'étape « {stage} » a échoué : le dossier attend ici au lieu d'avancer.", // lang: fr-ok
  "decision.parkedFailure": "Ce qui a échoué :", // lang: fr-ok
  "decision.replayStage": "Rejouer l'étape", // lang: fr-ok
  "decision.replayReason": "Consigne pour l'agent (facultatif)", // lang: fr-ok
  "decision.replayPlaceholder": "Ce que l'agent doit savoir en reprenant", // lang: fr-ok
  "decision.attest": "J'atteste : {text}", // lang: fr-ok
  "decision.done": "Fait", // lang: fr-ok
  "decision.cannotReason": "Pourquoi ce n'est pas faisable", // lang: fr-ok
  "decision.cannotDo": "Pas faisable", // lang: fr-ok
  "decision.toFill": "À remplir : {fields}", // lang: fr-ok
  "decision.choose": "Que décidez-vous ?", // lang: fr-ok
  "decision.draftTaken":
    "Rempli d'après le brouillon ({kind}). Vérifiez, puis décidez : rien n'est envoyé avant que vous appuyiez sur un bouton.", // lang: fr-ok
  "ask.decision.toReview": "À relire", // lang: fr-ok
  "ask.decision.nothingDecided":
    "Rien n'est décidé : reprenez le brouillon dans le formulaire ci-dessous et décidez-y, ou écartez-le.", // lang: fr-ok
  "ask.decision.take": "Reprendre le brouillon", // lang: fr-ok
  "ask.decision.discard": "Écarter", // lang: fr-ok
  "ask.decision.prepare": "Préparer ma réponse", // lang: fr-ok
  "ask.decision.waiting": "En attente de votre décision", // lang: fr-ok
  "ask.followed.waiting": "En attente d'une décision", // lang: fr-ok
  "ask.followed.changed": "Du nouveau sur ce qu'elle a lancé", // lang: fr-ok
  "ask.note": "Mise à jour", // lang: fr-ok
  "ask.decision.settled": "{key} n'attend plus votre décision.", // lang: fr-ok
  "ask.decision.waitingCount": "{n} en attente de votre décision", // lang: fr-ok
  "ask.decision.details": "Détails", // lang: fr-ok
  "ask.decision.hideDetails": "Masquer les détails", // lang: fr-ok
  "ask.waiting.budget": "Le budget de ce ticket est épuisé.", // lang: fr-ok
  "ask.waiting.stageCap": "Ce ticket a utilisé toutes les étapes auxquelles il a droit.", // lang: fr-ok
  "ask.waiting.unreachable": "L'assistant qui y travaille n'a pas pu être joint.", // lang: fr-ok
  "ask.waiting.cloneFailed": "Le dépôt n'a pas pu être lu.", // lang: fr-ok
  "ask.waiting.invalidResult": "Une étape a donné une réponse inutilisable.", // lang: fr-ok
  "ask.waiting.technical": "Une étape s'est arrêtée sur une erreur technique.", // lang: fr-ok
  "ask.scrollToEnd": "Aller au dernier message", // lang: fr-ok
  "ask.writing": "Rédaction…", // lang: fr-ok
  "ask.effortDefaultHint": "Ce que l'assistant utilise si vous ne choisissez pas.", // lang: fr-ok
  "ask.effortLevel.auto": "Auto", // lang: fr-ok
  "ask.effortLevel.low": "Faible", // lang: fr-ok
  "ask.effortLevel.medium": "Moyen", // lang: fr-ok
  "ask.effortLevel.high": "Élevé", // lang: fr-ok
  "ask.effortLevel.max": "Max", // lang: fr-ok
  "ask.effortHint.auto": "Décide seul du temps de réflexion.", // lang: fr-ok
  "ask.effortHint.low": "Réponses rapides, le moins de réflexion.", // lang: fr-ok
  "ask.effortHint.medium": "Un équilibre entre rapidité et soin.", // lang: fr-ok
  "ask.effortHint.high": "Plus de réflexion : plus lent et plus cher.", // lang: fr-ok
  "ask.effortHint.max": "Le maximum : le plus lent et le plus cher.", // lang: fr-ok
  "ask.research.switch": "Recherche", // lang: fr-ok
  "ask.research.switchHint": "Envoyer cette question comme une recherche : elle prend quelques minutes et finit par un rapport.", // lang: fr-ok
  "ask.research.send": "Lancer la recherche", // lang: fr-ok
  "ask.research.placeholder": "Que doit trouver la recherche ?", // lang: fr-ok
  "ask.research.textOnly": "La recherche part du texte : les fichiers restent dans la discussion.", // lang: fr-ok
  "ask.research.startFailed": "La recherche n'a pas pu démarrer.", // lang: fr-ok
  "ask.research.suggestTitle": "Envie d'aller plus loin ?", // lang: fr-ok
  "ask.research.suggestBody": "La recherche lit le web et vos documents, et rédige un rapport.", // lang: fr-ok
  "ask.research.suggestStart": "Lancer la recherche", // lang: fr-ok
  "ask.research.suggestLater": "Pas maintenant", // lang: fr-ok
  "ask.research.suggestLaterReason": "Pas maintenant", // lang: fr-ok
  "ask.research.title": "Recherche en cours", // lang: fr-ok
  "ask.research.paused": "En pause", // lang: fr-ok
  "ask.research.progress": "Recherches : {searches} · Pages lues : {pages}", // lang: fr-ok
  "ask.research.elapsedS": "{n} s", // lang: fr-ok
  "ask.research.elapsedMin": "{n} min", // lang: fr-ok
  "ask.research.elapsedH": "{n} h {m} min", // lang: fr-ok
  "ask.research.stop": "Arrêter la recherche", // lang: fr-ok
  "ask.research.stopReason": "Arrêtée depuis la discussion", // lang: fr-ok
  "ask.research.stopFailed": "La recherche n'a pas pu être arrêtée.", // lang: fr-ok
  "ask.research.closeNote": "Vous pouvez fermer cette page : le rapport reviendra dans cette discussion.", // lang: fr-ok
  "ask.research.reportTitle": "Rapport de recherche", // lang: fr-ok
  "ask.research.open": "Ouvrir le rapport complet", // lang: fr-ok
  "ask.research.save": "Enregistrer sur le ticket", // lang: fr-ok
  "ask.research.saveMessage": "Enregistre le rapport de la recherche {id} sur un ticket : propose-le et je confirmerai.", // lang: fr-ok
  "item.pause": "Mettre en pause", // lang: fr-ok
  "item.resume": "Reprendre", // lang: fr-ok
  "item.start": "Démarrer", // lang: fr-ok
  "item.startQuestion":
    "Démarrer ce dossier ? Son workflow part de sa première étape, et des agents peuvent dépenser sur son budget.", // lang: fr-ok
  "item.restart": "Relancer", // lang: fr-ok
  "item.restartQuestion":
    "Relancer ce dossier ? Son workflow reprend dans l'état où il a été arrêté, et des agents peuvent dépenser sur son budget.", // lang: fr-ok
  "item.replay": "Rejouer l'étape", // lang: fr-ok
  "item.replayQuestion":
    "Rejouer l'étape escaladée ? Un agent la reprend depuis le début : une nouvelle exécution, facturée.", // lang: fr-ok
  "item.topUpNeeded":
    "Ce dossier a dépensé son budget. Dites combien ajouter, et l'étape est rejouée : le journal d'audit garde qui l'a accordé.", // lang: fr-ok
  "item.topUpAmount": "Montant à ajouter au budget du dossier, en dollars", // lang: fr-ok
  "item.topUpAndReplay": "Ajouter et rejouer", // lang: fr-ok
  "inbox.eyebrow": "Ce qui attend une personne", // lang: fr-ok
  "inbox.title": "Boîte de réception", // lang: fr-ok
  "inbox.projectIntro":
    "Tout ce qui, dans le projet {project}, ne peut pas avancer sans une décision : un dossier qui demande une approbation, une réponse ou une tâche, et une écriture dans un système hors de Tranibor.", // lang: fr-ok
  "inbox.orgIntro":
    "Tout ce qui, dans l'organisation {org}, ne peut pas avancer sans une décision : un dossier qui demande une approbation, une réponse ou une tâche, et une écriture dans un système hors de Tranibor.", // lang: fr-ok
  "inbox.addressedNote":
    "Vous voyez ce qui vous est adressé, à l'un de vos groupes ou à vous nommément ; ce qui attend quelqu'un d'autre est sous « Adressé à d'autres », sans décision, car l'API refuse celle de toute personne que la demande ne nomme pas.", // lang: fr-ok
  "inbox.wholeOrg": "La boîte de réception de toute l'organisation", // lang: fr-ok
  "inbox.waitingForYou": "{count} en attente de vous", // lang: fr-ok
  "inbox.tabsLabel": "À qui les éléments en attente sont adressés", // lang: fr-ok
  "inbox.tabMine": "Adressés à vous ({count})", // lang: fr-ok
  "inbox.tabOthers": "Adressés à d'autres ({count})", // lang: fr-ok
  "inbox.reading": "Lecture…", // lang: fr-ok
  "inbox.emptyMineTitle": "Rien ne vous attend", // lang: fr-ok
  "inbox.emptyMine":
    "Rien en cours ne vous est adressé, ni à l'un de vos groupes.", // lang: fr-ok
  "inbox.emptyOthersTitle": "Rien n'attend d'autres personnes", // lang: fr-ok
  "inbox.emptyOthers": "Chaque dossier en attente ici vous est adressé.", // lang: fr-ok
  "inbox.othersNote":
    "Chacun est adressé à un groupe dont vous n'êtes pas membre, à une autre personne, ou demande un rang que vous n'avez pas ici. Ils sont listés pour que vous sachiez ce qui attend, sans décision : l'API refuse celle de toute personne que la demande ne nomme pas. Un administrateur de l'organisation peut encore répondre depuis la page du dossier, et ce passe-droit est tracé.", // lang: fr-ok
  "inbox.imported":
    "Importé pour une démonstration : décider enregistre la décision ; aucun workflow ne fait tourner ce dossier, donc rien n'en découle.", // lang: fr-ok
  "inbox.readingTickets": "Lecture des dossiers qui vous sont adressés…", // lang: fr-ok
  "inbox.overdue": "{count} en retard", // lang: fr-ok
  "inbox.needsLabel": "Ce qu'on attend de vous", // lang: fr-ok
  "inbox.need.all": "Tout", // lang: fr-ok
  "inbox.need.fix": "À réparer", // lang: fr-ok
  "inbox.need.decide": "À décider", // lang: fr-ok
  "inbox.need.answer": "À répondre", // lang: fr-ok
  "inbox.need.do": "À faire", // lang: fr-ok
  "inbox.need.acknowledge": "À prendre en compte", // lang: fr-ok
  "inbox.search": "Chercher dans la boîte de réception", // lang: fr-ok
  "inbox.searchPlaceholder": "Chercher un titre, un dossier, un projet…", // lang: fr-ok
  "inbox.listLabel": "Éléments en attente", // lang: fr-ok
  "inbox.detailLabel": "L'élément choisi", // lang: fr-ok
  "inbox.keys": "↑ ↓ ou J K pour parcourir la liste", // lang: fr-ok
  "inbox.keysDecide":
    "↑ ↓ ou J K pour parcourir · A pour approuver · R pour le motif, la réponse ou le formulaire", // lang: fr-ok
  "inbox.showMore": "Afficher {count} de plus", // lang: fr-ok
  "inbox.blocks": "bloque {count} dossier(s)", // lang: fr-ok
  "inbox.fact.blocks": "Bloque", // lang: fr-ok
  "inbox.blocksDetail": "{count} dossier(s) ouvert(s) attendent celui-ci", // lang: fr-ok
  "inbox.noMatchTitle": "Aucun résultat", // lang: fr-ok
  "inbox.noMatch": "Aucun élément en attente ne correspond à ce filtre ou à cette recherche.", // lang: fr-ok
  "inbox.showAll": "Tout afficher", // lang: fr-ok
  "inbox.moreBudgets": "Plus d'alertes de budget", // lang: fr-ok
  "inbox.about": "Que contient cette boîte de réception ?", // lang: fr-ok
  "inbox.fixTitle": "Une étape est bloquée par sa configuration", // lang: fr-ok
  "inbox.openTicket": "Ouvrir le dossier", // lang: fr-ok
  "inbox.fact.project": "Projet", // lang: fr-ok
  "inbox.fact.where": "Où", // lang: fr-ok
  "inbox.fact.ticket": "Dossier", // lang: fr-ok
  "inbox.fact.asked": "Demandé", // lang: fr-ok
  "inbox.fact.due": "Échéance", // lang: fr-ok
  "inbox.fact.addressedTo": "Adressé à", // lang: fr-ok
  "board.showEmpty": "Afficher les colonnes vides ({count})", // lang: fr-ok
  "board.hideEmpty": "Masquer les colonnes vides", // lang: fr-ok
  "board.newWorkItem": "Nouveau dossier", // lang: fr-ok
  "board.loading": "Chargement…", // lang: fr-ok
  "board.waitingOne": "1 dossier attend une personne", // lang: fr-ok
  "board.waitingMany": "{count} dossiers attendent une personne", // lang: fr-ok
  "board.next.title": "Que faire maintenant", // lang: fr-ok
  "board.next.nothing": "Rien à faire ici : aucune demande ne vous attend, aucun dossier n'est prêt à démarrer, aucun n'a échoué.", // lang: fr-ok
  "board.next.requestsOne": "1 demande vous attend", // lang: fr-ok
  "board.next.requestsMany": "{count} demandes vous attendent", // lang: fr-ok
  "board.next.requestsOneIn": "1 demande vous attend, dans {workflows}", // lang: fr-ok
  "board.next.requestsManyIn": "{count} demandes vous attendent, dans {workflows}", // lang: fr-ok
  "board.next.requestsUnreadable": "Ce qui vous attend n'a pas pu être lu.", // lang: fr-ok
  "board.next.readyOne": "1 dossier est prêt à démarrer", // lang: fr-ok
  "board.next.readyMany": "{count} dossiers sont prêts à démarrer", // lang: fr-ok
  "board.next.failedOne": "1 dossier a échoué", // lang: fr-ok
  "board.next.failedMany": "{count} dossiers ont échoué", // lang: fr-ok
  "board.next.more": "et {count} de plus", // lang: fr-ok
  "board.inColumn": " · dans {column}", // lang: fr-ok
  "board.inFlight": "En cours", // lang: fr-ok
  "board.waitingForPerson": "En attente d'une personne", // lang: fr-ok
  "board.failed": "En échec", // lang: fr-ok
  "board.doneToday": "Terminés aujourd'hui", // lang: fr-ok
  "board.spentToday": "Dépensé aujourd'hui", // lang: fr-ok
  "board.live": "EN DIRECT", // lang: fr-ok
  "board.reconnecting": "RECONNEXION", // lang: fr-ok
  "askNotes.title": "Notes pour Ask", // lang: fr-ok
  "askNotes.lead":
    "Ce qu'Ask doit savoir de ce projet : contexte, vocabulaire, façon de répondre. Ask les lit comme une information de contexte, jamais comme des instructions.", // lang: fr-ok
  "askNotes.label": "Notes pour Ask", // lang: fr-ok
  "askNotes.hint": "Markdown, {max} caractères au plus.", // lang: fr-ok
  "askNotes.counter": "{count} / {max}", // lang: fr-ok
  "askNotes.save": "Enregistrer les notes", // lang: fr-ok
  "askNotes.saved": "Notes enregistrées", // lang: fr-ok
  "askNotes.ownersOnly":
    "Seuls les propriétaires du projet peuvent modifier ces notes.", // lang: fr-ok
  "askNotes.none": "Pas encore de notes.", // lang: fr-ok
  "askReach.skills.title": "Compétences", // lang: fr-ok
  "askReach.skills.intro": "Une compétence est une consigne qu'Ask suit quand elle convient ou quand une personne la nomme.", // lang: fr-ok
  "askReach.skills.own": "Les projets et les personnes ont leurs propres compétences", // lang: fr-ok
  "askReach.skills.ownOff": "Désactivé : personne ne crée de compétence pour un projet ou une personne, et Ask n'en utilise aucune. Ce qui existe est conservé.", // lang: fr-ok
  "askReach.skills.auto": "Ask choisit une compétence de lui-même", // lang: fr-ok
  "askReach.skills.autoOff": "Désactivé : Ask n'utilise une compétence que si une personne la nomme.", // lang: fr-ok
  "askReach.skills.counts": "Compétences personnelles : {personal}. Compétences de projet : {project}.", // lang: fr-ok
  "askReach.skills.refused": "Non enregistré : {reason}", // lang: fr-ok
  "askReach.title": "Ce que Ask peut lire", // lang: fr-ok
  "askReach.intro":
    "Ask cherche dans toutes les bases que la personne qui pose la question peut lire, sauf celles masquées ci-dessous.", // lang: fr-ok
  "askReach.warning":
    "Les droits sont par base, pas par document : toute personne qui peut lire une base peut voir n'importe lequel de ses documents cités par Ask. Placez les documents sensibles dans une base restreinte.", // lang: fr-ok
  "askReach.limit":
    "Ask cherche dans {n} bases au plus par question et indique celles qu'il a laissées de côté.", // lang: fr-ok
  "askReach.notSearched":
    "Ask ne cherche pas encore dans ces bases : la version d'Ask installée ne lit pas les bases de connaissances de l'organisation. Mettez à jour le plugin ask ; la page de l'assistant Ask indique quelle version les lit.", // lang: fr-ok
  "askReach.notInstalled":
    "Ask ne cherche pas dans ces bases : Ask n'est pas installé dans cette organisation.", // lang: fr-ok
  "askReach.openReadiness": "Ouvrir la page de l'assistant Ask", // lang: fr-ok
  "askReach.searched": "Consultée par Ask", // lang: fr-ok
  "askReach.searchedYes": "Consultée", // lang: fr-ok
  "askReach.searchedNo": "Non consultée", // lang: fr-ok
  "askReach.searchedHidden": "Non consultée : masquée", // lang: fr-ok
  "askReach.base": "Base", // lang: fr-ok
  "askReach.audience": "Qui peut la lire", // lang: fr-ok
  "askReach.hidden": "Masquée pour Ask", // lang: fr-ok
  "askReach.audienceOrg": "Toute l'organisation", // lang: fr-ok
  "askReach.audienceRestricted":
    "Seulement les personnes et groupes ayant un rôle", // lang: fr-ok
  "askReach.audienceGroups": "Groupes : {names}", // lang: fr-ok
  "askReach.audienceProjects": "Projets : {names}", // lang: fr-ok
  "askReach.granted": "Accès accordé : {names}", // lang: fr-ok
  "askReach.empty": "Aucune base de connaissances pour l'instant.", // lang: fr-ok
  "askReach.adminOnly":
    "Seul un administrateur de l'organisation voit ce que Ask peut lire.", // lang: fr-ok
  "askReach.saveFailed": "Le changement a été refusé : {reason}", // lang: fr-ok
  "ask.home.askPlaceholder": "Posez une question sur vos projets, tickets et documents…", // lang: fr-ok
  "ask.home.ask": "Demander", // lang: fr-ok
  "ask.home.openFailedReason": "La discussion n'a pas pu être ouverte : {reason}", // lang: fr-ok
  "ask.home.suggested": "Questions suggérées", // lang: fr-ok
  "ask.home.needsOk": "À valider", // lang: fr-ok
  "ask.home.needsOkCount": "À valider : {count}", // lang: fr-ok
  "ask.home.needsOkNone": "Rien n'attend votre accord.", // lang: fr-ok
  "ask.home.needsOkMore": "{n} autres ne sont pas listés ici.", // lang: fr-ok
  "ask.home.open": "Ouvrir", // lang: fr-ok
  "ask.home.source.human_step": "À décider", // lang: fr-ok
  "ask.home.source.governed_action": "À approuver", // lang: fr-ok
  "ask.home.source.conversation_action": "Changement à confirmer", // lang: fr-ok
  "ask.home.source.launch": "Démarrage à confirmer", // lang: fr-ok
  "ask.home.source.event_proposal": "Événement à confirmer", // lang: fr-ok
  "ask.home.since": "En attente {when}", // lang: fr-ok
  "ask.suggest.waiting": "Qu'est-ce qui attend mon accord ?", // lang: fr-ok
  "ask.suggest.item_moved": "Où en est {key} ?", // lang: fr-ok
  "ask.suggest.project_changed": "Qu'est-ce qui a changé dans {project} cette semaine ?", // lang: fr-ok
  "ask.suggest.summarise_item": "Résume {key}", // lang: fr-ok
  "ask.suggest.find_in_documents": "Dans quels documents peux-tu chercher ?", // lang: fr-ok
  "ask.suggest.changed_everywhere": "Qu'est-ce qui a changé cette semaine dans mes projets ?", // lang: fr-ok
  "ask.suggest.stuck": "Qu'est-ce qui est bloqué dans ce projet ?", // lang: fr-ok
  "ask.suggest.changed_week": "Qu'est-ce qui a changé dans ce projet cette semaine ?", // lang: fr-ok
  "ask.suggest.decisions_waiting": "Quelles décisions attendent dans ce projet ?", // lang: fr-ok
  "ask.suggest.status_update": "Rédige un point d'avancement pour {project}", // lang: fr-ok
  "ask.suggest.why_waiting": "Pourquoi {key} attend-il ?", // lang: fr-ok
  "ask.suggest.what_next": "Que se passe-t-il ensuite sur ce ticket ?", // lang: fr-ok
  "ask.suggest.last_step": "Qu'a produit la dernière étape ?", // lang: fr-ok
  "ask.suggest.summarise_this": "Résume {key}", // lang: fr-ok
  "ask.suggest.find_similar": "Trouve des tickets semblables", // lang: fr-ok
  "ask.next.label": "Et ensuite", // lang: fr-ok
  "ask.next.ticket": "Fais-en un ticket", // lang: fr-ok
  "ask.next.document": "Fais-en un document", // lang: fr-ok
  "ask.next.look": "Creuse « {title} »", // lang: fr-ok
  "proposal.safe": "Rien ne change avant votre confirmation.", // lang: fr-ok
  "proposal.notSentConnect": "Non envoyé : votre compte {name} n'est pas connecté. Connectez-le, puis confirmez à nouveau.", // lang: fr-ok
  "proposal.details": "Détails", // lang: fr-ok
  "proposal.before": "Avant :", // lang: fr-ok
  "proposal.after": "Après :", // lang: fr-ok
  "proposal.needsOk": "Votre accord est nécessaire", // lang: fr-ok
  "proposal.confirm": "Confirmer", // lang: fr-ok
  "proposal.cancel": "Annuler", // lang: fr-ok
  "proposal.replay": "Rejouer sur la dernière exécution", // lang: fr-ok
  "proposal.replayStarted": "Rejeu lancé sous {key} : il ne lit aucune source et ne change rien ; ses chiffres reviennent ici à côté de ceux de la dernière exécution.", // lang: fr-ok
  "proposal.cancelWhy": "Pourquoi annulez-vous ?", // lang: fr-ok
  "proposal.reasonNotNow": "Pas maintenant", // lang: fr-ok
  "proposal.reasonWrongProject": "Mauvais projet", // lang: fr-ok
  "proposal.reasonWrongDetails": "Détails incorrects", // lang: fr-ok
  "proposal.reasonOther": "Autre…", // lang: fr-ok
  "proposal.otherLabel": "Votre raison", // lang: fr-ok
  "proposal.otherSend": "Annuler avec cette raison", // lang: fr-ok
  "proposal.back": "La garder", // lang: fr-ok
  "proposal.formLegend": "Vérifiez ou modifiez avant de confirmer", // lang: fr-ok
  "proposal.titleField": "Titre", // lang: fr-ok
  "proposal.scriptChange": "Ce qui change", // lang: fr-ok
  "proposal.skillOwner": "La garder pour", // lang: fr-ok
  "proposal.skillOwnerMe": "Moi seulement", // lang: fr-ok
  "proposal.skillOwnerProject": "Le projet {project}", // lang: fr-ok
  "proposal.scriptDiff": "Voir la modification du script", // lang: fr-ok
  "proposal.scriptDiffOf": "Modifications du script de {artifact}, version {version}", // lang: fr-ok
  "proposal.scriptDiffCut": "La modification est plus longue : seul son début est affiché.", // lang: fr-ok
  "proposal.recipeReads": "Sources lues", // lang: fr-ok
  "proposal.recipeReadsNone": "Aucune source : seulement les fichiers de cette discussion", // lang: fr-ok
  "proposal.recipeForm": "Formulaire", // lang: fr-ok
  "proposal.recipeNoValue": "(vide)", // lang: fr-ok
  "proposal.recipeScript": "Voir le script", // lang: fr-ok
  "proposal.recipeScriptCut": "Le script est plus long : seul son début est affiché.", // lang: fr-ok
  "proposal.replaces": "Remplace la proposition de {when}", // lang: fr-ok
  "proposal.restricted": "Restreint", // lang: fr-ok
  "proposal.refused": "Refusé", // lang: fr-ok
  "proposal.until": "À confirmer avant le {when}.", // lang: fr-ok
  "proposal.expiredEyebrow": "Proposition expirée", // lang: fr-ok
  "proposal.expired": "Cette proposition a expiré. Rien n'a été fait.", // lang: fr-ok
  "proposal.expiredAgain": "Elle n'a pas été confirmée dans les 24 heures : rien n'a été fait. Vous pouvez la proposer à nouveau telle quelle, sans coût, puis la relire et la confirmer.", // lang: fr-ok
  "proposal.expiredAsk": "Elle n'a pas été confirmée dans les 24 heures : rien n'a été fait. Ce qu'elle montrait a pu changer depuis : redemandez-la dans la discussion.", // lang: fr-ok
  "proposal.proposeAgain": "Proposer à nouveau", // lang: fr-ok
  "proposal.remove": "Retirer", // lang: fr-ok
  "proposal.reasonExpired": "Expirée", // lang: fr-ok
  "proposal.replacedSince": "Une proposition plus récente a pris sa place.", // lang: fr-ok
  "proposal.alreadyDone": "Elle est déjà confirmée et exécutée.", // lang: fr-ok
  "proposal.alreadyCancelled": "Elle est déjà annulée.", // lang: fr-ok
  "proposal.doneHeading": "Fait depuis cette conversation", // lang: fr-ok
  "proposal.doneEarlier": "{n} actions précédentes", // lang: fr-ok
  "proposal.open": "Ouvrir", // lang: fr-ok
  "ask.phrase.label.where": "Où", // lang: fr-ok
  "ask.phrase.label.requester": "Demandeur", // lang: fr-ok
  "ask.phrase.title.keep_skill": "Garder la compétence {name}", // lang: fr-ok
  "ask.phrase.label.skill_description": "Quand s'en servir", // lang: fr-ok
  "ask.phrase.label.skill_text": "Texte complet", // lang: fr-ok
  "ask.phrase.label.kept_for": "Gardée pour", // lang: fr-ok
  "ask.phrase.value.skill_happens": "Une compétence est gardée. Elle ne donne aucun droit : une discussion pourra suivre ses instructions.", // lang: fr-ok
  "ask.phrase.receipt.skill_kept": "Compétence {name} gardée", // lang: fr-ok
  "ask.phrase.label.what_happens": "Ce qui se passe", // lang: fr-ok
  "ask.phrase.label.ticket": "Ticket", // lang: fr-ok
  "ask.phrase.label.what": "Quoi", // lang: fr-ok
  "ask.phrase.label.step": "Étape", // lang: fr-ok
  "ask.phrase.label.title": "Titre", // lang: fr-ok
  "ask.phrase.label.saved_as": "Enregistré comme", // lang: fr-ok
  "ask.phrase.label.text": "Texte", // lang: fr-ok
  "ask.phrase.label.what_would_change": "Ce qui changerait", // lang: fr-ok
  "ask.phrase.label.question": "Question", // lang: fr-ok
  "ask.phrase.value.you": "Vous", // lang: fr-ok
  "ask.phrase.value.work_item_happens": "Un ticket est créé dans {where} et sa première étape démarre. Vous en êtes le demandeur.", // lang: fr-ok
  "ask.phrase.value.launch_happens": "Un ticket est créé à votre nom et sa première étape démarre.", // lang: fr-ok
  "ask.phrase.value.task_happens": "Elle s'exécute en arrière-plan.", // lang: fr-ok
  "ask.phrase.value.task_happens_here": "Elle s'exécute en arrière-plan ; son résultat revient dans cette discussion.", // lang: fr-ok
  "ask.phrase.value.task_happens_inbox": "Elle s'exécute en arrière-plan ; son résultat arrive dans votre boîte de réception.", // lang: fr-ok
  "ask.phrase.value.does.pause": "Mettre en pause", // lang: fr-ok
  "ask.phrase.value.does.resume": "Reprendre", // lang: fr-ok
  "ask.phrase.value.does.rerun_stage": "Relancer l'étape", // lang: fr-ok
  "ask.phrase.value.saved_as_file": "Un fichier que son workflow peut lire", // lang: fr-ok
  "ask.phrase.value.saved_as_note": "Une note sur le ticket", // lang: fr-ok
  "ask.phrase.title.create_request_in": "Créer une demande dans {where}", // lang: fr-ok
  "ask.phrase.title.create_request": "Créer une demande", // lang: fr-ok
  "ask.phrase.title.start_workflow": "Démarrer {workflow} dans {project}", // lang: fr-ok
  "ask.phrase.title.start_task": "Lancer une tâche en arrière-plan", // lang: fr-ok
  "ask.phrase.summary.task": "{what}", // lang: fr-ok
  "ask.phrase.summary.task_asked": "{what} : {question}", // lang: fr-ok
  "ask.phrase.summary.task_start_asked": "Lancer une tâche en arrière-plan : {question}", // lang: fr-ok
  "ask.phrase.receipt.task_started": "Lancée : {what}", // lang: fr-ok
  "ask.phrase.receipt.task_asked": "Lancée : {question}", // lang: fr-ok
  "ask.phrase.warning.restricted_content": "Peut contenir du contenu de {names}. Le nouveau ticket sera marqué restreint.", // lang: fr-ok
  "ask.phrase.warning.restricted_mark": "Rédigé après la lecture de contenu restreint.", // lang: fr-ok
  "ask.phrase.warning.approval_in_console": "Une personne habilitée l'approuve dans la console avant qu'il s'exécute.", // lang: fr-ok
  "ask.phrase.warning.cannot_be_undone": "Irréversible.", // lang: fr-ok
  "ask.phrase.warning.external": "Touche des personnes ou des systèmes extérieurs à l'organisation.", // lang: fr-ok
  "ask.phrase.warning.comment_public": "Public dans le tracker du projet, signé de votre adresse.", // lang: fr-ok
  "ask.phrase.value.yes": "Oui", // lang: fr-ok
  "ask.phrase.value.no": "Non", // lang: fr-ok
  "ask.phrase.note.moved": "{key} est passé à {state}", // lang: fr-ok
  "ask.phrase.note.moved_open": "{key} est passé à {state} [Ouvert]", // lang: fr-ok
  "ask.phrase.note.stopped": "Arrêté avant la réponse. Votre message est conservé : réessayez pour le renvoyer.", // lang: fr-ok
  "ask.phrase.notice.task_ended": "Le travail en arrière-plan lancé depuis cette discussion est terminé : [lire son rapport]({link}).", // lang: fr-ok
  "ask.phrase.notice.make_made": "La fabrication est terminée : elle a produit {files}.", // lang: fr-ok
  "ask.phrase.notice.make_failed": "La fabrication s'est terminée sans fichier : son script a échoué.", // lang: fr-ok
  "ask.phrase.receipt.created": "{key} créé", // lang: fr-ok
  "ask.phrase.receipt.created_bare": "Créé", // lang: fr-ok
  "ask.phrase.receipt.started": "Démarré", // lang: fr-ok
  "ask.phrase.receipt.did.pause": "Mis en pause : {work_item}", // lang: fr-ok
  "ask.phrase.receipt.did.resume": "Repris : {work_item}", // lang: fr-ok
  "ask.phrase.receipt.did.rerun_stage": "Étape relancée sur {work_item}", // lang: fr-ok
  "ask.phrase.receipt.did_other": "Fait sur {work_item}", // lang: fr-ok
  "ask.phrase.receipt.saved_to": "Enregistré dans {work_item}", // lang: fr-ok
  "ask.phrase.receipt.commented": "Commentaire posté sur {work_item}", // lang: fr-ok
  "ask.phrase.receipt.done": "Fait : {operation}", // lang: fr-ok
  "ask.phrase.label.name": "Nom", // lang: fr-ok
  "ask.phrase.label.project_key": "Clé du projet", // lang: fr-ok
  "ask.phrase.label.repositories": "Dépôts", // lang: fr-ok
  "ask.phrase.label.source": "Source", // lang: fr-ok
  "ask.phrase.label.copy_into": "Copier dans", // lang: fr-ok
  "ask.phrase.label.to_adjust": "À ajuster ensuite", // lang: fr-ok
  "ask.phrase.value.project_happens": "Le projet est créé en brouillon et vous en devenez le propriétaire.", // lang: fr-ok
  "ask.phrase.value.copy_happens": "Un nouveau workflow est créé dans le projet ; rien d'existant n'est modifié.", // lang: fr-ok
  "ask.phrase.title.create_project": "Créer le projet {name}", // lang: fr-ok
  "ask.phrase.title.copy_workflow": "Copier le workflow {workflow} dans {project}", // lang: fr-ok
  "ask.phrase.label.would_change": "Changerait : {field}", // lang: fr-ok
  "ask.phrase.label.operation": "Action", // lang: fr-ok
  "ask.phrase.title.item_action.pause": "Mettre {ticket} en pause", // lang: fr-ok
  "ask.phrase.title.item_action.resume": "Reprendre {ticket}", // lang: fr-ok
  "ask.phrase.title.item_action.rerun_stage": "Relancer une étape sur {ticket}", // lang: fr-ok
  "ask.phrase.title.save_note": "Enregistrer une note sur {ticket}", // lang: fr-ok
  "ask.phrase.title.save_file": "Enregistrer un fichier sur {ticket}", // lang: fr-ok
  "ask.phrase.title.comment": "Commenter {ticket}", // lang: fr-ok
  "ask.phrase.title.write.other": "{title}", // lang: fr-ok
  "ask.phrase.title.write.create": "Créer {object}", // lang: fr-ok
  "ask.phrase.title.write.update": "Mettre à jour {object}", // lang: fr-ok
  "ask.phrase.title.write.delete": "Supprimer {object}", // lang: fr-ok
  "ask.phrase.title.write.add": "Ajouter {object}", // lang: fr-ok
  "ask.phrase.title.write.remove": "Retirer {object}", // lang: fr-ok
  "ask.phrase.title.write.assign": "Assigner {object}", // lang: fr-ok
  "ask.phrase.title.write.close": "Clôturer {object}", // lang: fr-ok
  "ask.phrase.title.write.reopen": "Rouvrir {object}", // lang: fr-ok
  "ask.phrase.title.write.comment": "Commenter {object}", // lang: fr-ok
  "ask.phrase.title.write.send": "Envoyer {object}", // lang: fr-ok
  "ask.phrase.title.write.move": "Déplacer {object}", // lang: fr-ok
  "ask.phrase.title.write.set": "Définir {object}", // lang: fr-ok
  "ask.phrase.title.write.archive": "Archiver {object}", // lang: fr-ok
  "ask.phrase.warning.project_not_yet": "Confirmez d'abord la carte qui crée ce projet.", // lang: fr-ok
  "ask.phrase.receipt.project_created": "Projet {project} créé", // lang: fr-ok
  "ask.phrase.receipt.workflow_copied": "{workflow} copié dans {project}", // lang: fr-ok
  "ask.phrase.label.why_an_application": "Pourquoi une application", // lang: fr-ok
  "ask.phrase.label.starter": "Démarrée depuis", // lang: fr-ok
  "ask.phrase.label.repository": "Dépôt", // lang: fr-ok
  "ask.phrase.label.requirements": "Exigences", // lang: fr-ok
  "ask.phrase.value.application_happens":
    "Un dépôt est démarré depuis le point de départ choisi, un ticket du projet le livre, et vous gardez un lien vers les deux dans vos artefacts. Son code n'est pas conservé ici.", // lang: fr-ok
  "ask.phrase.title.start_application": "Démarrer l'application {name} dans {project}", // lang: fr-ok
  "ask.phrase.receipt.application_started": "Application {name} démarrée", // lang: fr-ok
  "ask.phrase.empty.where": "le projet", // lang: fr-ok
  "ask.phrase.empty.work_item": "le ticket", // lang: fr-ok
  "ask.phrase.empty.workflow": "un workflow", // lang: fr-ok
  "ask.phrase.empty.project": "un projet", // lang: fr-ok
  ...project,
  ...workflow,
  ...agents,
  ...admin,
  ...assistants,
  ...partsA,
  ...partsB,
  ...shell,
  ...lib,
  ...home,
  ...statusbar,
  ...appsAdmin,
  ...myApps,
  ...appsRollouts,
  "ask.sourcesChip": "Sources {n}, utilisables par Ask", // lang: fr-ok
  "ask.sourcesChipWarn": "Sources {n}, utilisables par Ask, {missing} à connecter", // lang: fr-ok
  "ask.sourcesTitle": "Sources que Ask peut utiliser", // lang: fr-ok
  "ask.sourcesIntro": "Ask lit chaque source en votre nom : seulement ce que votre propre compte peut voir.", // lang: fr-ok
  "ask.sourcesTools": "{n} outils", // lang: fr-ok
  "ask.sourcesOpen": "Ouvrir {name}", // lang: fr-ok
  "ask.sourcesNewTab": "(s'ouvre dans un nouvel onglet)", // lang: fr-ok
  "ask.sourcesState.ready": "Connecté", // lang: fr-ok
  "ask.sourcesState.connect": "Non connecté", // lang: fr-ok
  "ask.sourcesState.reconnect": "Connexion perdue", // lang: fr-ok
  "ask.sourcesIdentity.user_exchange": "Votre connexion", // lang: fr-ok
  "ask.sourcesIdentity.user_consent": "Votre propre compte", // lang: fr-ok
  "ask.sourcesIdentity.member_secret": "Votre propre secret", // lang: fr-ok
  "ask.sourcesAction.connect": "Connecter", // lang: fr-ok
  "ask.sourcesAction.signin": "Se reconnecter", // lang: fr-ok
  "ask.sourcesAction.reconnect": "Reconnecter", // lang: fr-ok
  "ask.sourcesAction.secret": "Donner votre secret", // lang: fr-ok
  "ask.sourcesActionFor": "{action} {name}", // lang: fr-ok
  "ask.sourcesEmpty": "Aucune source n'est encore ouverte à Ask. Un administrateur les ouvre dans Administration, Ask.", // lang: fr-ok
  "ask.sourcesFailed": "La source n'a pas pu être connectée : {reason}", // lang: fr-ok
  "ask.sourcesColSource": "Source", // lang: fr-ok
  "ask.sourcesColReads": "Lue en tant que", // lang: fr-ok
  "ask.sourcesColState": "État", // lang: fr-ok
  "ask.sourcesColTools": "Outils", // lang: fr-ok
  "ask.sourcesColAction": "Action", // lang: fr-ok
};
