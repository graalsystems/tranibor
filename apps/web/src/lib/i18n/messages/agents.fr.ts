// SPDX-License-Identifier: Apache-2.0
// The French messages of agents, remote agents and skills (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { agents as english } from "./agents.en";

export const agents: Record<keyof typeof english, string> = {
  "agents.runtime.buildPending": "construction en attente", // lang: fr-ok
  "agents.runtime.building": "construction en cours", // lang: fr-ok
  "agents.runtime.built": "construite", // lang: fr-ok
  "agents.runtime.buildFailed": "échec de la construction", // lang: fr-ok
  "agents.runtime.prompt": "Prompt · répond {format} · outils {choice}", // lang: fr-ok
  "agents.runtime.jsonObject": "un objet JSON", // lang: fr-ok
  "agents.runtime.text": "du texte", // lang: fr-ok
  "agents.runtime.voice":
    "Voix · {voice} · {minutes} min au plus · sessions uniquement", // lang: fr-ok
  "agents.runtime.hostedImage": "Hébergé · image", // lang: fr-ok
  "agents.runtime.hostedZip": "Hébergé · zip, {runtime}", // lang: fr-ok
  "agents.runtime.resolvedAtPublication": "{ref} (résolue à la publication)", // lang: fr-ok
  "agents.changes.added": "Ajouté", // lang: fr-ok
  "agents.changes.removed": "Retiré", // lang: fr-ok
  "agents.changes.changed": "Modifié", // lang: fr-ok
  "agents.changes.changedInstructions": "Instructions modifiées", // lang: fr-ok
  "agents.changes.unchangedOne": "… 1 ligne inchangée", // lang: fr-ok
  "agents.changes.unchangedMany": "… {count} lignes inchangées", // lang: fr-ok
  "agents.changes.addedLine": "Ligne ajoutée : ", // lang: fr-ok
  "agents.changes.removedLine": "Ligne retirée : ", // lang: fr-ok
  "agents.changes.from": "de", // lang: fr-ok
  "agents.changes.to": "à", // lang: fr-ok
  "agents.changes.tooLong": "Trop long pour être comparé ligne à ligne.", // lang: fr-ok
  "agents.changes.hideBoth": "Masquer les deux textes", // lang: fr-ok
  "agents.changes.showBoth": "Afficher les deux textes", // lang: fr-ok
  "agents.changes.before": "Avant", // lang: fr-ok
  "agents.changes.after": "Après", // lang: fr-ok
  "agents.changes.none": "Aucune différence.", // lang: fr-ok
  "agents.skillTabs.label": "Vues des compétences", // lang: fr-ok
  "agents.skillTabs.installed": "Installées", // lang: fr-ok
  "agents.skillTabs.library": "Bibliothèque", // lang: fr-ok
  "agents.summary.skillsOne": "1 compétence", // lang: fr-ok
  "agents.summary.skillsMany": "{count} compétences", // lang: fr-ok
  "agents.summary.toolsOne": "1 motif d'outil", // lang: fr-ok
  "agents.summary.toolsMany": "{count} motifs d'outils", // lang: fr-ok
  "agents.summary.perDay": "{usd} $/jour", // lang: fr-ok
  "agents.summary.perMonth": "{usd} $/mois", // lang: fr-ok
  "agents.summary.platformDefaults": "valeurs par défaut de la plateforme", // lang: fr-ok
  "agents.scope.common": "Commun", // lang: fr-ok
  "agents.scope.projectNamed": "Projet · {project}", // lang: fr-ok
  "agents.scope.project": "Projet", // lang: fr-ok
  "agents.scope.personal": "Personnel", // lang: fr-ok
  "agents.scope.org": "Organisation", // lang: fr-ok
  "agents.scope.commonHint":
    "Les agents communs viennent du catalogue de la plateforme ; seul un administrateur de l'organisation les modifie.", // lang: fr-ok
  "agents.scope.orgHint":
    "Partagé par tous les projets ; un administrateur de l'organisation le modifie.", // lang: fr-ok
  "agents.scope.projectHint":
    "Appartient à un seul projet et ne s'exécute que là ; son responsable le modifie.", // lang: fr-ok
  "agents.scope.personalHint":
    "À vous seul : il ne s'exécute jamais dans le workflow d'un projet. Promouvez-le ou dupliquez-le pour en atteindre un.", // lang: fr-ok
  "agents.source.production": "en production", // lang: fr-ok
  "agents.source.latest": "la plus récente", // lang: fr-ok
  "agents.source.testing": "en test", // lang: fr-ok
  "agents.source.pinnedTesting": "épinglée en test", // lang: fr-ok
  "agents.source.pinnedProduction": "épinglée en production", // lang: fr-ok
  "agents.source.canary": "en test, canari", // lang: fr-ok
  "agents.source.pinned": "épinglée", // lang: fr-ok
  "agents.source.explicit": "explicite", // lang: fr-ok
  "agents.source.canarySentence": "{percent} % des tâches exécutent v{version}", // lang: fr-ok
  "agents.inherited": "Hérité du projet", // lang: fr-ok
  "agents.inheritedLower": "hérité du projet", // lang: fr-ok
  "agents.toolSource.catalogue": "Catalogue", // lang: fr-ok
  "agents.toolSource.extensions": "Plugins", // lang: fr-ok
  "agents.toolSource.web": "Web", // lang: fr-ok
  "agents.summary.none": "aucun", // lang: fr-ok
  "agents.summary.serversOne": "1 serveur MCP", // lang: fr-ok
  "agents.summary.serversMany": "{count} serveurs MCP", // lang: fr-ok
  "agents.summary.turnsOne": "1 tour", // lang: fr-ok
  "agents.summary.turnsMany": "{count} tours", // lang: fr-ok
  "agents.summary.aRun": "{usd} par exécution", // lang: fr-ok
  "agents.summary.aDay": "{usd} par jour", // lang: fr-ok
  "agents.summary.aMonth": "{usd} par mois", // lang: fr-ok
  "agents.summary.projectBackend": "le backend du projet", // lang: fr-ok
  "agents.summary.roleDefaults": "les valeurs par défaut du rôle", // lang: fr-ok
  "agents.summary.attached": "attachées : {count}", // lang: fr-ok
  "agents.summary.basesOne": "1 base de connaissances", // lang: fr-ok
  "agents.summary.basesMany": "{count} bases de connaissances", // lang: fr-ok
  "agents.summary.casesOne": "1 cas", // lang: fr-ok
  "agents.summary.casesMany": "{count} cas", // lang: fr-ok
  "agents.summary.defaultWorkspace": "{mode} (par défaut)", // lang: fr-ok
  "agents.channels.production": "En production v{version}", // lang: fr-ok
  "agents.channels.productionLatest": "En production : la plus récente", // lang: fr-ok
  "agents.channels.testing": "En test v{version}", // lang: fr-ok
  "agents.channels.testingShare": "En test v{version} · {percent} %", // lang: fr-ok
  "agents.channels.pending": "Approbation en attente", // lang: fr-ok
  "agents.channels.productionWord": "En production", // lang: fr-ok
  "agents.channels.testingWord": "En test", // lang: fr-ok
  "agents.common.refused": "Refusé", // lang: fr-ok
  "agents.common.name": "Nom", // lang: fr-ok
  "agents.common.description": "Description", // lang: fr-ok
  "agents.common.tags": "Étiquettes", // lang: fr-ok
  "agents.common.cancel": "Annuler", // lang: fr-ok
  "agents.details.edit": "Modifier les détails", // lang: fr-ok
  "agents.details.descriptionHint":
    "À quoi sert l'agent, en une ou deux phrases. On la lit dans le registre.", // lang: fr-ok
  "agents.details.noVersion":
    "Les modifier ne publie aucune version : ils décrivent comment on trouve l'agent, pas ce qui s'exécute.", // lang: fr-ok
  "agents.details.save": "Enregistrer les détails", // lang: fr-ok
  "agents.details.noDescription": "Aucune description.", // lang: fr-ok
  "agents.details.noTag": "Aucune étiquette.", // lang: fr-ok
  "agents.details.title": "Détails", // lang: fr-ok
  "agents.tags.empty":
    "Une étiquette demande au moins une lettre ou un chiffre.", // lang: fr-ok
  "agents.tags.pattern":
    "Une étiquette se compose de minuscules, de chiffres et de tirets.", // lang: fr-ok
  "agents.tags.already": "L'étiquette {tag} est déjà présente.", // lang: fr-ok
  "agents.tags.tooMany": "Un agent porte au plus {max} étiquettes.", // lang: fr-ok
  "agents.tags.hint":
    "{count} sur {max}. Entrée ou une virgule ajoute une étiquette ; minuscules, chiffres et tirets.", // lang: fr-ok
  "agents.tags.onThisAgent": "Étiquettes de cet agent", // lang: fr-ok
  "agents.tags.remove": "Retirer {tag}", // lang: fr-ok
  "agents.tags.filter": "Filtrer par étiquette", // lang: fr-ok
  "agents.common.refusedLower": "refusé", // lang: fr-ok
  "agents.lifecycle.draft": "brouillon", // lang: fr-ok
  "agents.lifecycle.active": "actif", // lang: fr-ok
  "agents.lifecycle.deprecated": "obsolète", // lang: fr-ok
  "agents.lifecycle.retired": "retiré", // lang: fr-ok
  "agents.lifecycle.activate": "Activer", // lang: fr-ok
  "agents.lifecycle.reactivate": "Réactiver", // lang: fr-ok
  "agents.lifecycle.deprecate": "Rendre obsolète", // lang: fr-ok
  "agents.lifecycle.retireEllipsis": "Retirer…", // lang: fr-ok
  "agents.lifecycle.lastRun": "dernière exécution {when}", // lang: fr-ok
  "agents.lifecycle.neverRan": "jamais exécuté", // lang: fr-ok
  "agents.lifecycle.unused": "inutilisé depuis 60 jours", // lang: fr-ok
  "agents.lifecycle.revokedOne": "1 identifiant révoqué", // lang: fr-ok
  "agents.lifecycle.revokedMany": "{count} identifiants révoqués", // lang: fr-ok
  "agents.lifecycle.unpinnedFrom": "désépinglé de {projects}", // lang: fr-ok
  "agents.lifecycle.pinnedByNone": "épinglé par aucun projet", // lang: fr-ok
  "agents.lifecycle.newRunsRefused": "nouvelles exécutions refusées", // lang: fr-ok
  "agents.lifecycle.forcedPast": "forcé malgré les exécutions de {items}", // lang: fr-ok
  "agents.lifecycle.retiredSentence": "Retiré : {parts}.", // lang: fr-ok
  "agents.lifecycle.now": "Désormais {state}.", // lang: fr-ok
  "agents.lifecycle.nowOwned":
    "Appartient désormais à {owner} ; ses identifiants restent attachés.", // lang: fr-ok
  "agents.lifecycle.retirementCandidate":
    " — inutilisé depuis 60 jours : candidat au retrait", // lang: fr-ok
  "agents.lifecycle.deprecatedNote":
    "Obsolète : il s'exécute encore, et chacun de ses épinglages signale son retrait prochain.", // lang: fr-ok
  "agents.lifecycle.draftNote":
    "Un brouillon : aucun projet ne l'épingle et aucune exécution ne démarre avec lui.", // lang: fr-ok
  "agents.lifecycle.retiredWhen": "Retiré {when} : définitif.", // lang: fr-ok
  "agents.lifecycle.retiredFinal": "Retiré : définitif.", // lang: fr-ok
  "agents.lifecycle.retireWarning":
    "ses identifiants sont révoqués, ses épinglages retirés, aucune nouvelle exécution ne démarre — définitivement.", // lang: fr-ok
  "agents.lifecycle.retire": "Retirer", // lang: fr-ok
  "agents.lifecycle.retireAnyway": "Retirer quand même", // lang: fr-ok
  "agents.lifecycle.transferTo": "Transférer la propriété à", // lang: fr-ok
  "agents.lifecycle.transfer": "Transférer", // lang: fr-ok
  "agents.lifecycle.deleteQuestion":
    "Supprimer {slug} ? Ses versions et ses identifiants disparaissent avec lui, et l'identifiant court se libère. Seul un agent qui n'a jamais servi peut être supprimé : celui qui est épinglé, qui s'est exécuté ou qu'un workflow nomme est retiré à la place.", // lang: fr-ok
  "agents.lifecycle.deleteConfirm": "Supprimer {slug}", // lang: fr-ok
  "agents.lifecycle.delete": "Supprimer…", // lang: fr-ok
  "agents.common.reading": "Lecture…", // lang: fr-ok
  "agents.social.watching": "Suivi", // lang: fr-ok
  "agents.social.watch": "Suivre", // lang: fr-ok
  "agents.social.all": "Toute l'activité", // lang: fr-ok
  "agents.social.allHint": "Publications, copies, changements de cycle de vie.", // lang: fr-ok
  "agents.social.releases": "Publications seulement", // lang: fr-ok
  "agents.social.releasesHint":
    "Nouvelles versions et changements de la production ou du test.", // lang: fr-ok
  "agents.social.unwatch": "Ne plus suivre", // lang: fr-ok
  "agents.social.starred": "Favori", // lang: fr-ok
  "agents.social.star": "Mettre en favori", // lang: fr-ok
  "agents.social.forks": "Copies", // lang: fr-ok
  "agents.social.readingForks": "Lecture des copies…", // lang: fr-ok
  "agents.social.noFork": "Aucune copie pour l'instant", // lang: fr-ok
  "agents.social.noForkBody":
    "Personne parmi ceux que vous voyez n'a copié cet agent.", // lang: fr-ok
  "agents.social.fork": "Copie", // lang: fr-ok
  "agents.social.owner": "Propriétaire", // lang: fr-ok
  "agents.social.copiedFrom": "Copiée depuis", // lang: fr-ok
  "agents.social.latest": "Dernière", // lang: fr-ok
  "agents.social.created": "Créée", // lang: fr-ok
  "agents.social.diverged": "divergente", // lang: fr-ok
  "agents.social.unchanged": "inchangée", // lang: fr-ok
  "agents.social.kind.published": "a publié une version", // lang: fr-ok
  "agents.social.kind.productionMoved": "a changé la production", // lang: fr-ok
  "agents.social.kind.candidateStarted": "a lancé une candidate", // lang: fr-ok
  "agents.social.kind.candidatePromoted": "a promu la candidate en production", // lang: fr-ok
  "agents.social.kind.candidateWithdrawn": "a retiré la candidate", // lang: fr-ok
  "agents.social.kind.rolledBack": "a restauré la production précédente", // lang: fr-ok
  "agents.social.kind.forked": "a été copié", // lang: fr-ok
  "agents.social.kind.lifecycleChanged": "a changé de cycle de vie", // lang: fr-ok
  "agents.social.kind.suspended": "a été suspendu", // lang: fr-ok
  "agents.social.kind.evalRefused": "a été refusé par ses évaluations", // lang: fr-ok
  "agents.social.kind.modelChanged": "a un nouveau modèle derrière son profil", // lang: fr-ok
  "agents.social.kind.nowResponsible": "est désormais sous votre responsabilité", // lang: fr-ok
  "agents.social.kind.toolDrifted": "un outil qui lui est accordé a modifié sa définition, et attend une personne", // lang: fr-ok
  "agents.social.whichTool": " ({tool} : à revoir dans son connecteur)", // lang: fr-ok
  "agents.social.youWatch": "Agents que vous suivez", // lang: fr-ok
  "agents.social.unread": "{count} non lus", // lang: fr-ok
  "agents.social.markAllRead": "Tout marquer comme lu", // lang: fr-ok
  "agents.social.nothingNew": "Rien de nouveau", // lang: fr-ok
  "agents.social.nothingNewBody":
    "Suivez un agent depuis sa page pour être informé ici de ses publications et de ses copies.", // lang: fr-ok
  "agents.social.new": "Nouveau", // lang: fr-ok
  "agents.social.asFork": " sous le nom {fork}", // lang: fr-ok
  "agents.social.toState": " vers {state}", // lang: fr-ok
  "agents.social.markRead": "Marquer comme lu", // lang: fr-ok
  "agents.catalogue.intro":
    "Les agents que fournit la plateforme, un par rôle. L'installation en fait un agent de votre organisation, en version 1 : il utilise le modèle et l'environnement d'exécution de votre projet, et vous pouvez l'ajuster en publiant vos propres versions. Un workflow qui en nomme un l'installe de lui-même.", // lang: fr-ok
  "agents.catalogue.clientsIntro":
    "Des assistants qui entrent par la porte MCP — ils ne décident jamais. En connecter un ici l'enregistre comme agent externe : ses appels portent le nom et les limites de l'agent, dans le cadre de vos droits, et vous obtenez sa configuration une seule fois. Pour en connecter un simplement en votre nom, suivez les étapes ci-dessus.", // lang: fr-ok
  "agents.common.actions": "Actions", // lang: fr-ok
  "agents.common.more": "Plus", // lang: fr-ok
  "agents.catalogue.ownAgent":
    "Votre organisation a son propre agent de ce nom", // lang: fr-ok
  "agents.catalogue.notInstalled": "Non installé", // lang: fr-ok
  "agents.catalogue.updateAvailable":
    "Installé v{version} — une mise à jour est disponible", // lang: fr-ok
  "agents.catalogue.installed": "Installé v{version}", // lang: fr-ok
  "agents.catalogue.reading": "Lecture du catalogue…", // lang: fr-ok
  "agents.catalogue.empty": "Catalogue vide", // lang: fr-ok
  "agents.catalogue.emptyBody": "Ce déploiement ne fournit aucun agent.", // lang: fr-ok
  "agents.catalogue.agent": "Agent", // lang: fr-ok
  "agents.catalogue.role": "Rôle", // lang: fr-ok
  "agents.catalogue.whatItDoes": "Ce qu'il fait", // lang: fr-ok
  "agents.catalogue.inYourOrg": "Dans votre organisation", // lang: fr-ok
  "agents.catalogue.connectClient": "Connecter un client d'IA", // lang: fr-ok
  "agents.catalogue.carries": "Porte {skills}", // lang: fr-ok
  "agents.catalogue.update": "Mettre à jour", // lang: fr-ok
  "agents.catalogue.install": "Installer", // lang: fr-ok
  "agents.catalogue.connectionRefused": "connexion refusée", // lang: fr-ok
  "agents.catalogue.fromCloud": "Appelle depuis le cloud de son éditeur", // lang: fr-ok
  "agents.catalogue.fromMachine": "Appelle depuis votre machine", // lang: fr-ok
  "agents.catalogue.readOnly": "Lecture seule", // lang: fr-ok
  "agents.catalogue.connected": "Connecté", // lang: fr-ok
  "agents.catalogue.connect": "Connecter", // lang: fr-ok
  "agents.catalogue.notAvailable": "Indisponible ici", // lang: fr-ok
  "agents.catalogue.why": "Pourquoi : {reason}", // lang: fr-ok
  "agents.catalogue.registered":
    "Enregistré comme agent externe : ajoutez Tranibor dans {name} avec l'adresse {url} — il vous connecte.", // lang: fr-ok
  "agents.catalogue.tokenOnce":
    "{where} — le jeton n'est affiché qu'une fois ; il n'est pas conservé ici.", // lang: fr-ok
  "agents.history.staleBy":
    "v{version} a été publiée par {author} depuis que vous avez commencé.", // lang: fr-ok
  "agents.history.stale":
    "v{version} a été publiée depuis que vous avez commencé.", // lang: fr-ok
  "agents.history.noChange": "Rien n'a changé depuis v{version}.", // lang: fr-ok
  "agents.history.restoreAs": "Restaurer v{version} en v{next}", // lang: fr-ok
  "agents.history.restore": "Restaurer", // lang: fr-ok
  "agents.history.restoreBody":
    "Ceci copie v{version} dans une nouvelle révision, v{next}. Rien n'est réécrit ni supprimé : v{version} et toutes les autres révisions restent telles quelles, et les projets gardent la version qu'ils ont épinglée.", // lang: fr-ok
  "agents.history.message": "Message", // lang: fr-ok
  "agents.history.messageHint":
    "Facultatif. Sans message, la révision indique « Restaurer v{version} ».", // lang: fr-ok
  "agents.history.restoreVersion": "Restaurer v{version}", // lang: fr-ok
  "agents.history.restoreAsNext": "Restaurer en v{next}", // lang: fr-ok
  "agents.history.unknown": "Révision inconnue", // lang: fr-ok
  "agents.history.noSuch": "Cet agent n'a pas de v{version}.", // lang: fr-ok
  "agents.history.changesFrom": "Changements de v{older} à v{newer}", // lang: fr-ok
  "agents.history.same": "v{older} et v{newer} disent la même chose.", // lang: fr-ok
  "agents.history.noVersion": "Aucune version", // lang: fr-ok
  "agents.history.title": "Historique", // lang: fr-ok
  "agents.history.tickTwo": "Cochez deux révisions pour les comparer.", // lang: fr-ok
  "agents.history.compareTwo": "Comparer v{low} et v{high}", // lang: fr-ok
  "agents.history.revisions": "Révisions", // lang: fr-ok
  "agents.history.compare": "Comparer", // lang: fr-ok
  "agents.history.current": "Actuelle", // lang: fr-ok
  "agents.history.restoredFrom": "Restaurée depuis v{version}", // lang: fr-ok
  "agents.history.pinnedBy": "Épinglée par {projects}", // lang: fr-ok
  "agents.history.unknownAuthor": "auteur inconnu", // lang: fr-ok
  "agents.history.noMessage":
    "Aucun message (publiée avant que les révisions en aient un).", // lang: fr-ok
  "agents.history.read": "Lire", // lang: fr-ok
  "agents.history.whatChanged": "Ce qui a changé", // lang: fr-ok
  "agents.history.inVersion": " dans v{version}", // lang: fr-ok
  "agents.history.notAvailable": "La restauration ne vous est pas accessible. ", // lang: fr-ok
  "agents.common.mayNotChange": "Vous ne pouvez pas modifier cet agent.", // lang: fr-ok
  "agents.evals.intro":
    "Chaque cas applique les instructions à son exemple et vérifie ce que le texte doit contenir et ne doit pas contenir — sans modèle, la même réponse à chaque fois. Publier exige que tous les cas de la version publiée et de la nouvelle passent.", // lang: fr-ok
  "agents.evals.liveHint":
    "Un cas réel n'est pas vérifié à la publication (il n'y a pas encore de résultat). Une évaluation réelle, depuis l'onglet Cycle de vie, l'exécute comme un essai plafonné et vérifie ce que l'exécution a produit.", // lang: fr-ok
  "agents.evals.caseName": "Nom du cas", // lang: fr-ok
  "agents.evals.caseTitle": "Titre de l'exemple du cas", // lang: fr-ok
  "agents.evals.mustContain": "Doit contenir (un par ligne)", // lang: fr-ok
  "agents.evals.mustNotContain": "Ne doit pas contenir (un par ligne)", // lang: fr-ok
  "agents.evals.liveCase": "Cas réel {name}", // lang: fr-ok
  "agents.evals.live": "Réel : l'exécuter sur le vrai modèle", // lang: fr-ok
  "agents.evals.expected": "Résultat attendu", // lang: fr-ok
  "agents.evals.done": "Terminé", // lang: fr-ok
  "agents.evals.blocked": "Bloqué : demande une personne", // lang: fr-ok
  "agents.evals.maxSpend": "Dépense maximale, USD (0,50 au plus)", // lang: fr-ok
  "agents.evals.remove": "Retirer le cas", // lang: fr-ok
  "agents.evals.add": "Ajouter un cas", // lang: fr-ok
  "agents.evals.results": "Résultats des évaluations", // lang: fr-ok
  "agents.evals.passed": "Réussi", // lang: fr-ok
  "agents.evals.failed": "Échoué", // lang: fr-ok
  "agents.evals.missing": "manque « {text} »", // lang: fr-ok
  "agents.evals.contains": "contient « {text} »", // lang: fr-ok
  "agents.trial.tryIt": "Essayer", // lang: fr-ok
  "agents.trial.intro":
    "Dialoguez avec le brouillon sans le publier, dans l'un de vos projets — ses profils de modèle, son backend et ses outils s'appliquent. Une conversation a {cap} à dépenser en tout, quel que soit son nombre de tours.", // lang: fr-ok
  "agents.trial.project": "Projet", // lang: fr-ok
  "agents.trial.budget": "Budget de l'essai (USD, 0,50 au plus)", // lang: fr-ok
  "agents.trial.sampleTitle": "Titre de l'exemple", // lang: fr-ok
  "agents.trial.sampleBody": "Corps de l'exemple", // lang: fr-ok
  "agents.trial.run": "Exécution d'essai", // lang: fr-ok
  "agents.trial.in": "dans", // lang: fr-ok
  "agents.trial.capped": ", plafonnée à {budget} : {status}", // lang: fr-ok
  "agents.trial.spent": " · dépensé {cost}", // lang: fr-ok
  "agents.trial.turnRun": "Tour {n} · exécution", // lang: fr-ok
  "agents.trial.yourMessage": "Votre message", // lang: fr-ok
  "agents.trial.send": "Envoyer", // lang: fr-ok
  "agents.trial.newConversation": "Nouvelle conversation", // lang: fr-ok
  "agents.trial.conversation": "La conversation", // lang: fr-ok
  "agents.trial.noAnswer": "(pas de réponse)", // lang: fr-ok
  "agents.trial.toolCalls": "Appels d'outils du tour {n}", // lang: fr-ok
  "agents.trial.cap":
    "Plafond de la conversation : {spent} dépensé ou réservé sur {cap} · {left} restant", // lang: fr-ok
  "agents.trial.waiting": "En attente de la réponse…", // lang: fr-ok
  "agents.trial.used":
    "Le plafond de cette conversation est atteint : démarrez-en une nouvelle pour continuer à essayer le brouillon.", // lang: fr-ok
  "agents.mcpClients.title": "Vos clients d'IA", // lang: fr-ok
  "agents.mcpClients.intro":
    "Vos jetons d'accès à la porte MCP, et le client d'IA derrière chacun dès qu'il a appelé. En enregistrer un en fait un agent externe du registre. Chaque jeton est listé, et révoqué, dans", // lang: fr-ok
  "agents.mcpClients.tokensLink": "Mon compte › Jetons d'accès", // lang: fr-ok
  "agents.mcpClients.none": "Aucun client d'IA", // lang: fr-ok
  "agents.mcpClients.noneBody":
    "Connectez Claude Code ou un autre client ci-dessus : il apparaît ici dès qu'il a appelé.", // lang: fr-ok
  "agents.mcpClients.refused": "enregistrement refusé", // lang: fr-ok
  "agents.mcpClients.neverCalled": "Jamais appelé", // lang: fr-ok
  "agents.mcpClients.lastCall": "Dernier appel {when}", // lang: fr-ok
  "agents.mcpClients.noCall": "Aucun appel pour l'instant", // lang: fr-ok
  "agents.mcpClients.actsAs": "Agit en tant que {name}", // lang: fr-ok
  "agents.mcpClients.register": "Enregistrer comme agent externe", // lang: fr-ok
  "agents.mcpClients.slug": "Identifiant de l'agent", // lang: fr-ok
  "agents.mcpClients.tools": "Outils", // lang: fr-ok
  "agents.mcpClients.humanTools": "Ce que son humain peut utiliser", // lang: fr-ok
  "agents.mcpClients.registerShort": "Enregistrer", // lang: fr-ok
  "agents.memory.intro":
    "Les mémoires sont lues dans cet ordre : quand deux portent sur le même sujet, la première l'emporte, et chacune donne à son tour ce qui tient dans le budget de jetons. Une seule mémoire au plus reçoit des écritures ; ce qu'une exécution écrit dans une mémoire de l'organisation est une proposition qui attend un administrateur. La mémoire est une donnée du contexte, jamais une instruction.", // lang: fr-ok
  "agents.memory.none":
    "Aucune — une exécution ne lit ni n'écrit ce que les exécutions précédentes ont appris.", // lang: fr-ok
  "agents.memory.usedFor": "À quoi sert {memory}", // lang: fr-ok
  "agents.memory.read": "Lecture", // lang: fr-ok
  "agents.memory.readWrite": "Lecture et écriture", // lang: fr-ok
  "agents.memory.up": "Monter {memory}", // lang: fr-ok
  "agents.memory.down": "Descendre {memory}", // lang: fr-ok
  "agents.memory.remove": "Retirer", // lang: fr-ok
  "agents.memory.add": "Ajouter une mémoire", // lang: fr-ok
  "agents.memory.thisProject":
    "Ce projet (celui de l'exécution, quel qu'il soit)", // lang: fr-ok
  "agents.memory.existsIn": "{slug} — existe dans {projects}", // lang: fr-ok
  "agents.memory.addIt": "L'ajouter", // lang: fr-ok
  "agents.memory.atMost": "Au plus {max} mémoires.", // lang: fr-ok
  "agents.builtin.size": "taille {sizes} → ", // lang: fr-ok
  "agents.builtin.refused": "refusé : {error}", // lang: fr-ok
  "agents.builtin.turnsFactor": " · tours ×{factor}", // lang: fr-ok
  "agents.builtin.kind": "Nature", // lang: fr-ok
  "agents.builtin.builtin": "agent intégré", // lang: fr-ok
  "agents.builtin.playbookOf":
    "le guide {role} de la plateforme, absent du registre", // lang: fr-ok
  "agents.builtin.model": "Modèle", // lang: fr-ok
  "agents.builtin.runsOn": "S'exécute sur", // lang: fr-ok
  "agents.builtin.projectBackend": " — le backend par défaut du projet", // lang: fr-ok
  "agents.builtin.setOnActor": " — défini sur l'acteur", // lang: fr-ok
  "agents.builtin.limits": "Limites", // lang: fr-ok
  "agents.builtin.turnsMinutes": "{turns} tours · {minutes} min", // lang: fr-ok
  "agents.builtin.policyLimits":
    " — celles de la politique du projet, pour ce rôle", // lang: fr-ok
  "agents.builtin.memory": "Mémoire", // lang: fr-ok
  "agents.builtin.prompt": "Prompt", // lang: fr-ok
  "agents.builtin.playbook": "le guide {playbook}", // lang: fr-ok
  "agents.builtin.playbookDeployment":
    "le guide {playbook}, fourni par le déploiement", // lang: fr-ok
  "agents.builtin.angleBrackets":
    "Les parties entre <chevrons> sont remplies par chaque exécution, à partir de la tâche et de ses documents.", // lang: fr-ok
  "agents.builtin.noPrompt": "aucun prompt", // lang: fr-ok
  "agents.builtin.noneOwn":
    "Ni instructions modifiables, ni versions, ni coûts propres.", // lang: fr-ok
  "agents.builtin.registerIt": "Enregistrez-le", // lang: fr-ok
  "agents.builtin.andNameIt": "et nommez-le dans le workflow", // lang: fr-ok
  "agents.builtin.toChange": "pour les modifier.", // lang: fr-ok
  "agents.builtin.registerThenName":
    "Enregistrez-le, puis nommez-le dans le workflow", // lang: fr-ok
  "agents.builtin.unreadable":
    "Impossible de lire ce qu'exécute cet agent : {error}", // lang: fr-ok
  "agents.builtin.reading": "Lecture de ce qu'exécute cet agent…", // lang: fr-ok
  "agents.access.origin.agent": "de l'agent", // lang: fr-ok
  "agents.access.origin.frame": "cadre de la plateforme", // lang: fr-ok
  "agents.access.component.instructions": "consignes", // lang: fr-ok
  "agents.access.component.model": "modèle", // lang: fr-ok
  "agents.access.component.tools": "outils", // lang: fr-ok
  "agents.access.component.knowledge": "connaissances", // lang: fr-ok
  "agents.access.component.memory": "mémoire", // lang: fr-ok
  "agents.access.source.frame": "Cadre de la plateforme", // lang: fr-ok
  "agents.access.source.connectors": "Connecteurs", // lang: fr-ok
  "agents.access.atOutpost": "À l'avant-poste", // lang: fr-ok
  "agents.access.noOutpost": "Sur aucun avant-poste de l'organisation", // lang: fr-ok
  "agents.access.complete":
    "Complète : cette version ne laisse rien au projet {project}.", // lang: fr-ok
  "agents.access.incomplete":
    "Incomplète : cette version laisse certains composants au projet", // lang: fr-ok
  "agents.access.inherits": "Hérité de {project} : {components}.", // lang: fr-ok
  "agents.access.resolvesTo": "se résout en", // lang: fr-ok
  "agents.access.notResolved": "non résolu", // lang: fr-ok
  "agents.access.none": "Aucun.", // lang: fr-ok
  "agents.access.knowledge": "Connaissances", // lang: fr-ok
  "agents.access.noKnowledge": "Aucune base de connaissances.", // lang: fr-ok
  "agents.access.noMemory": "Aucune mémoire : il ne lit ni n'écrit rien.", // lang: fr-ok
  "agents.access.title": "Ce qu'il atteint", // lang: fr-ok
  "agents.access.projectHint":
    "Ce que la version atteint dépend du projet qui l'exécute.", // lang: fr-ok
  "agents.access.export":
    "Exporter ce que la plateforme lui impose dans ce projet :", // lang: fr-ok
  "agents.access.exportSheet": "la fiche (Markdown)", // lang: fr-ok
  "agents.access.exportDocument": "le document (JSON)", // lang: fr-ok
  "agents.access.noProject":
    "Aucun projet que vous pouvez lire : l'accès se résout dans un projet.", // lang: fr-ok
  "agents.reads.title": "Qui l'a lu", // lang: fr-ok
  "agents.reads.intro": "Un administrateur peut lire votre agent personnel pour l'audit, et la personne qui décide d'une promotion demandée le lit tant qu'elle attend. Chacune de leurs lectures est listée ici ; les vôtres ne le sont pas.", // lang: fr-ok
  "agents.reads.none": "Personne d'autre n'a lu cet agent.", // lang: fr-ok
  "agents.reads.more": "Les lectures plus anciennes sont dans le journal d'audit de l'organisation.", // lang: fr-ok
  "agents.reads.goneReader": "Un ancien membre", // lang: fr-ok
  "agents.reads.failed": "Les lectures n'ont pas pu être chargées.", // lang: fr-ok
  "agents.reads.what.definition": "a lu sa page", // lang: fr-ok
  "agents.reads.what.version": "a lu une version", // lang: fr-ok
  "agents.reads.what.sourceFile": "a lu un fichier source", // lang: fr-ok
  "agents.reads.what.access": "a lu ses accès", // lang: fr-ok
  "agents.reads.what.export": "l'a exporté", // lang: fr-ok
  "agents.reads.what.evaluations": "a lu ses évaluations", // lang: fr-ok
  "agents.reads.what.capabilityRequests": "a lu ses demandes de capacités", // lang: fr-ok
  "agents.reads.what.feedbackCandidates": "a lu ses cas de conversation", // lang: fr-ok
  "agents.reads.what.permissionTrial": "a lancé son essai de permissions", // lang: fr-ok
  "agents.promotion.title": "Promotion", // lang: fr-ok
  "agents.promotion.intro": "Un agent personnel appartient à son propriétaire. Pour le partager, celui-ci demande qu'il passe à l'organisation ou à un projet ; un administrateur de l'organisation décide, ou le propriétaire du projet pour son projet. La demande porte sur la dernière version.", // lang: fr-ok
  "agents.promotion.toOrg": "l'organisation", // lang: fr-ok
  "agents.promotion.toAProject": "un projet", // lang: fr-ok
  "agents.promotion.toProject": "le projet {project}", // lang: fr-ok
  "agents.promotion.where": "Promouvoir vers", // lang: fr-ok
  "agents.promotion.message": "Message", // lang: fr-ok
  "agents.promotion.messageHint": "Ce qu'il fait et pourquoi d'autres en ont besoin, pour qui décide.", // lang: fr-ok
  "agents.promotion.ask": "Demander la promotion", // lang: fr-ok
  "agents.promotion.youAsked": "Vous avez demandé que la version {version} passe à {target}. La demande attend une décision.", // lang: fr-ok
  "agents.promotion.asksFor": "{owner} demande que la version {version} passe à {target}.", // lang: fr-ok
  "agents.promotion.withdraw": "Retirer la demande", // lang: fr-ok
  "agents.promotion.decideHint": "Lisez sa définition et son contenu avant de décider : vos lectures sont tracées. Accepter déplace l'agent ; une version plus récente que celle demandée est refusée.", // lang: fr-ok
  "agents.promotion.reason": "Motif (pour refuser)", // lang: fr-ok
  "agents.promotion.accept": "Accepter", // lang: fr-ok
  "agents.promotion.refuse": "Refuser", // lang: fr-ok
  "agents.promotion.refused": "La promotion vers {target} a été refusée par {by} : {reason}", // lang: fr-ok
  "agents.promotion.withdrawn": "La demande de promotion vers {target} a été retirée.", // lang: fr-ok
  "agents.promotion.waitingOne": "Une promotion attend votre décision :", // lang: fr-ok
  "agents.promotion.waitingMany": "{count} promotions attendent votre décision :", // lang: fr-ok
  "agents.promotion.waitingItem": "— {owner} demande {target}", // lang: fr-ok
  "agents.governance.diverges":
    "Un agent commun : une nouvelle version s'écarte du catalogue pour tous les projets qui ne l'épinglent pas. Préférez une copie.", // lang: fr-ok
  "agents.governance.forkIntro":
    "Une copie reprend une version de cet agent dans l'une de vos portées. La source ne change jamais ; la copie indique d'où elle vient et vous prévient quand la source publie une version plus récente.", // lang: fr-ok
  "agents.governance.filterByScope": "Filtrer par portée", // lang: fr-ok
  "agents.governance.all": "Tous", // lang: fr-ok
  "agents.governance.readOnly": "Lecture seule pour vous. ", // lang: fr-ok
  "agents.governance.forkedFrom": "Copié depuis", // lang: fr-ok
  "agents.governance.sourceGone":
    "v{version} ; la source est supprimée ou ne vous est pas visible.", // lang: fr-ok
  "agents.governance.behind":
    " La source est passée à v{version} : comparez-la dans son onglet des versions ; cette copie ne la suit jamais d'elle-même.", // lang: fr-ok
  "agents.governance.upToDate": " Elle est à jour avec sa source.", // lang: fr-ok
  "agents.governance.forkTitle": "Copier {name}", // lang: fr-ok
  "agents.governance.fork": "Copier", // lang: fr-ok
  "agents.governance.scope": "Portée", // lang: fr-ok
  "agents.governance.newSlug": "Nouvel identifiant", // lang: fr-ok
  "agents.governance.newSlugHint":
    "Les identifiants sont uniques dans l'organisation : une copie en prend un nouveau.", // lang: fr-ok
  "agents.governance.displayName": "Nom affiché", // lang: fr-ok
  "agents.governance.displayNameHint":
    "Facultatif : le nom de la source par défaut.", // lang: fr-ok
  "agents.governance.sourceVersion": "Version source", // lang: fr-ok
  "agents.governance.moveHint":
    "L'élargir le rend accessible à plus de personnes ; le serveur refuse un déplacement qui laisserait un épinglage ou un workflow sans agent.", // lang: fr-ok
  "agents.governance.moveTo": "Déplacer vers", // lang: fr-ok
  "agents.governance.changeScope": "Changer de portée", // lang: fr-ok
  "agents.composition.missing.catalogue": "outils du catalogue", // lang: fr-ok
  "agents.composition.missing.extensions": "plugins", // lang: fr-ok
  "agents.composition.missing.web": "outils web", // lang: fr-ok
  "agents.composition.size": "Taille {sizes}", // lang: fr-ok
  "agents.composition.reasoning": "modèle de raisonnement", // lang: fr-ok
  "agents.composition.noReasoning": "sans raisonnement", // lang: fr-ok
  "agents.composition.turnLimit": "{size} : limite de tours × {factor}", // lang: fr-ok
  "agents.composition.requested": "Demandé ", // lang: fr-ok
  "agents.composition.bySize":
    " — le modèle que nomme l'étape du workflow, sinon celui de la taille de la tâche", // lang: fr-ok
  "agents.composition.notLoaded":
    "Le modèle auquel il correspond dans cette organisation n'est pas chargé.", // lang: fr-ok
  "agents.composition.carriedBy": "Porté par l'agent de code {backend}.", // lang: fr-ok
  "agents.composition.carriedByProject":
    "Porté par l'agent de code du projet (claude-code, sauf si le projet en définit un autre).", // lang: fr-ok
  "agents.composition.noneDeclared": "aucun déclaré", // lang: fr-ok
  "agents.composition.toolsLegend":
    "« aucun déclaré » signifie que la version ne nomme aucun outil de cette source : l'exécution n'en reçoit aucun, quoi que son projet autorise. « Hérité » laisse la source au projet.", // lang: fr-ok
  "agents.composition.builtIn": "Intégrés à l'environnement d'exécution", // lang: fr-ok
  "agents.composition.noneReason": "Aucun. {reason}", // lang: fr-ok
  "agents.composition.enforced": "ce qui est imposé et ce qui ne l'est pas", // lang: fr-ok
  "agents.composition.platformTools": "Outils de la plateforme", // lang: fr-ok
  "agents.composition.webFetch": "lecture web", // lang: fr-ok
  "agents.composition.webSearch": "recherche web", // lang: fr-ok
  "agents.composition.mcpServers": "Serveurs MCP", // lang: fr-ok
  "agents.composition.grantedOne": " · 1 outil accordé", // lang: fr-ok
  "agents.composition.grantedMany": " · {count} outils accordés", // lang: fr-ok
  "agents.composition.noBase": "Aucune base de connaissances attachée.", // lang: fr-ok
  "agents.composition.documentsOne": "1 document", // lang: fr-ok
  "agents.composition.documentsMany": "{count} documents", // lang: fr-ok
  "agents.composition.byIndex": "recherche par index", // lang: fr-ok
  "agents.composition.inWorkspace": "fichiers dans l'espace de travail", // lang: fr-ok
  "agents.composition.skills": "Compétences", // lang: fr-ok
  "agents.composition.noSkill": "Aucune compétence attachée.", // lang: fr-ok
  "agents.composition.noMemory": "Aucune : il ne lit ni n'écrit rien.", // lang: fr-ok
  "agents.composition.organisation": "organisation", // lang: fr-ok
  "agents.composition.project": "projet", // lang: fr-ok
  "agents.composition.readsWrites": "lit et écrit", // lang: fr-ok
  "agents.composition.reads": "lit", // lang: fr-ok
  "agents.composition.everyProject": " (chaque projet en a une)", // lang: fr-ok
  "agents.composition.turns": "Tours", // lang: fr-ok
  "agents.composition.time": "Durée", // lang: fr-ok
  "agents.composition.budget": "Budget", // lang: fr-ok
  "agents.composition.minARun": "{minutes} min par exécution", // lang: fr-ok
  "agents.composition.limits": "Limites et budget", // lang: fr-ok
  "agents.composition.noLimits":
    "Aucune définie par la version : les valeurs par défaut du rôle s'appliquent.", // lang: fr-ok
  "agents.composition.complete": "complète", // lang: fr-ok
  "agents.composition.inherits": "hérite : {components}", // lang: fr-ok
  "agents.composition.everyField": "Tous les champs de cette version", // lang: fr-ok
  "agents.composition.reachesInProject": "Ce qu'il atteint dans un projet", // lang: fr-ok
  "agents.definition.pinnedDigest": "épinglée par empreinte", // lang: fr-ok
  "agents.definition.notPinnedDigest": "non épinglée par empreinte", // lang: fr-ok
  "agents.definition.noMemory": "Aucune : il ne lit ni n'écrit rien", // lang: fr-ok
  "agents.definition.readWritten": "lue et écrite", // lang: fr-ok
  "agents.definition.readOnly": "lue", // lang: fr-ok
  "agents.definition.noInstructions":
    "Aucune instruction : le guide de son rôle s'applique.", // lang: fr-ok
  "agents.definition.instructions": "Consignes", // lang: fr-ok
  "agents.definition.fewerLines": "Afficher moins de lignes", // lang: fr-ok
  "agents.definition.allLines": "Afficher les {count} lignes", // lang: fr-ok
  "agents.definition.older": "Ancienne", // lang: fr-ok
  "agents.definition.publishedBy": "publiée par {who}", // lang: fr-ok
  "agents.definition.published": "publiée", // lang: fr-ok
  "agents.definition.currentNote":
    "Actuelle : ce que charge une exécution, sauf si un projet épingle une autre révision.", // lang: fr-ok
  "agents.definition.currentNoteProduction":
    "Actuelle : la dernière révision enregistrée. La production exécute v{version} ; une exécution charge celle-ci, sauf si un projet en épingle une autre.", // lang: fr-ok
  "agents.definition.version": "Version", // lang: fr-ok
  "agents.definition.edit": "Modifier", // lang: fr-ok
  "agents.definition.compareWith": "Comparer avec v{version}", // lang: fr-ok
  "agents.definition.setIn": "défini dans", // lang: fr-ok
  "agents.definition.eachProject": "les paramètres de chaque projet", // lang: fr-ok
  "agents.definition.platformServers":
    "Ceux de la plateforme (ou de son humain)", // lang: fr-ok
  "agents.definition.reading": "Vous lisez v{version}", // lang: fr-ok
  "agents.definition.isCurrent": "v{version} est l'actuelle.", // lang: fr-ok
  "agents.definition.about": "À propos", // lang: fr-ok
  "agents.definition.linesOne": "1 ligne", // lang: fr-ok
  "agents.definition.linesMany": "{count} lignes", // lang: fr-ok
  "agents.definition.outputIn": " · réponse en {language}", // lang: fr-ok
  "agents.definition.outputLanguage": "Langue de réponse :", // lang: fr-ok
  "agents.definition.modelRuntime": "Modèle et exécution", // lang: fr-ok
  "agents.definition.modelSummary": "{model} · espace de travail {workspace}", // lang: fr-ok
  "agents.definition.orgTiers": "Niveaux de l'organisation", // lang: fr-ok
  "agents.definition.runtime": "Environnement d'exécution", // lang: fr-ok
  "agents.definition.backend": "Backend", // lang: fr-ok
  "agents.definition.theProjects": "Celui du projet", // lang: fr-ok
  "agents.definition.workspace": "Espace de travail", // lang: fr-ok
  "agents.definition.repository":
    "Le dépôt vient du projet qui exécute l'agent, jamais de l'agent.", // lang: fr-ok
  "agents.definition.closed": "Aucun : fermé, l'exécution n'en reçoit rien", // lang: fr-ok
  "agents.definition.knowledgeSkills": "Connaissances et compétences", // lang: fr-ok
  "agents.definition.knowledgeSummary":
    "compétences {skills} · connaissances {knowledge}", // lang: fr-ok
  "agents.definition.none": "Aucune", // lang: fr-ok
  "agents.definition.networkAccess": "Accès réseau", // lang: fr-ok
  "agents.definition.network": "Réseau", // lang: fr-ok
  "agents.definition.maxTurns": "Tours maximum", // lang: fr-ok
  "agents.definition.maxMinutes": "Minutes maximum", // lang: fr-ok
  "agents.definition.perRun": "Par exécution", // lang: fr-ok
  "agents.definition.perDay": "Par jour", // lang: fr-ok
  "agents.definition.perMonth": "Par mois", // lang: fr-ok
  "agents.definition.roleDefault": "La valeur par défaut du rôle", // lang: fr-ok
  "agents.definition.noCap": "Aucun plafond", // lang: fr-ok
  "agents.definition.evalSuite": "Suite d'évaluation", // lang: fr-ok
  "agents.definition.noCase":
    "Aucun cas : rien ne conditionne la prochaine révision.", // lang: fr-ok
  "agents.definition.caseCounts":
    "doit contenir {must}, ne doit pas contenir {mustNot}", // lang: fr-ok
  "agents.definition.otherFields": "Autres champs", // lang: fr-ok
  "agents.runtimeForm.kind.prompt": "Agent à prompt", // lang: fr-ok
  "agents.runtimeForm.kind.voice": "Agent vocal", // lang: fr-ok
  "agents.runtimeForm.kind.hosted": "Agent hébergé", // lang: fr-ok
  "agents.runtimeForm.carried.python": "sous site-packages/", // lang: fr-ok
  "agents.runtimeForm.carried.node": "dans node_modules/", // lang: fr-ok
  "agents.runtimeForm.carried.dotnet": "comme sortie de dotnet publish", // lang: fr-ok
  "agents.runtimeForm.missing.name": "un nom et un identifiant", // lang: fr-ok
  "agents.runtimeForm.missing.instructions": "des consignes", // lang: fr-ok
  "agents.runtimeForm.missing.realtime": "un modèle temps réel", // lang: fr-ok
  "agents.runtimeForm.missing.image": "une image", // lang: fr-ok
  "agents.runtimeForm.missing.zip": "un zip téléversé", // lang: fr-ok
  "agents.runtimeForm.missing.entry": "un point d'entrée", // lang: fr-ok
  "agents.runtimeForm.missing.protocol": "un protocole", // lang: fr-ok
  "agents.runtimeForm.missing.port": "un port autre que 4001-4003", // lang: fr-ok
  "agents.runtimeForm.theAgent": "1. L'agent", // lang: fr-ok
  "agents.runtimeForm.identifier": "Identifiant", // lang: fr-ok
  "agents.runtimeForm.identifierHint":
    "Le nom que donnent les workflows : agent: <identifiant>", // lang: fr-ok
  "agents.runtimeForm.instructionsHint":
    "Envoyées au conteneur avec la tâche. Le code du conteneur décide de ce qu'il en fait.", // lang: fr-ok
  "agents.runtimeForm.modelVoice":
    "Un modèle temps réel du catalogue. La passerelle de l'organisation doit déclarer la capacité temps réel.", // lang: fr-ok
  "agents.runtimeForm.modelHosted":
    "Quel que soit le modèle que nomme le conteneur, ses appels atteignent celui-ci, via l'exécuteur. Vide : le profil du projet.", // lang: fr-ok
  "agents.runtimeForm.modelEmpty": "Vide : le profil du projet.", // lang: fr-ok
  "agents.runtimeForm.howAnswers": "2. Comment il répond", // lang: fr-ok
  "agents.runtimeForm.answer": "Réponse", // lang: fr-ok
  "agents.runtimeForm.answerHint":
    "Un objet JSON est lu comme les sorties de l'étape.", // lang: fr-ok
  "agents.runtimeForm.text": "Texte", // lang: fr-ok
  "agents.runtimeForm.jsonObject": "Un objet JSON", // lang: fr-ok
  "agents.runtimeForm.modelChooses": "Le modèle choisit", // lang: fr-ok
  "agents.runtimeForm.toolEachTurn": "Un outil à chaque tour", // lang: fr-ok
  "agents.runtimeForm.noTool": "Aucun outil", // lang: fr-ok
  "agents.runtimeForm.promptNote":
    "Ni agent de code ni conteneur : la plateforme exécute la boucle d'outils. Les outils et les connaissances s'ajoutent sur la page de l'agent.", // lang: fr-ok
  "agents.runtimeForm.howSpeaks": "2. Comment il parle", // lang: fr-ok
  "agents.runtimeForm.voice": "Voix", // lang: fr-ok
  "agents.runtimeForm.turnsHint": "Qui décide que l'appelant a fini de parler.", // lang: fr-ok
  "agents.runtimeForm.silence": "Le modèle détecte le silence", // lang: fr-ok
  "agents.runtimeForm.callerSays": "L'appelant le signale", // lang: fr-ok
  "agents.runtimeForm.greeting": "Accueil", // lang: fr-ok
  "agents.runtimeForm.greetingHint": "Ce que l'agent dit en premier.", // lang: fr-ok
  "agents.runtimeForm.longest": "Appel le plus long (minutes)", // lang: fr-ok
  "agents.runtimeForm.longestHint": "120 au plus. L'appel est alors clos.", // lang: fr-ok
  "agents.runtimeForm.voiceNote":
    "On parle à un agent vocal dans une session, il ne s'exécute jamais comme étape de workflow. Les transcriptions sont conservées ; l'audio est relayé et jamais conservé.", // lang: fr-ok
  "agents.runtimeForm.container": "2. Son conteneur", // lang: fr-ok
  "agents.runtimeForm.source": "Source", // lang: fr-ok
  "agents.runtimeForm.anImage": "Une image", // lang: fr-ok
  "agents.runtimeForm.aZip": "Un zip de sources que la plateforme construit", // lang: fr-ok
  "agents.runtimeForm.image": "Image", // lang: fr-ok
  "agents.runtimeForm.imageHint":
    "Dans un registre que l'opérateur autorise. L'étiquette est résolue en empreinte à la publication, et les exécutions tirent cette empreinte.", // lang: fr-ok
  "agents.runtimeForm.zip": "Zip", // lang: fr-ok
  "agents.runtimeForm.zipHint":
    "À plat : les fichiers de l'agent à la racine. 64 Mio et 2 000 fichiers au plus. Un Dockerfile qu'il contient n'est pas lu.", // lang: fr-ok
  "agents.runtimeForm.uploading": "Téléversement et vérification du zip…", // lang: fr-ok
  "agents.runtimeForm.filesOne": "1 fichier", // lang: fr-ok
  "agents.runtimeForm.filesMany": "{count} fichiers", // lang: fr-ok
  "agents.runtimeForm.dependenciesIn": "dépendances dans {file}", // lang: fr-ok
  "agents.runtimeForm.noDependencies":
    "ni requirements.txt, ni pyproject.toml, ni package-lock.json, ni .csproj : le zip doit les contenir", // lang: fr-ok
  "agents.runtimeForm.dependencies": "Dépendances", // lang: fr-ok
  "agents.runtimeForm.remoteBuild": "Installées à la construction de l'image", // lang: fr-ok
  "agents.runtimeForm.bundled": "Contenues dans le zip, {where}", // lang: fr-ok
  "agents.runtimeForm.entry": "Point d'entrée", // lang: fr-ok
  "agents.runtimeForm.entryHint":
    "La commande que lance l'image, en mots séparés par des espaces.", // lang: fr-ok
  "agents.runtimeForm.serves": "Ce qu'il sert", // lang: fr-ok
  "agents.runtimeForm.port": "Port", // lang: fr-ok
  "agents.runtimeForm.portReserved": "4001 à 4003 sont réservés à l'exécuteur.", // lang: fr-ok
  "agents.runtimeForm.ready": "Prêt sous (secondes)", // lang: fr-ok
  "agents.runtimeForm.readyHint": "GET /readiness doit répondre dans ce délai.", // lang: fr-ok
  "agents.runtimeForm.hostedNote":
    "Le conteneur ne détient aucun identifiant : il atteint le modèle, ses serveurs MCP et internet via l'exécuteur, sur 127.0.0.1.", // lang: fr-ok
  "agents.runtimeForm.builtAtPublication":
    " L'image est construite à la publication ; une version n'entre dans aucun canal avant que sa construction soit prête.", // lang: fr-ok
  "agents.runtimeForm.publish": "Publier l'agent", // lang: fr-ok
  "agents.runtimeForm.saveDraft": "Enregistrer comme brouillon", // lang: fr-ok
  "agents.runtimeForm.stillNeeded": "Il manque encore : {missing}.", // lang: fr-ok
  "agents.page.title": "Agents", // lang: fr-ok
  "agents.newAgent.title": "Nouvel agent", // lang: fr-ok
  "agents.common.readingSession": "Lecture de votre session…", // lang: fr-ok
  "agents.newRuntime.lead.prompt":
    "Des consignes, un modèle et des outils : la plateforme exécute la boucle. Ni conteneur, ni agent de code.", // lang: fr-ok
  "agents.newRuntime.lead.voice":
    "Un agent à prompt auquel on parle, via un modèle temps réel. On lui parle dans une session, il ne s'exécute jamais comme étape.", // lang: fr-ok
  "agents.newRuntime.lead.hosted":
    "Votre propre conteneur, construit avec n'importe quel framework : à partir d'une image, ou d'un zip de sources que la plateforme construit.", // lang: fr-ok
  "agents.newRemote.crumb": "Agent distant", // lang: fr-ok
  "agents.newRemote.title": "Agent distant (A2A)", // lang: fr-ok
  "agents.newRemote.description":
    "Un agent qui s'exécute ailleurs, comme Rovo d'Atlassian. Collez l'URL de sa carte : la plateforme la lit et vous choisissez comment l'appeler.", // lang: fr-ok
  "agents.common.loading": "Chargement…", // lang: fr-ok
  "agents.newAgent.loadingBuilder": "Chargement de l'éditeur…", // lang: fr-ok
  "agents.newAgent.tooMany":
    "Trop de brouillons en une minute : patientez un instant, ou partez d'un formulaire vierge.", // lang: fr-ok
  "agents.newAgent.draftFailed":
    "Le brouillon a échoué : {error}. Vous pouvez partir d'un formulaire vierge.", // lang: fr-ok
  "agents.newAgent.noDrafter":
    "La rédaction assistée a besoin de l'agent agent-drafter, fourni par le plugin authoring, et cette organisation ne l'a pas. Un administrateur installe le plugin authoring ; d'ici là, partez d'un formulaire vierge ou d'un modèle.", // lang: fr-ok
  "agents.newAgent.noDrafterLink": "Ouvrir la bibliothèque de plugins", // lang: fr-ok
  "agents.newAgent.unknownError": "erreur inconnue", // lang: fr-ok
  "agents.newAgent.describeLead":
    "Dites à quoi sert l'agent. Tout le reste a une valeur par défaut et peut attendre.", // lang: fr-ok
  "agents.newAgent.configureLead":
    "Relisez les consignes, puis créez-le. Les sections que vous n'avez pas modifiées gardent les valeurs par défaut du projet.", // lang: fr-ok
  "agents.newAgent.describe": "Décrire", // lang: fr-ok
  "agents.newAgent.namePlaceholder": "Rédacteur de notes de version", // lang: fr-ok
  "agents.newAgent.whatShouldItDo": "Que doit-il faire ?", // lang: fr-ok
  "agents.newAgent.descriptionPlaceholder":
    "Rédige les notes de version d'un projet à partir de ses pull requests fusionnées, dans le ton de notre journal des modifications.", // lang: fr-ok
  "agents.newAgent.minChars":
    "{min} caractères au moins. Cela devient la description de l'agent.", // lang: fr-ok
  "agents.newAgent.drafting": "Rédaction…", // lang: fr-ok
  "agents.newAgent.draftIt": "Rédigez-le pour moi", // lang: fr-ok
  "agents.newAgent.blank": "Partir d'un formulaire vierge", // lang: fr-ok
  "agents.newAgent.orCatalogue": "Ou en ajouter un depuis le catalogue", // lang: fr-ok
  "agents.newAgent.orRemote": "Ou enregistrer un agent distant (A2A)", // lang: fr-ok
  "agents.newAgent.orPrompt": "Ou un agent à prompt", // lang: fr-ok
  "agents.newAgent.orVoice": "Ou un agent vocal", // lang: fr-ok
  "agents.newAgent.orHosted": "Ou un agent hébergé (image ou zip)", // lang: fr-ok
  "agents.newAgent.draftingNote":
    "Un modèle rédige les consignes — rien n'est enregistré.", // lang: fr-ok
  "agents.newAgent.changed": "La plateforme a modifié le brouillon", // lang: fr-ok
  "agents.page.suspended": "suspendu", // lang: fr-ok
  "agents.page.revoked": "révoqué", // lang: fr-ok
  "agents.page.description":
    "Un agent est un objet de l'organisation : ses consignes, son modèle, ses compétences et ses outils vivent dans des versions qui ne changent jamais ; un projet en épingle une et ne peut que la restreindre.", // lang: fr-ok
  "agents.page.addFromCatalogue": "Ajouter depuis le catalogue", // lang: fr-ok
  "agents.page.findPlaceholder": "Identifiant, nom, propriétaire ou étiquette", // lang: fr-ok
  "agents.page.awaiting": "En attente d'approbation", // lang: fr-ok
  "agents.page.showRetired": "Afficher les retirés", // lang: fr-ok
  "agents.page.registry": "Registre", // lang: fr-ok
  "agents.page.reading": "Lecture du registre…", // lang: fr-ok
  "agents.page.noAgent": "Aucun agent pour l'instant", // lang: fr-ok
  "agents.page.noAgentBody":
    "Créez-en un, ou ajoutez-en un depuis le catalogue.", // lang: fr-ok
  "agents.page.noTagged": "Aucun agent étiqueté {tags}", // lang: fr-ok
  "agents.page.clearTags": "Effacer les étiquettes", // lang: fr-ok
  "agents.page.orAnotherScope": " ou choisissez une autre portée.", // lang: fr-ok
  "agents.page.noReleaseWaiting": "Aucune publication n'attend d'approbation", // lang: fr-ok
  "agents.page.noScoped": "Aucun agent de portée « {scope} »", // lang: fr-ok
  "agents.page.pickAnother":
    "Choisissez une autre portée, ou effacez le filtre.", // lang: fr-ok
  "agents.page.social": "Suivis / Favoris / Copies", // lang: fr-ok
  "agents.page.status": "Statut", // lang: fr-ok
  "agents.page.channels": "Production / Test", // lang: fr-ok
  "agents.page.runs": "Exécutions (30 jours)", // lang: fr-ok
  "agents.page.cost": "Coût (30 jours)", // lang: fr-ok
  "agents.page.successRate": "Taux de réussite", // lang: fr-ok
  "agents.page.remote": "Distant · A2A", // lang: fr-ok
  "agents.page.external": "Externe", // lang: fr-ok
  "agents.page.internal": "Interne", // lang: fr-ok
  "agents.page.kind": "Type", // lang: fr-ok
  "agents.page.runtime": "Exécution", // lang: fr-ok
  "agents.page.runtimeKind.acp": "Agent de code",
  "agents.page.runtimeKind.code": "Code",
  "agents.page.runtimeKind.a2a": "Distant (A2A)",
  "agents.page.runtimeKind.prompt": "Prompt",
  "agents.page.runtimeKind.voice": "Voix",
  "agents.page.runtimeKind.hosted": "Hébergé", // lang: fr-ok
  "agents.page.created": "Créé", // lang: fr-ok
  "agents.page.lastRun": "Dernière exécution", // lang: fr-ok
  "agents.page.never": "jamais", // lang: fr-ok
  "agents.page.revokeQuestion":
    "Révoquer définitivement {n} agent(s) : {names} ? Le prochain appel de chacun est refusé, et un agent révoqué ne peut pas être réactivé.", // lang: fr-ok
  "agents.remote.endpoint": "Point d'accès", // lang: fr-ok
  "agents.remote.skill": "Compétence", // lang: fr-ok
  "agents.remote.any": "toutes", // lang: fr-ok
  "agents.remote.task": "Tâche", // lang: fr-ok
  "agents.remote.nothingSent": "aucune : rien n'a été envoyé", // lang: fr-ok
  "agents.remote.card": "Carte", // lang: fr-ok
  "agents.remote.states": "États de la tâche", // lang: fr-ok
  "agents.remote.ended": "Terminée", // lang: fr-ok
  "agents.remote.after": " après {duration}", // lang: fr-ok
  "agents.remote.drift": "Épinglée {pinned} · maintenant {now}", // lang: fr-ok
  "agents.remote.perTask": "{usd} USD par tâche", // lang: fr-ok
  "agents.remote.perMinute": "{usd} USD par minute", // lang: fr-ok
  "agents.remote.pinnedDigest": "Empreinte épinglée", // lang: fr-ok
  "agents.remote.credential": "Identifiant", // lang: fr-ok
  "agents.remote.timeLimit": "Durée maximale", // lang: fr-ok
  "agents.remote.declaredCost": "Coût déclaré", // lang: fr-ok
  "agents.remote.nothingDeclared":
    "Rien de déclaré : comptabilisé comme non mesuré", // lang: fr-ok
  "agents.remote.cardChanged": "La carte de l'agent a changé", // lang: fr-ok
  "agents.remote.readAgain": "Relire la carte et publier une nouvelle version", // lang: fr-ok
  "agents.credentials.intro":
    "Un agent distant s'exécute ailleurs et agit avec les droits de la personne qui a autorisé son identifiant. Utilisez un compte dédié qui n'a que les accès que l'agent doit avoir.", // lang: fr-ok
  "agents.credentials.type.oauth": "OAuth (une personne autorise)", // lang: fr-ok
  "agents.credentials.type.bearer": "Jeton Bearer", // lang: fr-ok
  "agents.credentials.type.none": "Aucun", // lang: fr-ok
  "agents.credentials.pending": "Enregistré, pas encore autorisé", // lang: fr-ok
  "agents.credentials.refreshFailed": "Le dernier rafraîchissement a échoué", // lang: fr-ok
  "agents.credentials.revoked": "Révoqué", // lang: fr-ok
  "agents.credentials.theCredential": "L'identifiant", // lang: fr-ok
  "agents.credentials.isAuthorised":
    "est autorisé. Son jeton de rafraîchissement est scellé et n'est pas affiché.", // lang: fr-ok
  "agents.credentials.title": "Identifiants des agents distants", // lang: fr-ok
  "agents.credentials.none": "Aucun identifiant pour l'instant", // lang: fr-ok
  "agents.credentials.noneBody":
    "Ajoutez-en un ci-dessous, puis enregistrez l'agent depuis Agents, Nouveau, Agent distant.", // lang: fr-ok
  "agents.credentials.tableLabel": "Identifiants distants", // lang: fr-ok
  "agents.credentials.type": "Type", // lang: fr-ok
  "agents.credentials.host": "Hôte", // lang: fr-ok
  "agents.credentials.refreshed": "Rafraîchi", // lang: fr-ok
  "agents.credentials.status.connected": "connecté", // lang: fr-ok
  "agents.credentials.status.pending": "en attente", // lang: fr-ok
  "agents.credentials.status.error": "erreur", // lang: fr-ok
  "agents.credentials.status.revoked": "révoqué", // lang: fr-ok
  "agents.credentials.never": "jamais", // lang: fr-ok
  "agents.credentials.reconnect": "Reconnecter", // lang: fr-ok
  "agents.credentials.revokeQuestion":
    "Révoquer {name} ? Ses secrets scellés sont supprimés et aucune exécution ne peut plus l'utiliser. Les agents qui le nomment s'arrêtent jusqu'à ce qu'un autre identifiant soit défini.", // lang: fr-ok
  "agents.credentials.revokeConfirm": "Révoquer l'identifiant", // lang: fr-ok
  "agents.credentials.revoke": "Révoquer", // lang: fr-ok
  "agents.credentials.search": "Rechercher un identifiant", // lang: fr-ok
  "agents.credentials.revokeManyQuestion": "Révoquer ces {n} identifiants ? Leurs secrets scellés sont supprimés et aucun run ne peut plus les utiliser. Les agents qui en nomment un s’arrêtent jusqu’à ce qu’un autre identifiant soit défini.", // lang: fr-ok
  "agents.credentials.back": "Retour aux agents distants", // lang: fr-ok
  "agents.credentials.add": "Ajouter un identifiant", // lang: fr-ok
  "agents.credentials.nameHint":
    "Minuscules, chiffres et tirets, par exemple atlassian-rovo", // lang: fr-ok
  "agents.credentials.cardUrl": "URL de la carte de l'agent", // lang: fr-ok
  "agents.credentials.cardUrlHint":
    "Tranibor s'enregistre auprès du point d'enregistrement qu'annonce la carte, puis vous le connectez.", // lang: fr-ok
  "agents.credentials.token": "Jeton", // lang: fr-ok
  "agents.credentials.tokenHint":
    "Saisi une fois, scellé dans le coffre de secrets, plus jamais affiché.", // lang: fr-ok
  "agents.credentials.adding": "Ajout…", // lang: fr-ok
  "agents.credentials.addIt": "Ajouter l'identifiant", // lang: fr-ok
  "agents.remoteForm.costNote":
    "Le protocole ne rapporte aucun coût. Ce que vous déclarez est inscrit au registre des coûts comme externe, à part des dépenses de modèle ; sans déclaration, le registre indique non mesuré, et Tranibor ne sait pas ce que coûte cet agent.", // lang: fr-ok
  "agents.remoteForm.cardStep": "1. La carte de l'agent", // lang: fr-ok
  "agents.remoteForm.cardUrl": "URL de la carte", // lang: fr-ok
  "agents.remoteForm.cardUrlHint":
    "https uniquement. La plateforme la lit ; rien n'est encore créé.", // lang: fr-ok
  "agents.remoteForm.readAgain": "Relire", // lang: fr-ok
  "agents.remoteForm.read": "Lire la carte", // lang: fr-ok
  "agents.remoteForm.cardSays": "Ce que dit la carte", // lang: fr-ok
  "agents.remoteForm.digest": "Empreinte (épinglée à la publication)", // lang: fr-ok
  "agents.remoteForm.authentication": "Authentification", // lang: fr-ok
  "agents.remoteForm.noAuth": "aucune que cette plateforme prend en charge", // lang: fr-ok
  "agents.remoteForm.streaming": "Diffusion en continu", // lang: fr-ok
  "agents.remoteForm.yes": "oui", // lang: fr-ok
  "agents.remoteForm.polls": "non : la plateforme interroge", // lang: fr-ok
  "agents.remoteForm.howToCall": "2. Comment l'appeler", // lang: fr-ok
  "agents.remoteForm.skillHint":
    "La compétence que demande l'étape. Laissez ouvert pour laisser l'agent choisir.", // lang: fr-ok
  "agents.remoteForm.anySkill": "N'importe laquelle (l'agent choisit)", // lang: fr-ok
  "agents.remoteForm.credentialHint":
    "Avec les autorisations de qui l'agent agit.", // lang: fr-ok
  "agents.remoteForm.noAuthNeeded":
    "Cette carte ne demande aucune authentification.", // lang: fr-ok
  "agents.remoteForm.chooseCredential": "Choisissez un identifiant", // lang: fr-ok
  "agents.remoteForm.noFit": "Aucun identifiant ne convient à cette carte", // lang: fr-ok
  "agents.remoteForm.accepts": "La carte accepte {types}.", // lang: fr-ok
  "agents.remoteForm.addInAdmin":
    "Ajoutez-en un et connectez-le dans l'administration", // lang: fr-ok
  "agents.remoteForm.comeBack": ", puis revenez.", // lang: fr-ok
  "agents.remoteForm.timeLimit": "Durée maximale (minutes)", // lang: fr-ok
  "agents.remoteForm.perTask": "Coût par tâche (USD)", // lang: fr-ok
  "agents.remoteForm.perTaskHint": "Ce que vous déclarez qu'il coûte", // lang: fr-ok
  "agents.remoteForm.perMinute": "Coût par minute (USD)", // lang: fr-ok
  "agents.remoteForm.sends": "Ce que l'étape envoie", // lang: fr-ok
  "agents.remoteForm.sendsText": "Les consignes et la tâche, en texte", // lang: fr-ok
  "agents.remoteForm.sendsFiles":
    "La même chose, et les entrées déclarées de l'étape en fichiers", // lang: fr-ok
  "agents.remoteForm.instructionsHint":
    "Envoyées avant la tâche. La mémoire du projet n'est jamais envoyée à un agent distant.", // lang: fr-ok
  "agents.remoteForm.mustAllow":
    "Chaque projet qui utilise cet agent doit autoriser", // lang: fr-ok
  "agents.remoteForm.inPolicy": "dans sa politique", // lang: fr-ok
  "agents.remoteForm.refusedOtherwise": " : sinon l'étape est refusée.", // lang: fr-ok
  "agents.remoteForm.publishVersion": "Publier la version {version}", // lang: fr-ok
  "agents.skill.reading": "Lecture de la compétence…", // lang: fr-ok
  "agents.skill.gateOf": "Contrôle de v{version}", // lang: fr-ok
  "agents.skill.versionToSee": "Version à afficher", // lang: fr-ok
  "agents.skill.readingFiles": "Lecture des fichiers…", // lang: fr-ok
  "agents.skill.carriedBy": "Portée par", // lang: fr-ok
  "agents.skill.noAgent": "Aucun agent ne la nomme pour l'instant.", // lang: fr-ok
  "agents.skill.archivedNote": "Ni Ask ni une nouvelle version d'un agent ne la prend. Un agent déjà publié avec elle la garde.", // lang: fr-ok
  "agents.skill.content": "Contenu", // lang: fr-ok
  "agents.skill.mode": "Affichage des fichiers", // lang: fr-ok
  "agents.skill.preview": "Aperçu", // lang: fr-ok
  "agents.skill.raw": "Brut", // lang: fr-ok
  "agents.skill.contains": "Ce qu'elle contient", // lang: fr-ok
  "agents.skill.onlySkillMd": "Son SKILL.md seul.", // lang: fr-ok
  "agents.skill.allFiles": "Tous les fichiers", // lang: fr-ok
  "agents.skill.instructions": "Instructions (SKILL.md)", // lang: fr-ok
  "agents.skill.noSkillMd": "Cette version n'a pas de SKILL.md.", // lang: fr-ok
  "agents.skill.filesUnder": "{files} sous {folder}", // lang: fr-ok
  "agents.skill.pptParts":
    "{layouts} dispositions, {masters} masque(s) de diapositives, {themes} thème(s), {media} fichier(s) multimédia", // lang: fr-ok
  "agents.skill.andMore": "et {count} de plus", // lang: fr-ok
  "agents.skill.kind.powerpoint": "Modèle PowerPoint", // lang: fr-ok
  "agents.skill.kind.word": "Modèle Word", // lang: fr-ok
  "agents.skill.kind.excel": "Modèle Excel", // lang: fr-ok
  "agents.skill.kind.script": "Scripts", // lang: fr-ok
  "agents.skill.kind.reference": "Documents de référence", // lang: fr-ok
  "agents.skill.kind.data": "Fichiers de données", // lang: fr-ok
  "agents.skill.kind.image": "Images", // lang: fr-ok
  "agents.skill.kind.font": "Polices", // lang: fr-ok
  "agents.skill.kind.other": "Autres fichiers", // lang: fr-ok
  "agents.skills.reserved":
    "Ce nom est désormais pris par une page de la console : la compétence s'ouvre ici, dans la liste. Pour lui donner sa propre page, publiez-la sous un autre nom dans son SKILL.md.", // lang: fr-ok
  "agents.skills.importHint":
    "Un zip du dossier (256 fichiers et 5 Mio au plus). Le même nom publie sa version suivante. Chaque version est évaluée : un script, un fichier exécutable, une URL sortante, un identifiant ou une référence MCP la rend à haut risque, et elle attend un second administrateur avant qu'un agent puisse la porter.", // lang: fr-ok
  "agents.skills.reading": "Lecture des compétences…", // lang: fr-ok
  "agents.skills.published": "{slug} v{version} publiée", // lang: fr-ok
  "agents.skills.highRisk": " — risque élevé : elle attend un second relecteur", // lang: fr-ok
  "agents.skills.importRefused": "import refusé", // lang: fr-ok
  "agents.skills.eyebrow": "Ce que les agents savent faire", // lang: fr-ok
  "agents.skills.descA": "Une compétence est un dossier : un", // lang: fr-ok
  "agents.skills.descB":
    "qui dit quand l'utiliser, et les fichiers qu'elle apporte. La version d'un agent nomme les compétences qu'il porte ; l'exécuteur les dépose là où son backend les lit, et vérifie chacune par rapport à son empreinte. Une compétence n'accorde rien —", // lang: fr-ok
  "agents.skills.descC": "est refusé.", // lang: fr-ok
  "agents.skills.readingInstalled": "Lecture des compétences installées…", // lang: fr-ok
  "agents.skills.none": "Aucune compétence pour l'instant", // lang: fr-ok
  "agents.skills.browse": "Parcourir la bibliothèque", // lang: fr-ok
  "agents.skills.noneBody":
    "Choisissez des compétences par défaut dans la bibliothèque, ou importez-en une depuis un dépôt ou un zip.", // lang: fr-ok
  "agents.skills.gate": "Contrôle", // lang: fr-ok
  "agents.skills.usedBy": "Utilisée par", // lang: fr-ok
  "agents.skills.importRepo": "Importer depuis un dépôt", // lang: fr-ok
  "agents.skills.import": "Importer une compétence", // lang: fr-ok
  "agents.skills.archive": "Archive", // lang: fr-ok
  "agents.skills.search": "Identifiant, description ou agent", // lang: fr-ok
  "agents.skills.importDescription":
    "Depuis un dépôt, épinglée au commit que l'aperçu a résolu, ou depuis un zip du dossier. Chaque version est évaluée à l'entrée.", // lang: fr-ok
  "agents.skills.allSkills": "Toutes les compétences", // lang: fr-ok
  "agents.skills.noAgent": "aucun agent", // lang: fr-ok
  "agents.library.intro":
    "Des compétences par défaut issues de dépôts publics, chacune épinglée à un commit et sous licence ouverte. En installer une l'ajoute aux compétences installées ; elle est réévaluée à l'entrée, et une compétence à haut risque attend un second administrateur. Rien n'est installé à votre place et rien ne suit la source.", // lang: fr-ok
  "agents.library.bundledOnly": "Intégrées uniquement", // lang: fr-ok
  "agents.library.permissiveOnly": "Licences permissives uniquement", // lang: fr-ok
  "agents.library.hideHighRisk": "Masquer le risque élevé", // lang: fr-ok
  "agents.library.version":
    "Bibliothèque {version}, générée le {date}. Les étoiles sont un instantané.", // lang: fr-ok
  "agents.library.empty": "Assouplissez un filtre, ou cherchez un autre mot.", // lang: fr-ok
  "agents.library.installedVersion": "Installée, version {version}.", // lang: fr-ok
  "agents.library.updateNote":
    "La version {version} est installée ; la bibliothèque en épingle une plus récente.", // lang: fr-ok
  "agents.library.pendingNote":
    "Installée, en attente de l'approbation d'un second administrateur.", // lang: fr-ok
  "agents.library.bundled": "Intégrée", // lang: fr-ok
  "agents.library.fromGit": "Depuis git", // lang: fr-ok
  "agents.library.installed": "Installée", // lang: fr-ok
  "agents.library.updateAvailable": "Mise à jour disponible", // lang: fr-ok
  "agents.library.stars": "{stars} étoiles au {date}", // lang: fr-ok
  "agents.library.undeclared":
    "codeload.github.com n'est pas déclaré joignable depuis l'API.", // lang: fr-ok
  "agents.library.installing": "Installation…", // lang: fr-ok
  "agents.gate.gitIntro":
    "Un dépôt public sur github.com ou gitlab.com. L'aperçu résout la branche en son commit ; l'import épingle ce commit, de sorte que la compétence ne peut pas changer sous ses agents.", // lang: fr-ok
  "agents.gate.youImported":
    "Vous l'avez importée : une seconde personne l'approuve. Si personne ne le peut à temps, forcez l'approbation : l'audit conserve votre raison.", // lang: fr-ok
  "agents.gate.risk.low": "Risque faible", // lang: fr-ok
  "agents.gate.risk.medium": "Risque moyen", // lang: fr-ok
  "agents.gate.risk.high": "Risque élevé", // lang: fr-ok
  "agents.gate.risk.other": "Risque {tier}", // lang: fr-ok
  "agents.gate.notAssessed": "Non évalué", // lang: fr-ok
  "agents.gate.pendingReview": "En attente de relecture", // lang: fr-ok
  "agents.gate.nothingFound": "L'analyse n'a rien trouvé.", // lang: fr-ok
  "agents.gate.distinct": "{count} distincts", // lang: fr-ok
  "agents.gate.timesOne": "une fois", // lang: fr-ok
  "agents.gate.timesMany": "{count} fois", // lang: fr-ok
  "agents.gate.previewRefused": "aperçu refusé", // lang: fr-ok
  "agents.gate.imported": "{skills} importée(s) à {sha}", // lang: fr-ok
  "agents.gate.waits": " — {skills} attend un second relecteur", // lang: fr-ok
  "agents.gate.repository": "Dépôt", // lang: fr-ok
  "agents.gate.ref": "Branche, étiquette ou commit", // lang: fr-ok
  "agents.gate.folder": "Dossier", // lang: fr-ok
  "agents.gate.preview": "Aperçu", // lang: fr-ok
  "agents.gate.at": "à", // lang: fr-ok
  "agents.gate.allowed": " · dans la liste d'autorisation", // lang: fr-ok
  "agents.gate.notAllowed":
    " · hors de la liste d'autorisation : un administrateur l'importe", // lang: fr-ok
  "agents.gate.noFolder": "Aucun dossier avec un SKILL.md ici.", // lang: fr-ok
  "agents.gate.noLicence": "aucune licence", // lang: fr-ok
  "agents.gate.nextVersion": " · version suivante de v{version}", // lang: fr-ok
  "agents.gate.importAt": "Importer {count} à {sha}", // lang: fr-ok
  "agents.gate.approvalRefused": "approbation refusée", // lang: fr-ok
  "agents.gate.approvedBy": "Approuvée par {who}", // lang: fr-ok
  "agents.gate.from": "Depuis", // lang: fr-ok
  "agents.gate.in": "dans", // lang: fr-ok
  "agents.gate.noLicenceFound": "aucune licence trouvée", // lang: fr-ok
  "agents.gate.noAgentUntil":
    "Aucun agent ne peut porter cette version tant qu'un administrateur autre que {who} ne l'a pas approuvée.", // lang: fr-ok
  "agents.gate.importer": "la personne qui l'a importée", // lang: fr-ok
  "agents.gate.approve": "Approuver v{version}", // lang: fr-ok
  "agents.gate.forceReason": "raison du forçage", // lang: fr-ok
  "agents.gate.forcePlaceholder":
    "Pourquoi cela ne peut pas attendre (10 caractères au moins)", // lang: fr-ok
  "agents.gate.force": "Forcer l'approbation de v{version}", // lang: fr-ok
  "agents.gate.checkRefused": "vérification refusée", // lang: fr-ok
  "agents.gate.check": "Vérifier les mises à jour", // lang: fr-ok
  "agents.gate.upToDate": "À jour à {sha}.", // lang: fr-ok
  "agents.gate.nowAt": "{ref} est désormais à", // lang: fr-ok
  "agents.gate.changes":
    "Ajoutés {added} · modifiés {modified} · retirés {removed}. Rien n'est appliqué : importez ce commit pour le publier.", // lang: fr-ok
  "agents.releases.check.evalSuite": "La suite d'évaluation passe", // lang: fr-ok
  "agents.releases.check.conversationSuite":
    "Les suites de conversation de l'assistant passent", // lang: fr-ok
  "agents.releases.check.newer": "Plus récente que la production", // lang: fr-ok
  "agents.releases.check.isCandidate": "Est la révision en test", // lang: fr-ok
  "agents.releases.check.candidateRuns": "Assez d'exécutions terminées en test", // lang: fr-ok
  "agents.releases.check.successRate": "Taux de réussite en test", // lang: fr-ok
  "agents.releases.check.soak": "Temps passé en test", // lang: fr-ok
  "agents.releases.check.previously": "A déjà été en production", // lang: fr-ok
  "agents.releases.check.humanSession":
    "Faite par une personne dans une session connectée", // lang: fr-ok
  "agents.releases.check.freshAuth": "Une connexion récente", // lang: fr-ok
  "agents.releases.check.liveEval":
    "L'évaluation réelle obtient un score suffisant", // lang: fr-ok
  "agents.releases.check.approvals": "Approbations", // lang: fr-ok
  "agents.releases.passes": "réussit", // lang: fr-ok
  "agents.releases.notRequired": "ne réussit pas (non requis)", // lang: fr-ok
  "agents.releases.fails": "échoue", // lang: fr-ok
  "agents.releases.notApplicable": "sans objet", // lang: fr-ok
  "agents.releases.checks": "Vérifications", // lang: fr-ok
  "agents.releases.liveCasesOne":
    "1 cas réel : exécuté sur le vrai modèle en essais plafonnés, au plus environ", // lang: fr-ok
  "agents.releases.liveCasesMany":
    "{count} cas réels : exécutés sur le vrai modèle en essais plafonnés, au plus environ", // lang: fr-ok
  "agents.releases.inAll": "au total.", // lang: fr-ok
  "agents.releases.runLive": "Lancer l'évaluation réelle", // lang: fr-ok
  "agents.releases.score": "score : {score}", // lang: fr-ok
  "agents.releases.otherModel": "exécutée sur un autre modèle", // lang: fr-ok
  "agents.releases.couldNotRun":
    "exécution impossible : aucun modèle à appeler", // lang: fr-ok
  "agents.releases.running": "en cours…", // lang: fr-ok
  "agents.releases.failedWord": "échoué", // lang: fr-ok
  "agents.releases.statsOne": "{label} : 1 exécution terminée", // lang: fr-ok
  "agents.releases.statsMany": "{label} : {count} exécutions terminées", // lang: fr-ok
  "agents.releases.succeeded": ", {rate} réussies", // lang: fr-ok
  "agents.releases.rollBackTo": "Revenir à v{version}", // lang: fr-ok
  "agents.releases.askApproval": "Demander l'approbation", // lang: fr-ok
  "agents.releases.releaseProduction": "Mettre en production", // lang: fr-ok
  "agents.releases.waitsOne":
    "v{version} attend 1 approbation ; la production exécute toujours v{stable}.", // lang: fr-ok
  "agents.releases.waitsMany":
    "v{version} attend {count} approbations ; la production exécute toujours v{stable}.", // lang: fr-ok
  "agents.releases.inProduction": "v{version} est en production.", // lang: fr-ok
  "agents.releases.releaseTitle": "Mettre v{version} en production", // lang: fr-ok
  "agents.releases.checking": "Vérification de la révision…", // lang: fr-ok
  "agents.releases.signInStale":
    "Demande une connexion de moins de {minutes} min : la vôtre est plus ancienne, vous devrez donc vous reconnecter.", // lang: fr-ok
  "agents.releases.signIn": "Demande une connexion de moins de {minutes} min.", // lang: fr-ok
  "agents.releases.needsOne":
    "Demande 1 approbation d'autres personnes avant que la production change.", // lang: fr-ok
  "agents.releases.needsMany":
    "Demande {count} approbations d'autres personnes avant que la production change.", // lang: fr-ok
  "agents.releases.notReady": "Pas prête", // lang: fr-ok
  "agents.releases.reason": "Raison", // lang: fr-ok
  "agents.releases.reasonHint": "Conservée dans l'historique.", // lang: fr-ok
  "agents.releases.close": "Fermer", // lang: fr-ok
  "agents.releases.mayNotRelease": "Vous ne pouvez pas publier cet agent.", // lang: fr-ok
  "agents.releases.followsTesting": "suit le test", // lang: fr-ok
  "agents.releases.pinnedTesting": "épinglé sur le test", // lang: fr-ok
  "agents.releases.share":
    "{percent} % des tâches des projets qui suivent la production", // lang: fr-ok
  "agents.releases.noShare": "Aucune part des tâches des autres projets", // lang: fr-ok
  "agents.releases.eval": "Évaluation", // lang: fr-ok
  "agents.releases.inNoChannel":
    "est enregistrée et ne se trouve dans aucun canal", // lang: fr-ok
  "agents.releases.byWho": " (par {who})", // lang: fr-ok
  "agents.releases.evalPasses": "Sa suite d'évaluation passe.", // lang: fr-ok
  "agents.releases.evalFails": "Sa suite d'évaluation échoue.", // lang: fr-ok
  "agents.releases.shareLabel": "Part des tâches : {share} %", // lang: fr-ok
  "agents.releases.shareHint":
    "Des projets qui suivent la production. Les projets qui suivent le test la reçoivent toujours.", // lang: fr-ok
  "agents.releases.inTesting": "v{version} est en test à {share} %.", // lang: fr-ok
  "agents.releases.sendTesting": "Envoyer en test", // lang: fr-ok
  "agents.releases.notReadyList": "Pas prête : {checks}.", // lang: fr-ok
  "agents.releases.everyInChannel":
    "Chaque révision est dans un canal, ou plus ancienne que la production.", // lang: fr-ok
  "agents.releases.revisionsOne": "1 révision ; la plus récente est v{latest}.", // lang: fr-ok
  "agents.releases.revisionsMany":
    "{count} révisions ; la plus récente est v{latest}.", // lang: fr-ok
  "agents.releases.nothingTesting":
    "Rien n'est en test : chaque projet exécute la production.", // lang: fr-ok
  "agents.releases.ofWorkItems": " · {percent} % des tâches", // lang: fr-ok
  "agents.releases.since": " · depuis {when}", // lang: fr-ok
  "agents.releases.by": " · par {who}", // lang: fr-ok
  "agents.releases.changeShare": "Changer la part", // lang: fr-ok
  "agents.releases.withdrawQuestion":
    "Retirer v{version} du test ? Les projets qui suivent le test reviennent à la production.", // lang: fr-ok
  "agents.releases.withdraw": "Retirer", // lang: fr-ok
  "agents.releases.promote": "Promouvoir en production…", // lang: fr-ok
  "agents.releases.shareShort": "Part : {share} %", // lang: fr-ok
  "agents.releases.shareIs": "La part de v{version} est de {share} %.", // lang: fr-ok
  "agents.releases.applyShare": "Appliquer la part", // lang: fr-ok
  "agents.releases.waitsBelow":
    "v{version} attend une approbation : voir ci-dessous.", // lang: fr-ok
  "agents.releases.noPointer":
    "Aucun pointeur de production : les exécutions utilisent la dernière révision.", // lang: fr-ok
  "agents.releases.rollBackToLabel": "Revenir à", // lang: fr-ok
  "agents.releases.rollBackToEllipsis": "Revenir à v{version}…", // lang: fr-ok
  "agents.releases.rollBackEllipsis": "Revenir en arrière…", // lang: fr-ok
  "agents.releases.nothingToRollBack":
    "Aucune révision antérieure n'a été en production : rien vers quoi revenir.", // lang: fr-ok
  "agents.releases.mayNotDecide":
    "Vous ne pouvez pas décider de cette publication.", // lang: fr-ok
  "agents.releases.alreadyApproved":
    "Vous avez déjà approuvé cette publication.", // lang: fr-ok
  "agents.releases.separation":
    "Séparation des tâches : ni la personne qui a demandé cette publication ni l'auteur de la révision ne l'approuvent.", // lang: fr-ok
  "agents.releases.waitingApproval": "En attente d'approbation", // lang: fr-ok
  "agents.releases.askedBy": "en production, demandée par {who}", // lang: fr-ok
  "agents.releases.someone": "quelqu'un", // lang: fr-ok
  "agents.releases.stillRuns": "La production exécute toujours v{version}.", // lang: fr-ok
  "agents.releases.approvalsOne": "{count} approbation sur 1.", // lang: fr-ok
  "agents.releases.approvalsMany": "{count} approbations sur {required}.", // lang: fr-ok
  "agents.releases.decision.approve": "approuve", // lang: fr-ok
  "agents.releases.decision.reject": "rejette", // lang: fr-ok
  "agents.releases.decision.cancel": "annule", // lang: fr-ok
  "agents.releases.approve": "Approuver", // lang: fr-ok
  "agents.releases.rejectQuestion":
    "Rejeter v{version} ? La demande se ferme ; redemandez après une modification.", // lang: fr-ok
  "agents.releases.reject": "Rejeter", // lang: fr-ok
  "agents.releases.why": "Pourquoi", // lang: fr-ok
  "agents.releases.cancelQuestion": "Annuler cette demande ?", // lang: fr-ok
  "agents.releases.cancelRequest": "Annuler la demande", // lang: fr-ok
  "agents.releases.policy.toProduction": "L'enregistrement va en production", // lang: fr-ok
  "agents.releases.policy.toTesting": "L'enregistrement va en test", // lang: fr-ok
  "agents.releases.policy.nothing": "L'enregistrement ne déplace rien", // lang: fr-ok
  "agents.releases.policy.approvalOne": " · 1 approbation", // lang: fr-ok
  "agents.releases.policy.approvalsMany": " · {count} approbations", // lang: fr-ok
  "agents.releases.policy.saved": "Politique enregistrée.", // lang: fr-ok
  "agents.releases.policy.title": "Politique de publication", // lang: fr-ok
  "agents.releases.policy.whenSaved": "Quand une révision est enregistrée", // lang: fr-ok
  "agents.releases.policy.whenSavedHint":
    "Une révision enregistrée peut aller tout de suite en production (comme avant les canaux), en test, ou nulle part.", // lang: fr-ok
  "agents.releases.policy.goesProduction": "Elle va en production", // lang: fr-ok
  "agents.releases.policy.goesTesting": "Elle va en test", // lang: fr-ok
  "agents.releases.policy.movesNothing": "Elle ne déplace rien", // lang: fr-ok
  "agents.releases.policy.gates": "Conditions de la production", // lang: fr-ok
  "agents.releases.policy.requireCandidate":
    "La production ne prend que la révision qui était en test", // lang: fr-ok
  "agents.releases.policy.runs": "Exécutions terminées en test", // lang: fr-ok
  "agents.releases.policy.rate": "Taux de réussite, de 0 à 1", // lang: fr-ok
  "agents.releases.policy.soak": "Heures en test", // lang: fr-ok
  "agents.releases.policy.liveStable":
    "Score réel pour la production, de 0 à 1", // lang: fr-ok
  "agents.releases.policy.liveCandidate": "Score réel pour le test, de 0 à 1", // lang: fr-ok
  "agents.releases.policy.maxEval": "Budget de l'évaluation réelle, USD", // lang: fr-ok
  "agents.releases.policy.stepUp": "Ancienneté de la connexion, minutes", // lang: fr-ok
  "agents.releases.policy.approvals": "Approbations d'autres personnes", // lang: fr-ok
  "agents.releases.policy.separation":
    "Ni le demandeur ni l'auteur de la révision n'approuvent", // lang: fr-ok
  "agents.releases.policy.straight":
    "Une révision enregistrée directement en production n'est jamais candidate : les conditions du test s'appliquent quand l'enregistrement va en test.", // lang: fr-ok
  "agents.releases.policy.loosening":
    "Assouplir une politique demande une connexion de moins de {minutes} min.", // lang: fr-ok
  "agents.releases.policy.save": "Enregistrer la politique", // lang: fr-ok
  "agents.releases.kind.publish": "Enregistrée", // lang: fr-ok
  "agents.releases.kind.promote": "Publiée", // lang: fr-ok
  "agents.releases.kind.rollback": "Restaurée", // lang: fr-ok
  "agents.releases.kind.withdraw": "Retirée", // lang: fr-ok
  "agents.releases.kind.baseline": "Avant les canaux", // lang: fr-ok
  "agents.releases.status.done": "terminée", // lang: fr-ok
  "agents.releases.status.pending": "en attente d'approbation", // lang: fr-ok
  "agents.releases.status.rejected": "rejetée", // lang: fr-ok
  "agents.releases.status.cancelled": "annulée", // lang: fr-ok
  "agents.releases.status.superseded": "remplacée", // lang: fr-ok
  "agents.releases.noRelease": "Aucune publication pour l'instant", // lang: fr-ok
  "agents.releases.noReleaseBody":
    "L'historique commence avec la première révision.", // lang: fr-ok
  "agents.releases.historyTitle": "Historique des publications", // lang: fr-ok
  "agents.releases.col.when": "Quand", // lang: fr-ok
  "agents.releases.col.what": "Quoi", // lang: fr-ok
  "agents.releases.col.channel": "Canal", // lang: fr-ok
  "agents.releases.col.revision": "Révision", // lang: fr-ok
  "agents.releases.col.by": "Par", // lang: fr-ok
  "agents.releases.out": "v{version} retirée", // lang: fr-ok
  "agents.releases.lead":
    "Une révision ne change jamais ; la production et le test pointent chacun sur une. Enregistrer une révision et la mettre en service sont deux gestes distincts.", // lang: fr-ok
  "agents.releases.readOnly": "Lecture seule pour vous", // lang: fr-ok
  "agents.releases.manage": "Gérer les publications", // lang: fr-ok
  "agents.agentPage.tab.overview": "Vue d'ensemble", // lang: fr-ok
  "agents.agentPage.tab.definition": "Définition", // lang: fr-ok
  "agents.agentPage.tab.lifecycle": "Cycle de vie", // lang: fr-ok
  "agents.agentPage.tab.runs": "Exécutions", // lang: fr-ok
  "agents.agentPage.tab.access": "Accès", // lang: fr-ok
  "agents.agentPage.tab.contents": "Contenu", // lang: fr-ok
  "agents.contents.intro": "Le contenu brut de cette version, en fichiers : sa définition (agent.yaml), ses consignes, son code source quand la plateforme le détient, et les fichiers des compétences qu'elle lie. En lecture seule. C'est ce dont l'agent est fait, pas ce qu'une exécution a reçu : aucun prompt n'est conservé.", // lang: fr-ok
  "agents.contents.files": "Fichiers de la v{version}", // lang: fr-ok
  "agents.contents.readingTree": "Lecture de la source et des compétences…", // lang: fr-ok
  "agents.contents.reading": "Lecture du fichier…", // lang: fr-ok
  "agents.contents.noFile": "Cette version n'a pas ce fichier.", // lang: fr-ok
  "agents.contents.copyFile": "Copier le fichier", // lang: fr-ok
  "agents.contents.download": "Télécharger le fichier", // lang: fr-ok
  "agents.contents.plainText": "Texte brut", // lang: fr-ok
  "agents.contents.binary": "Un fichier binaire ({size}) : il n'est pas affiché.", // lang: fr-ok
  "agents.contents.tooLarge": "{size} : plus que le 1 Mio qu'affiche la console.", // lang: fr-ok
  "agents.contents.fileUnreadable": "Ce fichier ne peut pas être lu ({reason}).", // lang: fr-ok
  "agents.contents.imageNote": "Cette version exécute l'image {image}. Ses fichiers sont dans l'image et ne se lisent pas depuis la console.", // lang: fr-ok
  "agents.contents.codeNote": "Cette version exécute l'image {image} de l'opérateur avec la commande {command}. Ses fichiers sont dans l'image et ne se lisent pas depuis la console.", // lang: fr-ok
  "agents.contents.sourceUnreadable": "Le zip source de cette version ne peut pas être lu ({reason}).", // lang: fr-ok
  "agents.contents.skillUnreadable": "Vous ne pouvez pas lire cette compétence ({reason}).", // lang: fr-ok
  "agents.contents.compare.with": "Comparer avec", // lang: fr-ok
  "agents.contents.compare.none": "Rien (cette version seule)", // lang: fr-ok
  "agents.contents.compare.files": "Fichiers de v{older} et v{newer}", // lang: fr-ok
  "agents.contents.compare.summary": "De v{older} à v{newer} : {modified} modifiés, {added} ajoutés, {deleted} supprimés.", // lang: fr-ok
  "agents.contents.compare.noChange": "Aucun fichier n'a changé entre v{older} et v{newer}.", // lang: fr-ok
  "agents.contents.compare.mark.M": "modifié", // lang: fr-ok
  "agents.contents.compare.mark.A": "ajouté", // lang: fr-ok
  "agents.contents.compare.mark.D": "supprimé", // lang: fr-ok
  "agents.contents.compare.same": "Ce fichier est le même en v{older} et en v{newer}.", // lang: fr-ok
  "agents.contents.compare.unreadable": "v{version} : {reason} Les deux versions de ce fichier ne sont pas comparées.", // lang: fr-ok
  "agents.contents.compare.tooLarge": "Trop de lignes diffèrent pour les comparer ici : ouvrez chaque version seule.", // lang: fr-ok
  "agents.contents.compare.folded": "{count} lignes inchangées", // lang: fr-ok
  "agents.contents.compare.caption": "{path} : v{older} à gauche, v{newer} à droite", // lang: fr-ok
  "agents.contents.compare.removed": "supprimé :", // lang: fr-ok
  "agents.contents.compare.added": "ajouté :", // lang: fr-ok
  "agents.contents.compare.absent": "Absent de v{version}", // lang: fr-ok
  "agents.contents.explorer": "Explorateur", // lang: fr-ok
  "agents.contents.goToFile": "Aller au fichier", // lang: fr-ok
  "agents.contents.openFiles": "Fichiers ouverts", // lang: fr-ok
  "agents.contents.closeTab": "Fermer {name}", // lang: fr-ok
  "agents.contents.quickOpen": "Aller à un fichier", // lang: fr-ok
  "agents.contents.quickOpenField": "Nom ou chemin du fichier", // lang: fr-ok
  "agents.contents.quickOpenPlaceholder": "Tapez une partie du chemin d'un fichier", // lang: fr-ok
  "agents.contents.quickOpenNone": "Aucun fichier ne correspond.", // lang: fr-ok
  "agents.contents.facts.title": "Ce que c'est", // lang: fr-ok
  "agents.contents.facts.show": "Afficher ce que c'est", // lang: fr-ok
  "agents.contents.facts.hide": "Masquer ce que c'est", // lang: fr-ok
  "agents.contents.facts.kind": "Nature", // lang: fr-ok
  "agents.contents.facts.kind.prompt": "Agent à prompt", // lang: fr-ok
  "agents.contents.facts.kind.voice": "Agent vocal", // lang: fr-ok
  "agents.contents.facts.kind.code": "Agent de code (une image de l'opérateur)", // lang: fr-ok
  "agents.contents.facts.kind.hostedZip": "Agent hébergé, construit depuis un zip source", // lang: fr-ok
  "agents.contents.facts.kind.hostedImage": "Agent hébergé, depuis une image", // lang: fr-ok
  "agents.contents.facts.kind.remote": "Agent distant (A2A)", // lang: fr-ok
  "agents.contents.facts.kind.backend": "Agent de code d'un backend", // lang: fr-ok
  "agents.contents.facts.runtime": "Environnement d'exécution", // lang: fr-ok
  "agents.contents.facts.image": "Image du conteneur", // lang: fr-ok
  "agents.contents.facts.entryPoint": "Point d'entrée", // lang: fr-ok
  "agents.contents.facts.protocols": "Protocoles et port", // lang: fr-ok
  "agents.contents.facts.port": "sur le port {port}", // lang: fr-ok
  "agents.contents.facts.source": "Zip source", // lang: fr-ok
  "agents.contents.facts.sourceSize": "{files} fichiers, {size}", // lang: fr-ok
  "agents.contents.facts.dependencies": "Dépendances", // lang: fr-ok
  "agents.contents.facts.unpinned": "non épinglée", // lang: fr-ok
  "agents.contents.facts.built": "Image construite", // lang: fr-ok
  "agents.contents.facts.env": "Variables d'environnement (noms seulement)", // lang: fr-ok
  "agents.contents.facts.noEnv": "Aucune", // lang: fr-ok
  "agents.contents.facts.importedBy": "Importé par", // lang: fr-ok
  "agents.contents.facts.importedByNone": "Aucun des fichiers ouverts", // lang: fr-ok
  "agents.contents.facts.importedByScope": "Parmi les fichiers Python ouverts dans un onglet.", // lang: fr-ok
  "agents.agentPage.reading": "Lecture de l'agent…", // lang: fr-ok
  "agents.agentPage.internal": "Interne", // lang: fr-ok
  "agents.agentPage.ownedBy": "Appartient à {owner}", // lang: fr-ok
  "agents.agentPage.expires": "Expire le {when}", // lang: fr-ok
  "agents.agentPage.forkHint":
    "Copiez-le dans l'une de vos portées et modifiez la copie.", // lang: fr-ok
  "agents.agentPage.sections": "Sections de {name}", // lang: fr-ok
  "agents.agentPage.status": "Statut de l'agent", // lang: fr-ok
  "agents.agentPage.suspend": "Suspendre", // lang: fr-ok
  "agents.agentPage.revokedForGood":
    "Révoqué définitivement : son prochain appel est refusé.", // lang: fr-ok
  "agents.agentPage.revokeEllipsis": "Révoquer…", // lang: fr-ok
  "agents.agentPage.stopA": "Arrêter cet agent ? Il est", // lang: fr-ok
  "agents.agentPage.stopSuspended": "suspendu", // lang: fr-ok
  "agents.agentPage.stopB":
    ", pour que rien de nouveau ne démarre ; puis ses exécutions en cours, dans tous les projets, sont annulées, ses sessions ouvertes fermées et ses tours de conversation annulés. Leurs tâches attendent une personne. Le réactiver ne relance rien de lui-même.", // lang: fr-ok
  "agents.agentPage.stop": "Arrêter l'agent", // lang: fr-ok
  "agents.agentPage.stopEllipsis": "Arrêter l'agent…", // lang: fr-ok
  "agents.agentPage.suspended": "Suspendu.", // lang: fr-ok
  "agents.agentPage.runsOne": "1 exécution annulée", // lang: fr-ok
  "agents.agentPage.runsMany": "{count} exécutions annulées", // lang: fr-ok
  "agents.agentPage.sessionsOne": "1 session fermée", // lang: fr-ok
  "agents.agentPage.sessionsMany": "{count} sessions fermées", // lang: fr-ok
  "agents.agentPage.turnsOne": "1 tour de conversation annulé", // lang: fr-ok
  "agents.agentPage.turnsMany": "{count} tours de conversation annulés", // lang: fr-ok
  "agents.agentPage.notStopped":
    "Pas encore arrêtés (la réconciliation réessaie) :", // lang: fr-ok
  "agents.agentPage.last30": "30 derniers jours", // lang: fr-ok
  "agents.agentPage.runsLine":
    "{runs} ({succeeded} réussies, {failed} échouées)", // lang: fr-ok
  "agents.agentPage.cost": "Coût", // lang: fr-ok
  "agents.agentPage.today": "Aujourd'hui", // lang: fr-ok
  "agents.agentPage.ofBudget": " sur {budget}", // lang: fr-ok
  "agents.agentPage.newVersion": "Nouvelle version (v{version})", // lang: fr-ok
  "agents.agentPage.editing": "Modification v{base} → v{next}", // lang: fr-ok
  "agents.agentPage.noRun": "Aucune exécution pour l'instant", // lang: fr-ok
  "agents.agentPage.noRunBody": "Un workflow qui nomme cet agent l'exécute.", // lang: fr-ok
  "agents.agentPage.latestRuns": "Dernières exécutions", // lang: fr-ok
  "agents.agentPage.started": "Démarrée", // lang: fr-ok
  "agents.agentPage.stage": "Étape", // lang: fr-ok
  "agents.agentPage.attempt": "{stage} · tentative {attempt}", // lang: fr-ok
  "agents.agentPage.clients": "Clients MCP agissant en tant que cet agent", // lang: fr-ok
  "agents.agentPage.noClient":
    "Aucun client pour l'instant : attachez l'un de vos jetons MCP ci-dessous.", // lang: fr-ok
  "agents.agentPage.attachedBy": " · attaché par {who}", // lang: fr-ok
  "agents.agentPage.detach": "Détacher", // lang: fr-ok
  "agents.agentPage.attachToken": "Attacher l'un de vos jetons MCP", // lang: fr-ok
  "agents.agentPage.attach": "Attacher", // lang: fr-ok
  "agents.agentPage.findToken": "Trouver un jeton MCP", // lang: fr-ok
  "agents.agentPage.findTokenPlaceholder": "Trouver un jeton", // lang: fr-ok
  "agents.builder.servedOrg": "tous les projets de l'organisation", // lang: fr-ok
  "agents.builder.servedProjects": "projets {projects}", // lang: fr-ok
  "agents.builder.noProjectYet": "aucun projet pour l'instant", // lang: fr-ok
  "agents.builder.servedGroups": "les projets de {groups}", // lang: fr-ok
  "agents.builder.noGroupYet": "aucun groupe pour l'instant", // lang: fr-ok
  "agents.builder.runtime.acp": "Agent de code (backend ACP)", // lang: fr-ok
  "agents.builder.runtime.code": "Code (image)", // lang: fr-ok
  "agents.builder.slugReserved":
    "`{slug}` est réservé : c'est une page de la console.", // lang: fr-ok
  "agents.builder.slugPattern":
    "Utilisez des minuscules, des chiffres et des tirets, en commençant par une lettre (2 à 63 caractères).", // lang: fr-ok
  "agents.builder.publishedProduction": "v{version} est en production", // lang: fr-ok
  "agents.builder.publishedTesting":
    "v{version} enregistrée et envoyée en test", // lang: fr-ok
  "agents.builder.publishedStill":
    "v{version} enregistrée ; la production exécute toujours v{stable}", // lang: fr-ok
  "agents.builder.publishedSaved": "v{version} enregistrée", // lang: fr-ok
  "agents.builder.codeNeeds":
    "Un agent de code demande une image et une commande.", // lang: fr-ok
  "agents.builder.registered": "{name} enregistré en v{version}", // lang: fr-ok
  "agents.builder.registeredDraft":
    "{name} enregistré en v{version}, comme brouillon", // lang: fr-ok
  "agents.builder.keepPinned":
    "{sentence} ; les projets gardent la version qu'ils ont épinglée", // lang: fr-ok
  "agents.builder.newVersionOf": "Nouvelle version de {name}", // lang: fr-ok
  "agents.builder.basics": "L'essentiel", // lang: fr-ok
  "agents.builder.slug": "Identifiant", // lang: fr-ok
  "agents.builder.slugHint":
    "Minuscules, chiffres et tirets ; il ne change plus une fois l'agent créé.", // lang: fr-ok
  "agents.builder.releaseHint":
    "Une révision enregistrée va d'abord en test, et la production ne prend qu'une révision testée. Décochez-la et chaque révision enregistrée va directement en production. Modifiable plus tard, dans l'onglet Cycle de vie de l'agent.", // lang: fr-ok
  "agents.builder.modelHint":
    "Un profil suit la correspondance du projet ; un modèle est fixe.", // lang: fr-ok
  "agents.builder.projectProfile": "Le profil du projet", // lang: fr-ok
  "agents.builder.profiles": "Profils", // lang: fr-ok
  "agents.builder.models": "Modèles", // lang: fr-ok
  "agents.builder.disabledByOrg": "{model} (désactivé par l'organisation)", // lang: fr-ok
  "agents.builder.runtimeHint":
    "Un agent de code de l'exécuteur, ou un agent que vous avez écrit en code, livré dans une image nommée par votre opérateur.", // lang: fr-ok
  "agents.builder.backendHint":
    "L'environnement de l'agent ; vide : celui par défaut du projet.", // lang: fr-ok
  "agents.builder.projectDefault": "Celui par défaut du projet", // lang: fr-ok
  "agents.builder.disabled": " (désactivé)", // lang: fr-ok
  "agents.builder.imageHint":
    "Une image que votre opérateur a nommée et épinglée ; la plateforme ne tire que celles-ci.", // lang: fr-ok
  "agents.builder.noImage":
    "Votre opérateur n'a encore nommé aucune image (global.images.agents du chart).", // lang: fr-ok
  "agents.builder.chooseImage": "Choisissez une image", // lang: fr-ok
  "agents.builder.unknownImage": "{image} (inconnue)", // lang: fr-ok
  "agents.builder.command": "Commande", // lang: fr-ok
  "agents.builder.commandHint":
    "Le programme que l'exécuteur lance dans l'image, un argument par ligne. Il parle ACP sur l'entrée et la sortie standard : le tranibor-agent-sdk s'en charge.", // lang: fr-ok
  "agents.builder.modelApi": "API du modèle", // lang: fr-ok
  "agents.builder.modelApiHint":
    "L'API que le code appelle via la passerelle, avec la clé propre à l'exécution.", // lang: fr-ok
  "agents.builder.openaiCompatible": "Compatible OpenAI", // lang: fr-ok
  "agents.builder.budgetRun": "Budget par exécution (USD)", // lang: fr-ok
  "agents.builder.budgetDay": "Budget par jour (USD)", // lang: fr-ok
  "agents.builder.budgetMonth": "Budget par mois (USD)", // lang: fr-ok
  "agents.builder.release": "Publication", // lang: fr-ok
  "agents.builder.throughTesting": "via le test (recommandé)", // lang: fr-ok
  "agents.builder.straight": "directement en production", // lang: fr-ok
  "agents.builder.releaseThroughTesting": "Publier via le test (recommandé)", // lang: fr-ok
  "agents.builder.failingEvals": "Cas d'évaluation en échec", // lang: fr-ok
  "agents.builder.createActivate": "Créer et activer", // lang: fr-ok
  "agents.builder.back": "← Retour à la description", // lang: fr-ok
  "agents.builder.whatChanged": "Ce qui a changé et pourquoi", // lang: fr-ok
  "agents.builder.messagePlaceholder": "Resserrer le budget d'exécution", // lang: fr-ok
  "agents.builder.count": "{count} sur {max}", // lang: fr-ok
  "agents.builder.publish": "Publier v{version}", // lang: fr-ok
  "agents.builder.discardOne": "Abandonner 1 modification ?", // lang: fr-ok
  "agents.builder.discardMany": "Abandonner {count} modifications ?", // lang: fr-ok
  "agents.builder.discard": "Abandonner", // lang: fr-ok
  "agents.builder.keepEditing": "Continuer à modifier", // lang: fr-ok
  "agents.builder.staleBy":
    "v{latest} a été publiée par {author} depuis que vous êtes parti de v{base}.", // lang: fr-ok
  "agents.builder.stale":
    "v{latest} a été publiée depuis que vous êtes parti de v{base}.", // lang: fr-ok
  "agents.builder.compare": "Comparer v{base} → v{latest}", // lang: fr-ok
  "agents.builder.newTab":
    " (s'ouvre dans un nouvel onglet : vos modifications restent ici)", // lang: fr-ok
  "agents.builder.onTop": "Publier par-dessus v{version}", // lang: fr-ok
  "agents.builder.sideLabel": "Essai et coûts", // lang: fr-ok
  "agents.builder.trialCosts": "Essai et coûts", // lang: fr-ok
  "agents.builder.sidePanel": "Panneau latéral", // lang: fr-ok
  "agents.builder.costsTab": "Ce qu'il coûte et permet", // lang: fr-ok
  "agents.builder.changesTab": "Modifications ({count})", // lang: fr-ok
  "agents.builder.sourcesIntro":
    "Pour chaque source, laissez le choix au projet (le champ reste hors de la version) ou nommez exactement ce que l'agent utilise. Une exécution reçoit ce que la version nomme ET ce que son projet et le déploiement autorisent.", // lang: fr-ok
  "agents.builder.workspaceIntro":
    "Le dépôt vient du projet qui exécute l'agent. Avec aucun, rien n'est cloné et l'hôte du dépôt n'est pas sur le réseau de l'exécution ; avec lecture, l'exécution le clone et ne peut écrire que ses livrables.", // lang: fr-ok
  "agents.builder.networkIntro":
    "Les hôtes qu'une exécution de cet agent peut atteindre. Il ne peut que restreindre la politique du projet et l'accès réseau de l'organisation, jamais les élargir.", // lang: fr-ok
  "agents.builder.brokerNote":
    "À l'exécution, le courtier les croise avec les autorisations du projet (un projet ne fait que restreindre) et, pour un agent externe, avec les droits de son humain.", // lang: fr-ok
  "agents.builder.nothingChanged":
    "Rien n'a encore changé : modifiez un champ et il s'affiche ici, comparé à la version de départ.", // lang: fr-ok
  "agents.builder.instructionsHint": "Vide : le guide du rôle s'applique.", // lang: fr-ok
  "agents.builder.variables": "Quelles variables puis-je utiliser ?", // lang: fr-ok
  "agents.builder.varsA":
    "Les consignes sont un modèle rendu dans un bac à sable : il lit", // lang: fr-ok
  "agents.builder.and": "et", // lang: fr-ok
  "agents.builder.varsB":
    ", et rien d'autre. La plateforme ajoute son cadre après — le contrat de sortie et les invariants — que les consignes ne peuvent pas modifier.", // lang: fr-ok
  "agents.builder.outputLanguage": "Langue de réponse", // lang: fr-ok
  "agents.builder.outputLanguageHint":
    "Ce qu'on lit de cet agent est écrit dans cette langue. Les clés et identifiants du résultat restent en anglais.", // lang: fr-ok
  "agents.builder.defaultEnglish": "Par défaut : anglais", // lang: fr-ok
  "agents.builder.noSkill":
    "Aucune — le guide de son rôle est tout ce qu'il lit.", // lang: fr-ok
  "agents.builder.latest": " (la plus récente)", // lang: fr-ok
  "agents.builder.addSkill": "Ajouter une compétence", // lang: fr-ok
  "agents.builder.latestEachRun": "La plus récente, lue à chaque exécution", // lang: fr-ok
  "agents.builder.pinnedVersion": "v{version}, épinglée", // lang: fr-ok
  "agents.builder.notInstalled": "Pas encore installée ?", // lang: fr-ok
  "agents.builder.browseSkills": "Parcourir la bibliothèque de compétences", // lang: fr-ok
  "agents.builder.toolsMcp": "Outils (serveurs MCP)", // lang: fr-ok
  "agents.builder.mcpIntroA":
    "Les connecteurs MCP de l'organisation, et les outils de chacun que l'agent peut appeler : des noms, ou des motifs comme", // lang: fr-ok
  "agents.builder.mcpIntroB":
    ". Aucun : les outils que la plateforme donne à une exécution de son projet.", // lang: fr-ok
  "agents.builder.toolPatterns": "Motifs d'outils de {server}", // lang: fr-ok
  "agents.builder.addServer": "Ajouter un serveur", // lang: fr-ok
  "agents.builder.add": "Ajouter", // lang: fr-ok
  "agents.builder.noConnector":
    "Aucun connecteur MCP dans l'organisation pour l'instant : un administrateur en déclare un, ou en installe un depuis", // lang: fr-ok
  "agents.builder.theLibrary": "la bibliothèque", // lang: fr-ok
  "agents.builder.inherit": "Hériter du projet", // lang: fr-ok
  "agents.builder.onlyThese": "Seulement ceux-ci", // lang: fr-ok
  "agents.builder.emptySource":
    "Vide : une exécution ne reçoit rien de cette source.", // lang: fr-ok
  "agents.builder.catalogueTools": "Outils du catalogue", // lang: fr-ok
  "agents.builder.catalogueHint":
    "Des noms, ou group:<nom> pour un groupe du catalogue du déploiement.", // lang: fr-ok
  "agents.builder.catalogueAria":
    "Outils du catalogue, un nom ou group:<nom> chacun", // lang: fr-ok
  "agents.builder.extensionTools": "Outils de plugin", // lang: fr-ok
  "agents.builder.extensionHint":
    "Les plugins dont l'agent utilise les outils, par nom.", // lang: fr-ok
  "agents.builder.extensionAria": "Plugins, par nom", // lang: fr-ok
  "agents.builder.webTools": "Outils web", // lang: fr-ok
  "agents.builder.webHint": "Les outils web encadrés : lecture et recherche.", // lang: fr-ok
  "agents.builder.defaultChoice": "Par défaut : {label}", // lang: fr-ok
  "agents.builder.hosts": "Hôtes", // lang: fr-ok
  "agents.builder.sameAsProject": "Comme la politique du projet", // lang: fr-ok
  "agents.builder.noInternet": "Pas d'internet", // lang: fr-ok
  "agents.builder.onlyHosts": "Seulement ces hôtes", // lang: fr-ok
  "agents.builder.allowedHosts": "Hôtes autorisés", // lang: fr-ok
  "agents.builder.allowedHostsHint":
    "Un par ligne. Un nom d'hôte couvre ses sous-domaines ; *.example.com ne couvre que les sous-domaines.", // lang: fr-ok
  "agents.builder.nameOneHost":
    "Nommez au moins un hôte : sans hôte, l'agent n'a pas d'internet.", // lang: fr-ok
  "agents.builder.wouldBeRefused": " — la publication serait refusée.", // lang: fr-ok
  "agents.builder.perHost": "Requêtes par minute, par hôte", // lang: fr-ok
  "agents.builder.perHostHint":
    "Courtoisie : nouvelles connexions qu'une exécution ouvre vers un hôte. Vide : celle du projet.", // lang: fr-ok
  "agents.builder.builtinWeb": "Outils web intégrés", // lang: fr-ok
  "agents.builder.builtinWebHint":
    "WebFetch et WebSearch propres à la CLI de l'agent. Ils ne font que restreindre : désactivés ici, désactivés pour cet agent.", // lang: fr-ok
  "agents.builder.asPolicy": "Selon la politique", // lang: fr-ok
  "agents.builder.off": "Désactivés", // lang: fr-ok
  "agents.builder.noBase": "Aucune — il ne lit aucune base de connaissances.", // lang: fr-ok
  "agents.builder.addBase": "Ajouter une base de connaissances", // lang: fr-ok
  "agents.builder.readIt": "La lire", // lang: fr-ok
  "agents.builder.noBaseInOrg":
    "Aucune base de connaissances dans l'organisation pour l'instant.", // lang: fr-ok
  "agents.builder.notThere": "Absente ?", // lang: fr-ok
  "agents.builder.createBase": "Créer une base de connaissances", // lang: fr-ok
  "agents.builder.opensNewTab":
    "(s'ouvre dans un nouvel onglet), puis revenez.", // lang: fr-ok
  "agents.builder.versionCosts": "Ce que cette version coûte et permet", // lang: fr-ok
  "agents.builder.profileDecides":
    "Le profil du projet pour son rôle et sa taille décide.", // lang: fr-ok
  "agents.builder.eachProjectMaps":
    "chaque projet l'associe à un modèle dans ses paramètres.", // lang: fr-ok
  "agents.builder.priceIn": "{usd} en entrée", // lang: fr-ok
  "agents.builder.priceOut": "{usd} en sortie", // lang: fr-ok
  "agents.builder.per1000": " pour 1 000 jetons", // lang: fr-ok
  "agents.builder.orgPrice": " (le prix de l'organisation).", // lang: fr-ok
  "agents.builder.notAModel":
    "désactivé par l'organisation, ou absent de la passerelle — une exécution ne pourrait pas le résoudre, et une nouvelle version ne peut pas le nommer.", // lang: fr-ok
  "agents.builder.codeRunsIn": "Votre code s'exécute dans l'image", // lang: fr-ok
  "agents.builder.codeRunsB":
    ", lancée par l'exécuteur. Les appels d'outils et les écritures faits via le SDK passent d'abord par la garde de l'exécuteur, et comptent comme des tours.", // lang: fr-ok
  "agents.builder.spending": "Dépenses", // lang: fr-ok
  "agents.builder.runStops": "Une exécution s'arrête à {usd}", // lang: fr-ok
  "agents.builder.runStopsProject":
    "Une exécution s'arrête au budget du projet pour son rôle", // lang: fr-ok
  "agents.builder.dailyCap":
    " ; plus de nouvelle exécution une fois {usd} dépensés dans la journée.", // lang: fr-ok
  "agents.builder.noDailyCap": " ; pas de plafond quotidien propre.", // lang: fr-ok
  "agents.builder.monthlyAlerts":
    " Alertes à 50, 80 et 100 % de {usd} par mois ; suspendu à 100 %.", // lang: fr-ok
  "agents.builder.turns": "{count} tours", // lang: fr-ok
  "agents.builder.roleTurns": "Les tours du rôle", // lang: fr-ok
  "agents.builder.minutes": "{count} minutes", // lang: fr-ok
  "agents.builder.roleMinutes": "les minutes du rôle", // lang: fr-ok
  "agents.builder.atMost": "au plus. Un projet ne peut que les restreindre.", // lang: fr-ok
  "agents.builder.skillsLaid":
    "{count} compétence(s), déposée(s) là où son backend les lit et vérifiée(s) par rapport à leur empreinte.", // lang: fr-ok
  "agents.builder.skillUnusable":
    "Une compétence qu'il porte n'est pas utilisable : l'exécution s'arrêterait.", // lang: fr-ok
  "agents.builder.noServer":
    "Aucun serveur MCP propre : les outils que la plateforme donne à une exécution de son projet.", // lang: fr-ok
  "agents.builder.noOperation": "Aucune opération ne correspond à ses motifs.", // lang: fr-ok
  "agents.builder.calledFreely": "appelée librement", // lang: fr-ok
  "agents.builder.asksPerson": "chaque appel demande une personne", // lang: fr-ok
  "agents.builder.aCall": ", {usd} par appel", // lang: fr-ok
  "agents.builder.notABase":
    "pas une base de l'organisation : une exécution s'arrêterait.", // lang: fr-ok
  "agents.builder.servedLine": "{how} ; servie à {to}.", // lang: fr-ok
  "agents.builder.searchedWith": "interrogée avec knowledge_search", // lang: fr-ok
  "agents.builder.laidReadOnly":
    "déposée en lecture seule dans l'espace de travail", // lang: fr-ok
  "agents.builder.notServed":
    "Une exécution dans un projet auquel une base n'est pas servie s'arrête avant de démarrer.", // lang: fr-ok
  "agents.builder.noMemory":
    "Aucune mémoire : une exécution ne lit ni n'écrit ce que les exécutions précédentes ont appris.", // lang: fr-ok
  "agents.builder.inThisOrder":
    "Dans cet ordre : la première mémoire l'emporte sur un sujet que deux partagent.", // lang: fr-ok
  "agents.builder.opensNoTool": "Ouvre {what}.", // lang: fr-ok
  "agents.page.import": "Importer", // lang: fr-ok
  "agents.builder.effort": "Effort de raisonnement", // lang: fr-ok
  "agents.builder.effortHint":
    "L'intensité de la réflexion du modèle : plus d'effort est plus lent et plus cher. Une étape de workflow peut demander le sien.", // lang: fr-ok
  "agents.facts.label": "À propos de cet agent", // lang: fr-ok
  "agents.facts.kind": "Type", // lang: fr-ok
  "agents.facts.kindInternal":
    "S'exécute dans la plateforme à partir de ses propres versions. Fixé à la création de l'agent ; il ne change pas.", // lang: fr-ok
  "agents.facts.kindExternal":
    "Un client MCP hors de la plateforme agit en tant que cet agent avec un jeton rattaché. Fixé à la création de l'agent ; il ne change pas.", // lang: fr-ok
  "agents.facts.kindRemote":
    "Joint en A2A à une autre adresse ; la plateforme épingle sa carte. Fixé à la création de l'agent ; il ne change pas.", // lang: fr-ok
  "agents.facts.scope": "Portée", // lang: fr-ok
  "agents.facts.scopeChange":
    "Se change dans la carte Portée de l'onglet Vue d'ensemble.", // lang: fr-ok
  "agents.facts.scopeFork":
    "Elle ne se déplace pas : dupliquez l'agent pour modifier votre propre copie.", // lang: fr-ok
  "agents.facts.scopeLocked":
    "Seuls ses gestionnaires le déplacent vers une autre portée.", // lang: fr-ok
  "agents.facts.status": "État", // lang: fr-ok
  "agents.facts.statusHint":
    "S'il peut s'exécuter maintenant. Suspendre, Réactiver, Révoquer et Arrêter sont en haut à droite de cette page.", // lang: fr-ok
  "agents.facts.lifecycle": "Cycle de vie", // lang: fr-ok
  "agents.facts.lifecycleHint":
    "Où il en est de sa vie (brouillon, actif, déprécié, retiré) : se change dans l'onglet Cycle de vie.", // lang: fr-ok
  "agents.facts.version": "Livraison", // lang: fr-ok
  "agents.facts.productionHint":
    "La production exécute la version {version} (la plus récente est la v{latest}). Promouvoir une autre version la déplace, dans l'onglet Cycle de vie.", // lang: fr-ok
  "agents.facts.testing": "Test", // lang: fr-ok
  "agents.facts.testingHint":
    "Une version candidate essayée sur une part du travail avant la production : lancée, promue ou retirée dans l'onglet Cycle de vie.", // lang: fr-ok
  "agents.facts.release": "Approbation", // lang: fr-ok
  "agents.facts.pendingHint":
    "Une mise en production attend ses approbateurs : voir l'onglet Cycle de vie.", // lang: fr-ok
  "agents.agentPage.actions": "Actions sur l'agent", // lang: fr-ok
  "agents.composition.guardrailsNone": "Aucun qui lui soit propre : il s'exécute sous ceux de l'organisation et du projet.", // lang: fr-ok
  "agents.composition.guardrailsRules": "Règles : {deny} jamais, {ask} sur décision d'une personne, {allow} autorisées", // lang: fr-ok
  "agents.composition.guardrailsDefaultDeny": "Tout autre appel : refusé", // lang: fr-ok
  "agents.composition.guardrailsDefaultAsk": "Tout autre appel : une personne décide", // lang: fr-ok
  "agents.composition.guardrailsContent": "Contrôles de contenu : {checks}", // lang: fr-ok
  "agents.composition.guardrailsSee": "En détail, et ce que chaque projet ajoute : l'onglet Garde-fous", // lang: fr-ok
  "agents.guardrails.own.title": "Garde-fous de l'agent (v{version})", // lang: fr-ok
  "agents.guardrails.own.lead": "Ce que cette version porte dans tous les projets, quel que soit le projet. Ils changent en publiant une nouvelle version.", // lang: fr-ok
  "agents.guardrails.own.none": "Cette version n'écrit aucun garde-fou qui lui soit propre : elle s'exécute sous ceux de l'organisation et du projet, ci-dessous.", // lang: fr-ok
  "agents.guardrails.own.noInternet": "Réseau : aucun accès à internet", // lang: fr-ok
  "agents.guardrails.own.onlyHosts": "Réseau : seulement {hosts}", // lang: fr-ok
  "agents.guardrails.added.title": "Ce que l'organisation et un projet ajoutent", // lang: fr-ok
  "agents.guardrails.title": "Garde-fous", // lang: fr-ok
  "agents.guardrails.lead": "Ce qui garde cet agent est hors de lui : la plateforme, le runner et la passerelle de modèles contrôlent chaque appel, jamais l'agent lui-même. L'agent porte ses propres garde-fous dans tous les projets ; l'organisation et chaque projet ajoutent les leurs, et le plus strict l'emporte.", // lang: fr-ok
  "agents.guardrails.reading": "les garde-fous de l'agent", // lang: fr-ok
  "agents.guardrails.notSent":
    "L'API n'a pas envoyé les garde-fous pour ce projet.", // lang: fr-ok
  "agents.guardrails.rules": "Règles de permission", // lang: fr-ok
  "agents.guardrails.contentChecks": "Contrôles de contenu", // lang: fr-ok
  "agents.guardrails.limits": "Limites", // lang: fr-ok
  "agents.guardrails.tryCall": "Essayer un appel", // lang: fr-ok
  "agents.guardrails.content.injection": "Injection de prompt", // lang: fr-ok
  "agents.guardrails.content.secrets": "Secrets envoyés au modèle", // lang: fr-ok
  "agents.guardrails.content.pii": "Données personnelles", // lang: fr-ok
  "agents.guardrails.content.moderation": "Modération", // lang: fr-ok
  "agents.guardrails.content.deniedTopics": "Sujets interdits", // lang: fr-ok
  "agents.guardrails.content.grounding": "Ancrage dans les sources", // lang: fr-ok
  "agents.guardrails.mode.block": "Bloqué", // lang: fr-ok
  "agents.guardrails.mode.mask": "Masqué", // lang: fr-ok
  "agents.guardrails.mode.warn": "Signalé, sans bloquer", // lang: fr-ok
  "agents.guardrails.mode.ignore": "Ignoré", // lang: fr-ok
  "agents.guardrails.mode.off": "Désactivé", // lang: fr-ok
  "agents.guardrails.limit.calls": "Appels d'outils par exécution", // lang: fr-ok
  "agents.guardrails.limit.ticket": "Budget par ticket (taille {size})", // lang: fr-ok
  "agents.guardrails.limit.none": "Aucune limite", // lang: fr-ok
  "agents.guardrails.seeTab":
    "Ses garde-fous dans {project} : l'onglet Garde-fous", // lang: fr-ok
  "agents.guardrails.whereTitle": "D'où ils viennent, où les changer", // lang: fr-ok
  "agents.guardrails.where.ceiling": "Le plafond de l'organisation", // lang: fr-ok
  "agents.guardrails.where.ceilingBody":
    "Des règles, des planchers de contenu et des budgets qu'aucun projet ni aucun agent ne peut assouplir ; marqués verrouillés ci-dessus. Un administrateur de l'organisation les change.", // lang: fr-ok
  "agents.guardrails.where.ceilingLink": "Ouvrir le plafond de politique", // lang: fr-ok
  "agents.guardrails.where.project": "La politique de {project}", // lang: fr-ok
  "agents.guardrails.where.projectBody":
    "Les règles du projet, ses contrôles de contenu, ses appels d'outils par exécution, ses budgets et les hôtes que ses exécutions peuvent joindre. Son propriétaire les change.", // lang: fr-ok
  "agents.guardrails.where.projectLink": "Ouvrir les garde-fous du projet", // lang: fr-ok
  "agents.guardrails.where.networkLink": "Ouvrir son réseau", // lang: fr-ok
  "agents.guardrails.where.agent": "Cette version", // lang: fr-ok
  "agents.guardrails.where.agentBody":
    "Ses propres règles de permission, et l'ensemble fermé d'outils, de serveurs MCP, de connaissances et de mémoires qu'elle peut utiliser : publier une nouvelle version les change. La console lit les règles de la version ; elles s'écrivent dans son champ permissions.", // lang: fr-ok
  "agents.guardrails.where.agentLink": "Ouvrir sa définition", // lang: fr-ok
  "agents.guardrails.where.accessLink": "Ce qu'il atteint dans ce projet", // lang: fr-ok
  "agents.guardrails.where.egress": "Le réseau de l'organisation", // lang: fr-ok
  "agents.guardrails.where.egressBody":
    "Les hôtes que toute exécution de l'organisation peut joindre, au-dessus de la liste de chaque projet.", // lang: fr-ok
  "agents.guardrails.where.egressLink":
    "Ouvrir la liste des sorties autorisées", // lang: fr-ok
  "agents.effort.setInVersion":
    "fixé dans cette version ; une étape de workflow ou une conversation peut demander le sien", // lang: fr-ok
  "agents.effort.unset":
    "non fixé dans cette version : le fournisseur décide ; une étape de workflow ou une conversation peut demander le sien", // lang: fr-ok
  "agents.effort.change": "Le changer", // lang: fr-ok
  "agents.effort.where": "Voir la définition", // lang: fr-ok
  "agents.effort.ignored":
    "Ce modèle ne raisonne pas : l'effort n'est pas appliqué", // lang: fr-ok
  "agents.memorySearch.title": "Interroger sa mémoire", // lang: fr-ok
  "agents.memorySearch.link": "L'interroger", // lang: fr-ok
  "agents.memorySearch.lead":
    "Demandez à une mémoire que cette version utilise ce qu'elle contient : la même recherche que celle d'une exécution de l'agent. La mémoire d'un projet se lit dans un projet.", // lang: fr-ok
  "agents.memorySearch.none": "Cette version n'utilise aucune mémoire.", // lang: fr-ok
  "agents.memorySearch.definition": "Ouvrir sa définition", // lang: fr-ok
  "agents.memorySearch.memory": "Mémoire", // lang: fr-ok
  "agents.memorySearch.query": "Ce que vous cherchez", // lang: fr-ok
  "agents.memorySearch.placeholder": "un sujet, une décision, un mot", // lang: fr-ok
  "agents.memorySearch.search": "Rechercher", // lang: fr-ok
  "agents.memorySearch.open":
    "Ouvrir cette mémoire : relire ce que les agents ont proposé, l'exporter", // lang: fr-ok
  "agents.memorySearch.reading": "la mémoire de l'agent", // lang: fr-ok
  "agents.model.notAllowedSuffix": " — non autorisé pour ces données", // lang: fr-ok
  "agents.model.notAllowedCount": "Modèles non autorisés pour ces données ({count})", // lang: fr-ok
  "agents.model.seeUse": "Voir pour quelles données ce modèle est utilisable", // lang: fr-ok
  "agents.model.wouldBeRefused": "Serait refusé si la politique de données était appliquée.", // lang: fr-ok
  "agents.model.wouldBeRefusedCount": "Modèles qui seraient refusés si la politique de données était appliquée ({count})", // lang: fr-ok
  "agents.model.forbiddenNow":
    "Ce modèle n'est plus autorisé pour les données que cet agent peut atteindre : ses exécutions seront refusées quand la politique est appliquée.", // lang: fr-ok
  "agents.model.alias": "alias « {alias} »", // lang: fr-ok
  "agents.model.route": "Résolu par {route}", // lang: fr-ok
  "agents.model.unversioned":
    "La passerelle ne nomme pas le modèle du fournisseur derrière cet alias : son opérateur l'indique dans le model_info.provider_model du déploiement.", // lang: fr-ok
  "agents.rules.group.deny": "Jamais", // lang: fr-ok
  "agents.rules.group.denyHint": "Refusé, quel que soit le demandeur.", // lang: fr-ok
  "agents.rules.group.ask": "Une personne décide", // lang: fr-ok
  "agents.rules.group.askHint": "L'exécution attend qu'une personne approuve.", // lang: fr-ok
  "agents.rules.group.allow": "Autorisé", // lang: fr-ok
  "agents.rules.group.allowHint": "Personne n'est sollicité.", // lang: fr-ok
  "agents.rules.level.ceiling": "organisation", // lang: fr-ok
  "agents.rules.level.project": "projet", // lang: fr-ok
  "agents.rules.level.agent": "agent", // lang: fr-ok
  "agents.rules.level.platform": "plateforme", // lang: fr-ok
  "agents.rules.locked": "(verrouillé : les niveaux inférieurs ne peuvent pas le modifier)", // lang: fr-ok
  "agents.rules.none": "Aucune règle n'est écrite : les agents peuvent faire ce que permettent les outils qui leur sont donnés.", // lang: fr-ok
  "agents.rules.legacy": "d'une ancienne liste", // lang: fr-ok
  "agents.rules.setBy": "Fixé par", // lang: fr-ok
  "agents.rules.conditional": "sous condition", // lang: fr-ok
  "agents.rules.written": "Chaque règle en une phrase, et telle qu'elle est écrite", // lang: fr-ok
  "agents.rules.name.mcp": "Outils MCP", // lang: fr-ok
  "agents.rules.name.connector": "Opérations de connecteur", // lang: fr-ok
  "agents.rules.name.shell": "Commandes shell", // lang: fr-ok
  "agents.rules.name.read": "Lecture de fichiers", // lang: fr-ok
  "agents.rules.name.write": "Écriture de fichiers", // lang: fr-ok
  "agents.rules.name.egress": "Hôtes réseau", // lang: fr-ok
  "agents.rules.name.model": "Modèles", // lang: fr-ok
  "agents.rules.name.other": "Autre règle", // lang: fr-ok
  "agents.rules.kind.mcp": "Un outil d'un serveur MCP", // lang: fr-ok
  "agents.rules.kind.connector": "Une opération d'un connecteur", // lang: fr-ok
  "agents.rules.kind.shell": "Une commande shell", // lang: fr-ok
  "agents.rules.kind.read": "La lecture de fichiers", // lang: fr-ok
  "agents.rules.kind.write": "L'écriture de fichiers", // lang: fr-ok
  "agents.rules.kind.egress": "L'accès à un hôte", // lang: fr-ok
  "agents.rules.kind.model": "L'usage d'un modèle", // lang: fr-ok
  "agents.rules.target.mcp": "Serveur", // lang: fr-ok
  "agents.rules.target.connector": "Type de connecteur", // lang: fr-ok
  "agents.rules.target.shell": "Commande", // lang: fr-ok
  "agents.rules.target.read": "Chemin", // lang: fr-ok
  "agents.rules.target.write": "Chemin", // lang: fr-ok
  "agents.rules.target.egress": "Hôte", // lang: fr-ok
  "agents.rules.target.model": "Fournisseur/modèle", // lang: fr-ok
  "agents.rules.targetHint.mcp": "Serveur (ou * pour tous)", // lang: fr-ok
  "agents.rules.targetHint.connector": "Type de connecteur (argocd, github, ...)", // lang: fr-ok
  "agents.rules.targetHint.shell": "Commande (un préfixe se termine par *)", // lang: fr-ok
  "agents.rules.targetHint.read": "Chemin (secrets/**)", // lang: fr-ok
  "agents.rules.targetHint.write": "Chemin (dist/**)", // lang: fr-ok
  "agents.rules.targetHint.egress": "Hôte (*.example.com)", // lang: fr-ok
  "agents.rules.targetHint.model": "Fournisseur/modèle (openai/*)", // lang: fr-ok
  "agents.rules.whatHappens": "Ce qui se passe", // lang: fr-ok
  "agents.rules.neverAllowed": "Jamais autorisé", // lang: fr-ok
  "agents.rules.whichKind": "Quel type d'appel", // lang: fr-ok
  "agents.rules.toolHint": "Outil (delete_* pour une famille)", // lang: fr-ok
  "agents.rules.operationHint": "Opération (sync, ...)", // lang: fr-ok
  "agents.rules.argument": "Seulement quand cet argument ... (facultatif)", // lang: fr-ok
  "agents.rules.pattern": "... correspond à (un motif avec *)", // lang: fr-ok
  "agents.rules.previewEmpty": "Remplissez les champs : la phrase apparaît ici.", // lang: fr-ok
  "agents.rules.add": "Ajouter cette règle", // lang: fr-ok
  "agents.rules.verdict.allow": "Autorisé", // lang: fr-ok
  "agents.rules.verdict.ask": "Une personne doit approuver", // lang: fr-ok
  "agents.rules.verdict.deny": "Refusé", // lang: fr-ok
  "agents.rules.tool": "Outil", // lang: fr-ok
  "agents.rules.operation": "Opération", // lang: fr-ok
  "agents.rules.arguments": "Arguments (nom=valeur, ...)", // lang: fr-ok
  "agents.rules.argumentsBad": "Écrivez les arguments sous la forme nom=valeur, séparés par des virgules.", // lang: fr-ok
  "agents.rules.try": "Essayer cet appel", // lang: fr-ok
  "agents.rules.tryFailed": "L'appel n'a pas pu être essayé", // lang: fr-ok
  "agents.rules.decidedBy": "Décidé par", // lang: fr-ok
  "agents.rules.noRuleMatched": "Aucune règle ne correspond : la valeur par défaut a décidé", // lang: fr-ok
  "agents.rules.atLevel": "au niveau {level}", // lang: fr-ok
  "agents.rules.trailLabel": "Ce que chaque niveau a dit", // lang: fr-ok
  "agents.rules.itsDefault": "(sa valeur par défaut)", // lang: fr-ok
  "agents.gate.code.script": "Script", // lang: fr-ok
  "agents.gate.code.executable": "Exécutable", // lang: fr-ok
  "agents.gate.code.outbound_url": "Adresse sortante", // lang: fr-ok
  "agents.gate.code.credential": "Secret", // lang: fr-ok
  "agents.gate.code.mcp_reference": "Référence MCP", // lang: fr-ok
  "agents.gate.code.prompt_injection": "Instruction cachée au modèle", // lang: fr-ok
  "agents.gate.code.hidden_unicode": "Caractères invisibles", // lang: fr-ok
  "agents.gate.code.obfuscated": "Contenu masqué", // lang: fr-ok
  "agents.gate.code.pipe_to_shell": "Téléchargement exécuté", // lang: fr-ok
  "agents.gate.code.licence_missing": "Licence absente", // lang: fr-ok
  "agents.gate.code.licence_not_open": "Licence non libre", // lang: fr-ok
  "agents.gate.code.scanner_failed": "Analyse en échec", // lang: fr-ok
  "agents.gate.code.scanner_incomplete": "Analyse incomplète", // lang: fr-ok
  "agents.gate.code.osv_mirror_missing": "Base des vulnérabilités absente", // lang: fr-ok
  "agents.gate.detail.script": "un script exécutable accompagne la compétence", // lang: fr-ok
  "agents.gate.detail.executable": "un fichier est marqué exécutable", // lang: fr-ok
  "agents.gate.detail.outbound_url": "une adresse vers {value}", // lang: fr-ok
  "agents.gate.detail.mcp_reference": "une référence MCP : `{value}`", // lang: fr-ok
  "agents.gate.detail.prompt_injection": "une phrase qui détourne le modèle : « {value} »", // lang: fr-ok
  "agents.gate.detail.hidden_unicode": "un caractère invisible ou bidirectionnel {value}", // lang: fr-ok
  "agents.gate.detail.obfuscated": "un bloc encodé, ou du code qui décode puis exécute", // lang: fr-ok
  "agents.gate.detail.pipe_to_shell": "un téléchargement envoyé à un interpréteur de commandes", // lang: fr-ok
  "agents.gate.detail.licence_missing": "aucune licence trouvée : le droit de l'utiliser est inconnu", // lang: fr-ok
  "agents.gate.detail.licence_not_open": "`{value}` n'est pas une licence libre", // lang: fr-ok
  "agents.own.whose": "Compétences de qui", // lang: fr-ok
  "agents.own.org": "Organisation", // lang: fr-ok
  "agents.own.mine": "Les miennes", // lang: fr-ok
  "agents.own.projects": "D'un projet", // lang: fr-ok
  "agents.own.intro": "Une compétence est une consigne qu'Ask suit quand elle convient ou quand vous la nommez.", // lang: fr-ok
  "agents.own.project": "Projet", // lang: fr-ok
  "agents.own.chooseProject": "Choisissez un projet pour voir ses compétences.", // lang: fr-ok
  "agents.own.reading": "Lecture des compétences…", // lang: fr-ok
  "agents.own.new": "Nouvelle compétence", // lang: fr-ok
  "agents.own.search": "Nom ou description", // lang: fr-ok
  "agents.own.noneMine": "Vous n'avez pas encore de compétence.", // lang: fr-ok
  "agents.own.noneProject": "Ce projet n'a pas encore de compétence.", // lang: fr-ok
  "agents.own.ownerOnly": "Seul un responsable de ce projet écrit ses compétences.", // lang: fr-ok
  "agents.own.off": "Votre organisation a désactivé les compétences des projets et des personnes. Ce qui existe est conservé.", // lang: fr-ok
  "agents.own.skill": "Compétence", // lang: fr-ok
  "agents.own.state": "État", // lang: fr-ok
  "agents.own.active": "Active", // lang: fr-ok
  "agents.own.archived": "Archivée", // lang: fr-ok
  "agents.own.archivedNote": "Ask ne la propose plus. Elle est conservée.", // lang: fr-ok
  "agents.own.name": "Nom", // lang: fr-ok
  "agents.own.nameRule": "2 à 63 caractères : lettres minuscules sans accent, chiffres et traits d'union, en commençant par une lettre.", // lang: fr-ok
  "agents.own.nameBad": "Ce nom n'est pas accepté : 2 à 63 lettres minuscules, chiffres et traits d'union, en commençant par une lettre.", // lang: fr-ok
  "agents.own.nameKept": "Une nouvelle version garde le nom.", // lang: fr-ok
  "agents.own.when": "Quand l'utiliser", // lang: fr-ok
  "agents.own.whenHint": "Ask lit cette phrase pour décider s'il utilise la compétence.", // lang: fr-ok
  "agents.own.whenBad": "Dites quand l'utiliser : Ask lit cette phrase.", // lang: fr-ok
  "agents.own.instructions": "Consignes", // lang: fr-ok
  "agents.own.instructionsHint": "En Markdown.", // lang: fr-ok
  "agents.own.raw": "Écrire moi-même le fichier SKILL.md", // lang: fr-ok
  "agents.own.otherFiles": "Les autres fichiers de la compétence sont conservés.", // lang: fr-ok
  "agents.own.create": "Créer la compétence", // lang: fr-ok
  "agents.own.publish": "Publier la nouvelle version", // lang: fr-ok
  "agents.own.publishing": "Publication…", // lang: fr-ok
  "agents.own.zipTitle": "Ou envoyer un zip", // lang: fr-ok
  "agents.own.zipHint": "Un SKILL.md à la racine, et les autres fichiers dont la compétence a besoin. Si vous en avez déjà une de ce nom, sa version suivante est publiée.", // lang: fr-ok
  "agents.own.zipSameName": "Son SKILL.md doit porter le même nom : la version suivante de cette compétence est publiée.", // lang: fr-ok
  "agents.own.zip": "Archive zip", // lang: fr-ok
  "agents.own.refused": "Non publiée", // lang: fr-ok
  "agents.own.notShared": "Non partagée", // lang: fr-ok
  "agents.own.forMe": "Pour vous", // lang: fr-ok
  "agents.own.forProject": "Pour le projet {project}", // lang: fr-ok
  "agents.own.versionOf": "Nouvelle version de {name}", // lang: fr-ok
  "agents.own.cancel": "Annuler", // lang: fr-ok
  "agents.own.try": "L'essayer dans Ask", // lang: fr-ok
  "agents.own.newVersion": "Nouvelle version", // lang: fr-ok
  "agents.own.archive": "Archiver", // lang: fr-ok
  "agents.own.restore": "Rétablir", // lang: fr-ok
  "agents.own.delete": "Supprimer", // lang: fr-ok
  "agents.own.deleteQuestion": "Supprimer {name} ? Ses versions et ses demandes sont supprimées. Une copie déjà partagée reste.", // lang: fr-ok
  "agents.own.files": "Fichiers", // lang: fr-ok
  "agents.own.checked": "Ce que le contrôle a relevé", // lang: fr-ok
  "agents.own.readOnly": "Seul un responsable de son projet modifie cette compétence.", // lang: fr-ok
  "agents.own.share": "Partager", // lang: fr-ok
  "agents.own.shareHint": "Partager copie la dernière version. La vôtre reste telle quelle.", // lang: fr-ok
  "agents.own.shareWith": "Partager avec", // lang: fr-ok
  "agents.own.theOrg": "L'organisation", // lang: fr-ok
  "agents.own.aProject": "Un projet", // lang: fr-ok
  "agents.own.message": "Message (facultatif)", // lang: fr-ok
  "agents.own.shared": "Partagée.", // lang: fr-ok
  "agents.own.asked": "Demandé. Une personne qui peut y ajouter des compétences décidera.", // lang: fr-ok
  "agents.own.pending": "{who} a demandé à partager la version {version} avec {where}. En attente d'une réponse.", // lang: fr-ok
  "agents.own.lastRefused": "La demande de partage avec {where} a été refusée : {reason}", // lang: fr-ok
  "agents.own.withdraw": "Retirer", // lang: fr-ok
  "agents.own.withdrawQuestion": "Retirer la demande de partage de {name} ?", // lang: fr-ok
  "agents.own.whereOrg": "l'organisation", // lang: fr-ok
  "agents.own.whereProject": "le projet {project}", // lang: fr-ok
  "agents.own.someone": "Quelqu'un", // lang: fr-ok
  "agents.own.requests": "Demandes de partage", // lang: fr-ok
  "agents.own.toDecide": "À décider", // lang: fr-ok
  "agents.own.yours": "Les vôtres", // lang: fr-ok
  "agents.own.status.pending": "En attente", // lang: fr-ok
  "agents.own.status.accepted": "Acceptée", // lang: fr-ok
  "agents.own.status.refused": "Refusée", // lang: fr-ok
  "agents.own.status.withdrawn": "Retirée", // lang: fr-ok
  "agents.own.requestTitle": "Partager {name} avec {where}", // lang: fr-ok
  "agents.own.askedBy": "Demandé par {who}", // lang: fr-ok
  "agents.own.readingRequest": "Lecture de la demande…", // lang: fr-ok
  "agents.own.accept": "Accepter et partager", // lang: fr-ok
  "agents.own.refuse": "Refuser", // lang: fr-ok
  "agents.own.refuseQuestion": "Refuser de partager {name} ? La personne qui demande lit votre raison.", // lang: fr-ok
  "agents.own.reason": "Pourquoi", // lang: fr-ok
};
