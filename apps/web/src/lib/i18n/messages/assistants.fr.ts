// SPDX-License-Identifier: Apache-2.0
// The French messages of assistants, integrations, the embedded component, the library and the catalogue (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { assistants as english } from "./assistants.en";

export const assistants: Record<keyof typeof english, string> = {
  "assistants.status.ready": "prête", // lang: fr-ok
  "assistants.status.incomplete": "incomplète", // lang: fr-ok
  "assistants.status.suspended": "suspendue", // lang: fr-ok
  "assistants.list.openFailed": "Impossible d'ouvrir la conversation", // lang: fr-ok
  "assistants.list.eyebrow": "Discuter avec", // lang: fr-ok
  "assistants.list.description":
    "Les assistants que votre organisation met à votre disposition.", // lang: fr-ok
  "assistants.list.myConversations": "Mes conversations", // lang: fr-ok
  "assistants.list.manage": "Gérer les installations", // lang: fr-ok
  "assistants.list.reading": "vos assistants", // lang: fr-ok
  "assistants.list.emptyTitle": "Aucun assistant pour l'instant", // lang: fr-ok
  "assistants.list.empty": "Aucun assistant n'est disponible pour vos groupes.", // lang: fr-ok
  "assistants.list.converse": "Discuter", // lang: fr-ok
  "assistants.list.manageOne": "Gérer", // lang: fr-ok
  "assistants.list.workspace": "Mémoire, comptes et tâches", // lang: fr-ok
  "assistants.common.assistants": "Assistants", // lang: fr-ok
  "assistants.common.refused": "Refusé", // lang: fr-ok
  "assistants.common.confirm": "Confirmer", // lang: fr-ok
  "assistants.common.reject": "Rejeter", // lang: fr-ok
  "assistants.common.proposed": "proposé", // lang: fr-ok
  "assistants.common.profileVersion": "Profil v{version}", // lang: fr-ok
  "assistants.common.writes": "écriture : {writes}", // lang: fr-ok
  "assistants.common.thisMemory": "cette mémoire", // lang: fr-ok
  "assistants.common.add": "Ajouter", // lang: fr-ok
  "assistants.common.cancel": "Annuler", // lang: fr-ok
  "assistants.common.delete": "Supprimer", // lang: fr-ok
  "assistants.common.copy": "Copier", // lang: fr-ok
  "assistants.common.copied": "Copié", // lang: fr-ok
  "assistants.common.optional": "(facultatif)", // lang: fr-ok
  "assistants.common.save": "Enregistrer", // lang: fr-ok
  "assistants.common.remove": "Retirer", // lang: fr-ok
  "assistants.common.export": "Exporter", // lang: fr-ok
  "assistants.common.resume": "Reprendre", // lang: fr-ok
  "assistants.common.bindingRefused": "Liaison refusée", // lang: fr-ok
  "assistants.common.when": "Quand", // lang: fr-ok
  "assistants.common.task": "Tâche", // lang: fr-ok
  "assistants.common.workItem": "Dossier", // lang: fr-ok
  "assistants.installationMemory.empty": "Rien dans cet espace pour l'instant.", // lang: fr-ok
  "assistants.installationMemory.title": "Mémoire de l'installation", // lang: fr-ok
  "assistants.installationMemory.eyebrow":
    "Partagée par tous ceux qu'il sert : vous décidez de ce qui reste", // lang: fr-ok
  "assistants.memoryAdd.nameSubject": "Indiquez le sujet concerné.", // lang: fr-ok
  "assistants.memoryAdd.subjectKey": "Clé du sujet", // lang: fr-ok
  "assistants.memoryAdd.addProfile": "Ajouter un profil", // lang: fr-ok
  "assistants.memoryAdd.editProfile": "Profil en vigueur", // lang: fr-ok
  "assistants.memoryAdd.replaces": "Enregistrer écrit le profil entier : il remplace celui en vigueur.", // lang: fr-ok
  "assistants.memoryAdd.save": "Enregistrer le profil", // lang: fr-ok
  "assistants.memoryAdd.addFact": "Ajouter un fait", // lang: fr-ok
  "assistants.audience.nobody": "Personne pour l'instant", // lang: fr-ok
  "assistants.audience.members": "Tous les membres", // lang: fr-ok
  "assistants.install.refused": "Installation refusée", // lang: fr-ok
  "assistants.install.title": "Installer un assistant", // lang: fr-ok
  "assistants.install.eyebrow": "Administrateurs", // lang: fr-ok
  "assistants.install.noPlugin":
    "Installez d'abord un plugin qui fournit un assistant (Bibliothèque, Plugins).", // lang: fr-ok
  "assistants.install.plugin": "Plugin", // lang: fr-ok
  "assistants.install.choosePlugin": "Choisir un plugin", // lang: fr-ok
  "assistants.install.assistant": "Assistant", // lang: fr-ok
  "assistants.install.noAssistant": "Ce plugin ne fournit aucun assistant.", // lang: fr-ok
  "assistants.install.chooseAssistant": "Choisir un assistant", // lang: fr-ok
  "assistants.install.audienceGroups": "Groupes du public", // lang: fr-ok
  "assistants.install.audienceHint": "Qui peut lui parler.", // lang: fr-ok
  "assistants.install.ownerGroups": "Groupes propriétaires", // lang: fr-ok
  "assistants.install.ownerHint": "Qui le configure et le relie.", // lang: fr-ok
  "assistants.install.channel": "Canal", // lang: fr-ok
  "assistants.install.stable": "Stable", // lang: fr-ok
  "assistants.install.candidate": "Candidat", // lang: fr-ok
  "assistants.install.required": "Obligatoire : {fields}", // lang: fr-ok
  "assistants.install.install": "Installer", // lang: fr-ok
  "assistants.installations.title": "Installations d'assistants", // lang: fr-ok
  "assistants.installations.eyebrow": "Propriétaires", // lang: fr-ok
  "assistants.installations.description":
    "Configurez les assistants dont vous êtes propriétaire : liaisons, connaissances, budgets, audit.", // lang: fr-ok
  "assistants.installations.reading": "les installations", // lang: fr-ok
  "assistants.installations.emptyTitle": "Aucune installation", // lang: fr-ok
  "assistants.installations.empty": "Aucune installation que vous gérez.", // lang: fr-ok
  "assistants.accounts.startFailed": "Impossible de lancer la connexion", // lang: fr-ok
  "assistants.accounts.noOrg": "Le lien ne nomme aucune organisation.", // lang: fr-ok
  "assistants.accounts.redirecting":
    "Redirection vers {connector} pour demander votre consentement…", // lang: fr-ok
  "assistants.accounts.intro":
    "Les comptes que vous avez connectés dans une source. Un assistant y lit vos propres données, et une action que vous approuvez peut en partir. Personne d'autre ne les utilise.", // lang: fr-ok
  "assistants.accounts.reading": "vos comptes connectés", // lang: fr-ok
  "assistants.accounts.emptyTitle": "Aucun compte connecté", // lang: fr-ok
  "assistants.accounts.empty": "Vous n'en avez connecté aucun.", // lang: fr-ok
  "assistants.accounts.connected": "Connecté", // lang: fr-ok
  "assistants.accounts.reconnectNeeded": "Reconnexion nécessaire", // lang: fr-ok
  "assistants.accounts.as": "en tant que {subject}", // lang: fr-ok
  "assistants.accounts.scopes": "Portées : {scopes}", // lang: fr-ok
  "assistants.accounts.noScope": "Aucune portée", // lang: fr-ok
  "assistants.accounts.lastUsed": " · dernière utilisation {when}", // lang: fr-ok
  "assistants.accounts.endsOn": "À reconnecter avant le {when} : cette source ne renouvelle pas son accès.", // lang: fr-ok
  "assistants.accounts.reconnect": "Reconnecter", // lang: fr-ok
  "assistants.accounts.revokeQuestion":
    "Révoquer la connexion à {connector} ? Les assistants n'y liront plus vos données.", // lang: fr-ok
  "assistants.accounts.revoke": "Révoquer", // lang: fr-ok
  "assistants.accounts.connector": "Connecteur à connecter", // lang: fr-ok
  "assistants.accounts.connect": "Connecter", // lang: fr-ok
  "assistants.conversations.title": "Conversations", // lang: fr-ok
  "assistants.stop.resumeRefused": "Reprise refusée", // lang: fr-ok
  "assistants.stop.stopped": "Arrêté", // lang: fr-ok
  "assistants.stop.title": "Arrêter l'assistant", // lang: fr-ok
  "assistants.stop.stoppedBy": "Arrêté par {by} le {at} : {reason}", // lang: fr-ok
  "assistants.stop.whileStopped":
    "Aucun nouvel échange ne démarre tant qu'il est arrêté. Ses conversations restent ouvertes à leurs participants, qui les lisent et les poursuivent une fois qu'il a repris. La reprise ne relance rien d'elle-même.", // lang: fr-ok
  "assistants.stop.intro":
    "L'arrêter le suspend, pour qu'aucun nouvel échange ne démarre, et annule les échanges en cours de ses conversations. Les conversations restent ouvertes à leurs participants.", // lang: fr-ok
  "assistants.stop.question":
    "Arrêter cet assistant ? Il est {suspended} jusqu'à sa reprise, quel que soit son état de préparation, et chaque échange en cours de ses conversations est annulé à son prochain appel de modèle ou d'outil, sa dépense comptabilisée. Les conversations ne sont pas fermées. La reprise ne relance rien d'elle-même.", // lang: fr-ok
  "assistants.stop.suspended": "suspendu", // lang: fr-ok
  "assistants.stop.stopEllipsis": "Arrêter l'assistant…", // lang: fr-ok
  "assistants.stop.cancelledOne":
    "Arrêté. {count} échange de conversation annulé.", // lang: fr-ok
  "assistants.stop.cancelledMany":
    "Arrêté. {count} échanges de conversation annulés.", // lang: fr-ok
  "assistants.stop.notStopped":
    "Non arrêtés pour l'instant (le bail propre à l'échange y met fin au plus tard) :", // lang: fr-ok
  "assistants.stop.spendTitle": "Jetons et coût", // lang: fr-ok
  "assistants.stop.spendUnavailable":
    "La dépense de cette installation ne peut pas encore être isolée : la réponse ne porte pas son identifiant.", // lang: fr-ok
  "assistants.stop.activity":
    "Ses échanges de conversation sur l'écran Activité", // lang: fr-ok
  "assistants.workspace.identityService":
    "le compte de service de l'organisation", // lang: fr-ok
  "assistants.workspace.identityExchange": "votre identité", // lang: fr-ok
  "assistants.workspace.identityConsent": "votre compte connecté", // lang: fr-ok
  "assistants.workspace.noSourceTitle": "Aucune source", // lang: fr-ok
  "assistants.workspace.noSource":
    "Cet assistant ne lit rien en dehors de lui-même.", // lang: fr-ok
  "assistants.workspace.alwaysOn": "Toujours actif", // lang: fr-ok
  "assistants.workspace.optional": "Facultatif", // lang: fr-ok
  "assistants.workspace.actsAs": "Agit en tant que {identity}", // lang: fr-ok
  "assistants.workspace.turnsOn":
    "— s'active une fois connecté sous Comptes connectés.", // lang: fr-ok
  "assistants.workspace.sourceConnector": "Source :", // lang: fr-ok
  "assistants.workspace.unbound":
    "Pas encore relié : l'assistant ne peut pas utiliser cette source tant que ses propriétaires ne l'ont pas reliée.", // lang: fr-ok
  "assistants.workspace.bindingOff":
    "Désactivé par les propriétaires de l'assistant.", // lang: fr-ok
  "assistants.workspace.unreachable":
    "Vos conversations ne peuvent pas encore joindre ce connecteur : un administrateur doit le rendre disponible dans les espaces des membres.", // lang: fr-ok
  "assistants.workspace.operationsOne": "1 opération", // lang: fr-ok
  "assistants.workspace.operations": "{count} opérations", // lang: fr-ok
  "assistants.workspace.operationsClosed": "{count} non appelables", // lang: fr-ok
  "assistants.workspace.notCallable": "non appelable", // lang: fr-ok
  "assistants.workspace.offForAssistant": "coupée pour cet assistant par ceux qui le gèrent", // lang: fr-ok
  "assistants.workspace.inboxReading": "votre boîte de réception", // lang: fr-ok
  "assistants.workspace.inboxEmptyTitle": "Rien de livré", // lang: fr-ok
  "assistants.workspace.inboxEmpty":
    "Les résultats des tâches apparaîtront ici.", // lang: fr-ok
  "assistants.workspace.allAssistants": "Tous les assistants", // lang: fr-ok
  "assistants.workspace.reading": "cet assistant", // lang: fr-ok
  "assistants.workspace.unavailable":
    "Cet assistant ne vous est pas accessible.", // lang: fr-ok
  "assistants.workspace.eraseQuestion":
    "Effacer toutes les conversations et tous les souvenirs que cet assistant détient sur vous, tous les artefacts qu'il a écrits pour vous, y compris ceux que vous avez conservés ou partagés, et toutes les sorties de tickets que vous avez partagées dans cette organisation, quel que soit l'assistant ? Les personnes avec qui vous les avez partagés ne pourront plus les ouvrir. Cette action est irréversible.", // lang: fr-ok
  "assistants.workspace.eraseConfirm": "Effacer mes données", // lang: fr-ok
  "assistants.workspace.erased":
    "{conversations} conversations, {facts} faits mémorisés, {artifacts} artefacts et {copies} sorties de tickets partagées effacés.", // lang: fr-ok
  "assistants.workspace.erase": "Effacer tout ce qui me concerne", // lang: fr-ok
  "assistants.workspace.tabMemory": "Mémoire", // lang: fr-ok
  "assistants.workspace.tabAccounts": "Comptes connectés", // lang: fr-ok
  "assistants.workspace.tabTasks": "Tâches", // lang: fr-ok
  "assistants.workspace.tabInbox": "Boîte de réception", // lang: fr-ok
  "assistants.workspace.tabSources": "Sources", // lang: fr-ok
  "assistants.events.copyUrl": "Copier l'URL", // lang: fr-ok
  "assistants.events.copyKey": "Copier la clé", // lang: fr-ok
  "assistants.events.doorTitle": "Porte d'événements des tâches", // lang: fr-ok
  "assistants.events.doorEyebrow": "Confidentiel", // lang: fr-ok
  "assistants.events.doorIntro":
    "Une tâche dotée d'un {trigger} démarre quand un système envoie un événement signé à son URL. La clé ci-dessous est un secret : quiconque la détient peut démarrer cette tâche pour n'importe quel abonné. Chaque affichage figure au journal d'audit (jamais la clé). Ne la collez ni dans un ticket ni dans une discussion.", // lang: fr-ok
  "assistants.events.show": "Afficher l'URL et la clé", // lang: fr-ok
  "assistants.events.url": "URL", // lang: fr-ok
  "assistants.events.key": "Clé", // lang: fr-ok
  "assistants.events.shown":
    "Tâche {task}, génération {generation}. Signez chaque corps avec HMAC-SHA256 dans {header}.", // lang: fr-ok
  "assistants.events.journalTitle": "Événements des tâches", // lang: fr-ok
  "assistants.events.journalEyebrow": "Historique", // lang: fr-ok
  "assistants.events.reading": "les événements des tâches", // lang: fr-ok
  "assistants.events.empty": "Aucun événement reçu.", // lang: fr-ok
  "assistants.events.outcome": "Issue", // lang: fr-ok
  "assistants.events.summary": "Résumé", // lang: fr-ok
  "assistants.events.outcomeStarted": "démarrée", // lang: fr-ok
  "assistants.events.outcomeDuplicate": "doublon", // lang: fr-ok
  "assistants.events.outcomeRefused": "refusée", // lang: fr-ok
  "assistants.events.teamsEyebrow": "Livraisons", // lang: fr-ok
  "assistants.events.teamsReading": "la livraison Teams", // lang: fr-ok
  "assistants.events.configured": "Configuré", // lang: fr-ok
  "assistants.events.version": "version {version}", // lang: fr-ok
  "assistants.events.notConfigured": "Non configuré", // lang: fr-ok
  "assistants.events.credential":
    "L'URL du webhook est un identifiant secret : elle est scellée dans le coffre de secrets de l'organisation et n'est plus jamais affichée.", // lang: fr-ok
  "assistants.events.webhookUrl": "URL du webhook Teams", // lang: fr-ok
  "assistants.events.seal": "Sceller l'URL", // lang: fr-ok
  "assistants.events.removeQuestion":
    "Retirer le canal Teams ? L'URL scellée est supprimée.", // lang: fr-ok
  "assistants.defaults.organisation": "Une question sur tout", // lang: fr-ok
  "assistants.defaults.project": "Une discussion sur un projet", // lang: fr-ok
  "assistants.defaults.workItem": "Une discussion sur un dossier", // lang: fr-ok
  "assistants.defaults.notSaved": "Non enregistré", // lang: fr-ok
  "assistants.defaults.title": "Quel assistant répond", // lang: fr-ok
  "assistants.defaults.first": "Le premier disponible", // lang: fr-ok
  "assistants.launches.notBound": "Non relié", // lang: fr-ok
  "assistants.launches.boundTo": "Relié à {workflow} dans {project}", // lang: fr-ok
  "assistants.launches.switchedOff": "Désactivé", // lang: fr-ok
  "assistants.launches.group": "Lancement {name}", // lang: fr-ok
  "assistants.launches.projectFor": "Projet pour {name}", // lang: fr-ok
  "assistants.launches.chooseProject": "Choisir un projet", // lang: fr-ok
  "assistants.launches.workflowFor": "Workflow pour {name}", // lang: fr-ok
  "assistants.launches.chooseWorkflow": "Choisir un workflow", // lang: fr-ok
  "assistants.launches.bind": "Relier", // lang: fr-ok
  "assistants.launches.switchOff": "Désactiver", // lang: fr-ok
  "assistants.launches.title": "Workflows qu'il peut démarrer", // lang: fr-ok
  "assistants.launches.eyebrow": "Lancements", // lang: fr-ok
  "assistants.launches.intro":
    "L'assistant ne fait que proposer : la personne confirme dans la conversation et le dossier est créé en son nom, si elle peut créer des dossiers dans le projet. Relier un lancement exige aussi ce droit dans le projet.", // lang: fr-ok
  "assistants.tasks.delegation": "Délégation", // lang: fr-ok
  "assistants.tasks.reads": "Lit {needs} jusqu'au {until}", // lang: fr-ok
  "assistants.tasks.agreeAgain": "Accepter de nouveau", // lang: fr-ok
  "assistants.tasks.revokeDelegation": "Révoquer la délégation", // lang: fr-ok
  "assistants.tasks.agreeing":
    "Accepter permet à cette tâche de lire, en votre absence : {needs}. Lecture seule ; cela prend fin après 90 jours, sauf si l'installation fixe moins.", // lang: fr-ok
  "assistants.tasks.agree": "J'accepte ces lectures", // lang: fr-ok
  "assistants.tasks.yourAccount": "votre compte", // lang: fr-ok
  "assistants.tasks.identity.active":
    "Lit en votre nom ({who}) : délégation active jusqu'au {until}.", // lang: fr-ok
  "assistants.tasks.identity.missing":
    "Lit en votre nom ({who}) seulement sous une délégation, et il n'y en a aucune : acceptez les lectures pour qu'elle s'exécute selon son planning.", // lang: fr-ok
  "assistants.tasks.identity.expired":
    "Lit en votre nom ({who}) seulement sous une délégation, et la vôtre a expiré le {until} : acceptez de nouveau pour qu'elle s'exécute selon son planning.", // lang: fr-ok
  "assistants.tasks.identity.suspended":
    "Lit en votre nom ({who}) seulement sous une délégation, et la vôtre est suspendue : acceptez de nouveau pour qu'elle s'exécute selon son planning.", // lang: fr-ok
  "assistants.tasks.identity.service":
    "{needs} : lu avec le compte propre de l'organisation, pas en votre nom.", // lang: fr-ok
  "assistants.tasks.identity.serviceOnly":
    "Lancée à la main, elle lit en votre nom ; selon son planning, seulement avec les comptes propres de l'organisation, jamais en votre nom.", // lang: fr-ok
  "assistants.tasks.review": "Examiner et accepter", // lang: fr-ok
  "assistants.tasks.subscribed": "Abonné", // lang: fr-ok
  "assistants.tasks.paused": "En pause", // lang: fr-ok
  "assistants.tasks.onDemand": "À la demande", // lang: fr-ok
  "assistants.tasks.lastRun": "dernière exécution {when}", // lang: fr-ok
  "assistants.tasks.notSubscribed": "Non abonné", // lang: fr-ok
  "assistants.tasks.lastRefused":
    "La dernière exécution a été refusée : {reason}", // lang: fr-ok
  "assistants.tasks.runs": "S'exécute", // lang: fr-ok
  "assistants.tasks.onSchedule": "Selon un planning", // lang: fr-ok
  "assistants.tasks.subscribe": "S'abonner", // lang: fr-ok
  "assistants.tasks.pause": "Mettre en pause", // lang: fr-ok
  "assistants.tasks.unsubscribe": "Se désabonner", // lang: fr-ok
  "assistants.tasks.started":
    "Démarrée : {key}. Le résultat arrivera dans votre boîte de réception.", // lang: fr-ok
  "assistants.tasks.runNow": "Exécuter maintenant", // lang: fr-ok
  "assistants.tasks.noTaskTitle": "Aucune tâche", // lang: fr-ok
  "assistants.tasks.noTask": "Cet assistant ne propose aucune tâche.", // lang: fr-ok
  "assistants.memory.subject": "sujet", // lang: fr-ok
  "assistants.memory.subjectLabel": "{type} : {key}", // lang: fr-ok
  "assistants.memory.aboutYou": "À votre sujet", // lang: fr-ok
  "assistants.memory.exportRefused": "Export refusé", // lang: fr-ok
  "assistants.memory.exportAll": "Tout exporter", // lang: fr-ok
  "assistants.memory.forgetQuestion":
    "Oublier tout ce que l'assistant a mémorisé dans cet espace ? Cette action est irréversible.", // lang: fr-ok
  "assistants.memory.forgetAll": "Tout oublier", // lang: fr-ok
  "assistants.memory.perSubject": "Une liste par sujet", // lang: fr-ok
  "assistants.memory.empty": "Rien de mémorisé ici pour l'instant.", // lang: fr-ok
  "assistants.memory.pinned": "épinglé", // lang: fr-ok
  "assistants.memory.unpin": "Désépingler", // lang: fr-ok
  "assistants.memory.pin": "Épingler", // lang: fr-ok
  "assistants.memory.noMemoryTitle": "Aucune mémoire", // lang: fr-ok
  "assistants.memory.noMemory": "Cet assistant ne conserve rien à votre sujet.", // lang: fr-ok
  "assistants.memory.intro":
    "Ce que l'assistant a mémorisé à votre sujet. Vous décidez de ce qui reste.", // lang: fr-ok
  "assistants.memory.proposes": "L'assistant propose de mémoriser", // lang: fr-ok
  "assistants.detail.bindingsTitle": "Sources et opérations", // lang: fr-ok
  "assistants.detail.readinessReading": "l'état de préparation", // lang: fr-ok
  "assistants.detail.nothingMissing": "Rien ne manque", // lang: fr-ok
  "assistants.detail.toFix": "à corriger par : {who}", // lang: fr-ok
  "assistants.detail.notOffered":
    "Déclaré, mais pas proposé dans les discussions (l'assistant reste prêt)", // lang: fr-ok
  "assistants.detail.giveConnector": "Donner {connector} à l'assistant", // lang: fr-ok
  "assistants.detail.anAdmin": "un administrateur", // lang: fr-ok
  "assistants.detail.theOwners": "les propriétaires", // lang: fr-ok
  "assistants.detail.connectorFor": "Connecteur pour {need}", // lang: fr-ok
  "assistants.detail.approvalFor": "Approbation pour {need}", // lang: fr-ok
  "assistants.detail.approveConsole": "Approuver dans la console", // lang: fr-ok
  "assistants.detail.approveInline": "Approuver dans la conversation", // lang: fr-ok
  "assistants.detail.knowledgeTitle": "Connaissances de l'organisation", // lang: fr-ok
  "assistants.detail.knowledgeIntro":
    "Chaque besoin lit des bases de connaissances existantes par référence : elles gardent leurs propriétaires, leurs droits et leurs sources. Une personne n'obtient une réponse tirée d'une base que si elle peut la lire.", // lang: fr-ok
  "assistants.detail.basesReading": "les bases de connaissances", // lang: fr-ok
  "assistants.detail.noBase":
    "Aucune base de connaissances que vous pouvez lire.", // lang: fr-ok
  "assistants.detail.baseFor": "{base} pour {need}", // lang: fr-ok
  "assistants.detail.bindNeed": "Relier {need}", // lang: fr-ok
  "assistants.detail.updateRefused": "Mise à jour refusée", // lang: fr-ok
  "assistants.detail.settingsTitle": "Paramètres", // lang: fr-ok
  "assistants.detail.audienceHint": "Actuellement : {audience}.", // lang: fr-ok
  "assistants.detail.ownerHint":
    "Changer les propriétaires revient à l'administrateur.", // lang: fr-ok
  "assistants.detail.perUser": "Par utilisateur, par mois (USD)", // lang: fr-ok
  "assistants.detail.perConversation": "Par conversation (USD)", // lang: fr-ok
  "assistants.detail.perInstallation": "Toute l'installation, par mois (USD)", // lang: fr-ok
  "assistants.detail.cheaperNearCap": "Passer au modèle moins cher dès 80 % du mois", // lang: fr-ok
  "assistants.detail.cheaperNearCapHint":
    "Les discussions répondent avec le niveau économique de l'organisation jusqu'au mois suivant, et le disent. Seulement si ce modèle leur est permis et que son prix connu est plus bas. À 100 %, elles s'arrêtent. Les tâches planifiées et les recherches ne changent pas.", // lang: fr-ok
  "assistants.detail.saved": "Enregistré.", // lang: fr-ok
  "assistants.detail.saveSettings": "Enregistrer les paramètres", // lang: fr-ok
  "assistants.detail.webhookTitle": "Clé du webhook des tâches", // lang: fr-ok
  "assistants.detail.webhookEyebrow": "Affichée une seule fois", // lang: fr-ok
  "assistants.detail.webhookIntro":
    "Les livraisons au webhook des tâches sont signées avec cette clé (HMAC-SHA256 dans {header}). Copiez-la maintenant : elle n'est affichée qu'une fois, et en obtenir une nouvelle exige une rotation.", // lang: fr-ok
  "assistants.detail.keyShown": "Clé (génération {generation}) : {secret}", // lang: fr-ok
  "assistants.detail.showKey": "Afficher la clé", // lang: fr-ok
  "assistants.detail.rotateKey": "Renouveler la clé", // lang: fr-ok
  "assistants.detail.diff": "Différences", // lang: fr-ok
  "assistants.detail.decisionRefused": "Décision refusée", // lang: fr-ok
  "assistants.detail.updateEyebrow": "{kind} · {base} · plugin {version}", // lang: fr-ok
  "assistants.detail.merged": "Contenu fusionné", // lang: fr-ok
  "assistants.detail.accept": "Accepter", // lang: fr-ok
  "assistants.detail.mergeEdits": "Fusionner avec modifications", // lang: fr-ok
  "assistants.detail.saveMerge": "Enregistrer la fusion", // lang: fr-ok
  "assistants.detail.refuse": "Refuser", // lang: fr-ok
  "assistants.detail.updatesTitle": "Mises à jour des connaissances", // lang: fr-ok
  "assistants.detail.updatesEyebrow": "Proposées par le plugin", // lang: fr-ok
  "assistants.detail.updatesReading": "les mises à jour des connaissances", // lang: fr-ok
  "assistants.detail.noUpdate": "Aucune mise à jour n'attend de décision.", // lang: fr-ok
  "assistants.detail.readsTitle": "Journal des lectures", // lang: fr-ok
  "assistants.detail.auditors": "Auditeurs", // lang: fr-ok
  "assistants.detail.filterSubjectType": "type de sujet", // lang: fr-ok
  "assistants.detail.filterSubjectKey": "clé du sujet", // lang: fr-ok
  "assistants.detail.filterUserId": "identifiant utilisateur", // lang: fr-ok
  "assistants.detail.filter": "Filtrer", // lang: fr-ok
  "assistants.detail.readsReading": "le journal des lectures", // lang: fr-ok
  "assistants.detail.noRead": "Aucune lecture enregistrée.", // lang: fr-ok
  "assistants.detail.user": "Utilisateur", // lang: fr-ok
  "assistants.detail.need": "Besoin", // lang: fr-ok
  "assistants.detail.operation": "Opération", // lang: fr-ok
  "assistants.detail.subject": "Sujet", // lang: fr-ok
  "assistants.detail.rightsTitle": "Exporter ou effacer par sujet", // lang: fr-ok
  "assistants.detail.subjectType": "Type de sujet", // lang: fr-ok
  "assistants.detail.subjectKey": "Clé du sujet", // lang: fr-ok
  "assistants.detail.onErasure": "Conversations lors de l'effacement", // lang: fr-ok
  "assistants.detail.redact": "Caviarder", // lang: fr-ok
  "assistants.detail.eraseQuestion":
    "Effacer tout ce qui concerne {type} {key} ? Cette action est irréversible.", // lang: fr-ok
  "assistants.detail.erase": "Effacer", // lang: fr-ok
  "assistants.detail.erased":
    "{memories} souvenirs effacés ; {redacted} conversations caviardées et {deleted} supprimées.", // lang: fr-ok
  "assistants.detail.candidateEyebrow": "version {version} · {date}", // lang: fr-ok
  "assistants.detail.notJson": "Les autres assertions ne sont pas un objet JSON.", // lang: fr-ok
  "assistants.detail.oneAssertion":
    "Écrivez au moins une vérification : un cas sans vérification réussit quoi que dise l'agent.", // lang: fr-ok
  "assistants.detail.assertions": "Ce que les prochaines réponses doivent respecter", // lang: fr-ok
  "assistants.detail.assert.notContain": "Phrases que la réponse ne doit pas contenir", // lang: fr-ok
  "assistants.detail.assert.onePerLine": "Une par ligne.", // lang: fr-ok
  "assistants.detail.assert.call": "Outils qu'il doit appeler", // lang: fr-ok
  "assistants.detail.assert.notCall": "Outils qu'il ne doit pas appeler", // lang: fr-ok
  "assistants.detail.assert.toolHint": "Sous la forme besoin__operation, par exemple ledger__list_payments.", // lang: fr-ok
  "assistants.detail.assert.minWords": "Au moins, en mots", // lang: fr-ok
  "assistants.detail.assert.maxWords": "Au plus, en mots", // lang: fr-ok
  "assistants.detail.assert.notWords": "Une longueur est un nombre entier de mots, au moins 1 pour le maximum.", // lang: fr-ok
  "assistants.detail.assert.others": "Autres assertions, en JSON (call_order, must_cite…)", // lang: fr-ok
  "assistants.detail.assert.twice":
    "La même assertion est écrite dans un champ et dans le JSON plus bas : gardez-en une.", // lang: fr-ok
  "assistants.detail.candidate.asked": "Ce qui a été demandé", // lang: fr-ok
  "assistants.detail.candidate.answered": "Ce que l'agent a répondu", // lang: fr-ok
  "assistants.detail.candidate.tools": "Outils qu'il a appelés", // lang: fr-ok
  "assistants.detail.candidate.comment": "Pourquoi ce n'était pas bon", // lang: fr-ok
  "assistants.detail.addToSuite": "Ajouter à la suite", // lang: fr-ok
  "assistants.detail.dismiss": "Écarter", // lang: fr-ok
  "assistants.detail.candidatesTitle": "Cas candidats issus des retours", // lang: fr-ok
  "assistants.detail.thumbsDown": "Avis négatifs", // lang: fr-ok
  "assistants.detail.findAgent": "Trouver un agent", // lang: fr-ok
  "assistants.detail.agent": "Agent", // lang: fr-ok
  "assistants.detail.chooseAgent": "Choisir l'agent de l'assistant", // lang: fr-ok
  "assistants.detail.noCandidate": "Aucun cas candidat.", // lang: fr-ok
  "assistants.detail.more": "Plus", // lang: fr-ok
  "assistants.detail.eyebrow": "Installation", // lang: fr-ok
  "assistants.detail.allInstallations": "Toutes les installations", // lang: fr-ok
  "assistants.detail.reading": "cette installation", // lang: fr-ok
  "assistants.detail.uninstallQuestion":
    "Désinstaller cet assistant ? Ses conversations et ses souvenirs restent jusqu'à la fin de leur conservation.", // lang: fr-ok
  "assistants.detail.uninstall": "Désinstaller", // lang: fr-ok
  "assistants.integrations.description":
    "Branchez Claude, tout client MCP, une application ou un autre agent sur Tranibor. Votre agent liste vos projets, ouvre et suit les dossiers, et vous dit ce qui attend votre décision — avec vos droits, jamais plus. Il ne décide jamais : c'est vous qui décidez, dans la console.", // lang: fr-ok
  "assistants.integrations.unknownTitle": "Client inconnu", // lang: fr-ok
  "assistants.integrations.unknown": "Aucun client nommé {client}", // lang: fr-ok
  "assistants.integrations.moreClients": "Plus de clients MCP", // lang: fr-ok
  "assistants.panel.tokenRefused": "jeton refusé", // lang: fr-ok
  "assistants.panel.connect": "Connecter {client}", // lang: fr-ok
  "assistants.panel.projectDoor":
    "La porte du projet {scope} : les outils n'ont pas besoin d'argument de projet, et le jeton est lié à ce projet.", // lang: fr-ok
  "assistants.panel.orgDoor":
    "La porte sert tous les projets que vous pouvez lire ; les outils prennent un argument de projet.", // lang: fr-ok
  "assistants.panel.mcpUrl": "URL MCP {url}", // lang: fr-ok
  "assistants.panel.pasteInto": "À coller dans {where}", // lang: fr-ok
  "assistants.panel.unreachableTitle": "Pas encore joignable d'ici", // lang: fr-ok
  "assistants.panel.unreachableSso":
    "{client} appelle les serveurs MCP depuis le réseau de son éditeur : la porte accepte sa connexion, mais cette plateforme n'a pas d'adresse HTTPS publique pour {path}. Une plateforme derrière un VPN reste hors de sa portée : utilisez Claude Code en attendant.", // lang: fr-ok
  "assistants.panel.unreachableOAuth":
    "{client} appelle les serveurs MCP depuis le réseau de son éditeur et se connecte avec OAuth. Il lui faut une adresse HTTPS publique pour {path} et OAuth sur la porte, ce que cette plateforme n'offre pas encore. Une plateforme derrière un VPN reste hors de sa portée : utilisez Claude Code ou Claude Desktop en attendant.", // lang: fr-ok
  "assistants.panel.ssoNote":
    "vous vous connectez avec votre authentification unique : rien à coller, votre session décide.", // lang: fr-ok
  "assistants.panel.useToken": "Utiliser plutôt un jeton MCP", // lang: fr-ok
  "assistants.panel.useSso":
    "Se connecter plutôt avec l'authentification unique", // lang: fr-ok
  "assistants.panel.tokenTitle": "Un jeton pour ce client", // lang: fr-ok
  "assistants.panel.tokenShown":
    "Jeton {name} ({details}) — affiché une seule fois, déjà dans l'extrait.", // lang: fr-ok
  "assistants.panel.canWrite": "Peut ouvrir des dossiers (mcp:write)", // lang: fr-ok
  "assistants.panel.expiresIn": "Expire dans", // lang: fr-ok
  "assistants.panel.days": "{days} jours", // lang: fr-ok
  "assistants.panel.createToken": "Créer un jeton d'accès", // lang: fr-ok
  "assistants.panel.tokenNote":
    "Il n'ouvre que la porte MCP : l'API REST le refuse, et il ne peut jamais décider. Connecté ainsi, {client} agit en votre nom. Pour lui donner un nom, des limites et une piste d'audit propres, connectez-le plutôt depuis {agents} : il devient un agent externe. Chaque jeton est listé, et révoqué, dans {tokens}.", // lang: fr-ok
  "assistants.panel.agents": "Agents", // lang: fr-ok
  "assistants.panel.myTokens": "Mon compte › Jetons d'accès", // lang: fr-ok
  "assistants.panel.capabilitiesTitle": "Quel client atteint quoi", // lang: fr-ok
  "assistants.panel.capabilities": "Capacités", // lang: fr-ok
  "assistants.panel.client": "Client", // lang: fr-ok
  "assistants.panel.callsFrom": "Appelle depuis", // lang: fr-ok
  "assistants.panel.signsIn": "Se connecte avec", // lang: fr-ok
  "assistants.panel.hereNow": "Ici et maintenant", // lang: fr-ok
  "assistants.panel.troubleTitle": "Quand la connexion échoue", // lang: fr-ok
  "assistants.panel.trouble401":
    "{code} — le jeton est absent, révoqué ou expiré. {scope} — un jeton d'accès complet : créez-en un pour MCP ici.", // lang: fr-ok
  "assistants.panel.trouble404Title": "La page 404 de la console", // lang: fr-ok
  "assistants.panel.trouble404":
    "{title} — l'ingress ne route pas {path} vers l'API (chart 0.14 ou ultérieur).", // lang: fr-ok
  "assistants.panel.troubleHttpTitle": "HTTP non chiffré", // lang: fr-ok
  "assistants.panel.troubleHttp":
    "{title} — le pont de Claude Desktop exige {flag} ; claude.ai et ChatGPT le refusent.", // lang: fr-ok
  "assistants.panel.troubleHostTitle": "Un hôte interne", // lang: fr-ok
  "assistants.panel.troubleHost":
    "{title} — claude.ai et ChatGPT appellent depuis le cloud de leur éditeur (Anthropic : 160.79.104.0/21) et ne peuvent pas joindre un hôte derrière votre VPN ; Claude Code le peut.", // lang: fr-ok
  "assistants.panel.troubleToolTitle": "Un outil manque", // lang: fr-ok
  "assistants.panel.troubleTool":
    "{title} — un jeton en lecture seule, un rôle sans le droit, ou un projet dont le suivi est externe.", // lang: fr-ok
  "assistants.panel.clients": "Clients", // lang: fr-ok
  "assistants.panel.waiting": "En attente du premier appel de votre client…", // lang: fr-ok
  "assistants.panel.connected": "Connecté — dernier appel {when}", // lang: fr-ok
  "assistants.panel.from": " depuis {client}", // lang: fr-ok
  "assistants.cli.title": "Installer la CLI", // lang: fr-ok
  "assistants.cli.reading": "Lecture de ce que cette instance embarque…", // lang: fr-ok
  "assistants.cli.notBundledTitle": "Cette version n'embarque pas de CLI", // lang: fr-ok
  "assistants.cli.notBundled":
    "Cette instance a été construite sans les binaires {binary}.", // lang: fr-ok
  "assistants.cli.downloadVersion":
    "Téléchargez la version {version}, celle qu'elle exécute, depuis sa {release}.", // lang: fr-ok
  "assistants.cli.release": "publication GitHub", // lang: fr-ok
  "assistants.cli.downloadReleases":
    "Téléchargez la version qu'elle exécute depuis les publications GitHub du projet.", // lang: fr-ok
  "assistants.cli.served":
    "{version}, la version qu'exécute cette instance, servie par l'instance elle-même : ni Python ni accès à GitHub nécessaires.", // lang: fr-ok
  "assistants.cli.system": "Système", // lang: fr-ok
  "assistants.cli.thisComputer": " (cet ordinateur)", // lang: fr-ok
  "assistants.cli.windowsHint":
    "Dans PowerShell : installe dans %LOCALAPPDATA%\\Programs\\tranibor et l'ajoute à votre PATH.", // lang: fr-ok
  "assistants.cli.unixHint":
    "Dans un terminal : installe dans ~/.local/bin, sans sudo ; le script vérifie le sha256 avant d'installer.", // lang: fr-ok
  "assistants.cli.orDownload":
    "Ou téléchargez un fichier (chacun vérifié par rapport au manifeste) :", // lang: fr-ok
  "assistants.cli.files": "Fichiers de la CLI", // lang: fr-ok
  "assistants.cli.file": "Fichier", // lang: fr-ok
  "assistants.cli.size": "Taille", // lang: fr-ok
  "assistants.cli.forSystem": "(pour ce système)", // lang: fr-ok
  "assistants.cli.then":
    "Connectez-vous ensuite avec un jeton d'accès complet (Mon compte › Jetons d'accès), puis tenez-la à jour avec {command} :", // lang: fr-ok
  "assistants.a2a.title": "Une application ou un autre agent (A2A)", // lang: fr-ok
  "assistants.a2a.intro":
    "Une application, un script ou un autre agent démarre un workflow et lui remet ses données, sans que personne n'ouvre la console, puis le suit jusqu'à son résultat. La porte parle A2A 0.3.0 et 1.0, JSON-RPC sur HTTP, à une seule URL. Elle ne décide jamais : quand une étape attend une personne, cette personne décide ici.", // lang: fr-ok
  "assistants.a2a.guide": "Le guide, étape par étape", // lang: fr-ok
  "assistants.a2a.card": "Carte d'agent {url}", // lang: fr-ok
  "assistants.a2a.endpoint": "Point d'accès JSON-RPC {url}", // lang: fr-ok
  "assistants.a2a.step1": "Ouvrir un workflow à la porte", // lang: fr-ok
  "assistants.a2a.step1Intro":
    "Rien n'est servi par défaut : un workflow devient une compétence dès que sa définition porte {key}. Un appelant voit les compétences des projets qu'il peut lire.", // lang: fr-ok
  "assistants.a2a.noProject": "Aucun projet à servir pour l'instant.", // lang: fr-ok
  "assistants.a2a.step2": "Décider qui appelle", // lang: fr-ok
  "assistants.a2a.projectCalled": "Le projet qu'elle appelle", // lang: fr-ok
  "assistants.a2a.application":
    "{who} obtient un compte propre, sur un projet : elle agit sous son propre nom, continue de travailler quand vous partez, ne décide jamais, et dispose de son propre budget quotidien. Son jeton n'est affiché qu'une fois.", // lang: fr-ok
  "assistants.a2a.anApplication": "Une application", // lang: fr-ok
  "assistants.a2a.cannotTitle": "Vous ne pouvez pas créer d'application ici", // lang: fr-ok
  "assistants.a2a.cannot":
    "Créer une application et émettre son jeton exige le droit de gérer les membres de {project} ({right} : un propriétaire du projet ou un administrateur de l'organisation). Demandez-le à l'un d'eux, ou essayez la porte vous-même ci-dessous.", // lang: fr-ok
  "assistants.a2a.terminal": "La même chose depuis un terminal", // lang: fr-ok
  "assistants.a2a.you": "vous", // lang: fr-ok
  "assistants.a2a.step3": "L'appeler", // lang: fr-ok
  "assistants.a2a.skill": "Compétence", // lang: fr-ok
  "assistants.a2a.noSkill":
    "Aucun workflow de {project} n'est encore servi : les exemples nomment une compétence fictive en attendant (étape 1).", // lang: fr-ok
  "assistants.a2a.thisProject": "ce projet", // lang: fr-ok
  "assistants.a2a.tokenIn":
    "Le jeton tout juste émis pour {who} figure dans les exemples : copiez-les maintenant, il ne sera plus affiché.", // lang: fr-ok
  "assistants.a2a.placeholder":
    "Le jeton est fictif : émettez-en un à l'étape 2, ou collez le vôtre à la place de {token}.", // lang: fr-ok
  "assistants.a2a.step4": "Suivre le travail, et révoquer", // lang: fr-ok
  "assistants.a2a.followTask":
    "Chaque tâche est un dossier du projet, sur son {board}, ouvert par le même chemin que la console : les portes, le budget et le journal du workflow s'appliquent. Sa page indique qui l'a démarrée : {who}.", // lang: fr-ok
  "assistants.a2a.board": "tableau", // lang: fr-ok
  "assistants.a2a.whoApp": "{address} pour {name}", // lang: fr-ok
  "assistants.a2a.whoAny":
    "{address} pour une application, la personne pour un jeton personnel", // lang: fr-ok
  "assistants.a2a.followInput":
    "Quand une étape attend une personne, la tâche indique {state} et donne son {url} : la décision se prend dans la {inbox}, jamais via A2A.", // lang: fr-ok
  "assistants.a2a.inbox": "boîte de réception", // lang: fr-ok
  "assistants.a2a.followRevoke":
    "Révoquez le jeton d'une application dans {settings} (ou {command}) ; supprimer l'application arrête tous ses jetons d'un coup. Un jeton personnel se révoque dans {tokens}.", // lang: fr-ok
  "assistants.a2a.settingsPath": "Paramètres › Personnes › Applications", // lang: fr-ok
  "assistants.a2a.docsCli": "Installer la CLI", // lang: fr-ok
  "assistants.a2a.docsWorkItems": "Dossiers", // lang: fr-ok
  "assistants.a2a.learnMore": "En savoir plus", // lang: fr-ok
  "assistants.a2a.readingWorkflows": "Lecture de ses workflows…", // lang: fr-ok
  "assistants.a2a.noWorkflow": "Aucun workflow dans ce projet pour l'instant.", // lang: fr-ok
  "assistants.a2a.workflowsOf": "Workflows de {project}", // lang: fr-ok
  "assistants.a2a.workflow": "Workflow", // lang: fr-ok
  "assistants.a2a.takes": "Accepte", // lang: fr-ok
  "assistants.a2a.requiredFields": "Champs obligatoires", // lang: fr-ok
  "assistants.a2a.fileLimit":
    "Fichiers qu'un message peut transporter, chacun et tous ensemble : jusqu'à {limit}.", // lang: fr-ok
  "assistants.a2a.changeIt": "Le modifier dans ses paramètres", // lang: fr-ok
  "assistants.a2a.none": "aucun", // lang: fr-ok
  "assistants.a2a.notServed": "Non servi — ajoutez ce bloc pour le servir", // lang: fr-ok
  "assistants.a2a.openYaml": "Ouvrir son YAML", // lang: fr-ok
  "assistants.a2a.personal":
    "{lead}, un jeton qui agit en votre nom : portée {scope}, 30 jours{bound}. Il n'ouvre que la porte A2A ; l'API REST et la porte MCP le refusent.", // lang: fr-ok
  "assistants.a2a.tryYourself": "Pour l'essayer vous-même", // lang: fr-ok
  "assistants.a2a.boundTo": ", lié à {project}", // lang: fr-ok
  "assistants.a2a.tokenOnce": "Jeton, affiché une seule fois : {token}", // lang: fr-ok
  "assistants.a2a.createToken": "Créer un jeton A2A pour moi", // lang: fr-ok
  "assistants.a2a.or": "Ou {command}", // lang: fr-ok
  "assistants.a2a.ways": "Façons d'appeler", // lang: fr-ok
  "assistants.embed.openFailed": "L'assistant n'a pas pu être ouvert.", // lang: fr-ok
  "assistants.embed.turnFailed": "L'échange a échoué.", // lang: fr-ok
  "assistants.embed.decisionFailed": "La décision a échoué.", // lang: fr-ok
  "assistants.embed.opening": "Ouverture de l'assistant…", // lang: fr-ok
  "assistants.embed.openFailedTitle": "L'assistant n'a pas pu être ouvert", // lang: fr-ok
  "assistants.embed.signInPrompt": "Connectez-vous pour parler à l'assistant.", // lang: fr-ok
  "assistants.embed.signIn": "Se connecter", // lang: fr-ok
  "assistants.embed.conversation": "Conversation", // lang: fr-ok
  "assistants.embed.toConfirm": "Action à confirmer", // lang: fr-ok
  "assistants.embed.refuseQuestion": "Refuser cette action ? Rien n'est fait.", // lang: fr-ok
  "assistants.embed.why": "Pourquoi vous la refusez", // lang: fr-ok
  "assistants.embed.message": "Message", // lang: fr-ok
  "assistants.embed.send": "Envoyer", // lang: fr-ok
  "assistants.embed.noSession":
    "L'assistant n'a pas pu donner de session à ce cadre.", // lang: fr-ok
  "assistants.embed.signedIn": "Connecté. Vous pouvez fermer cette fenêtre.", // lang: fr-ok
  "assistants.catalogue.nothingMatches": "Aucun résultat", // lang: fr-ok
  "assistants.catalogue.search": "Rechercher dans la bibliothèque", // lang: fr-ok
  "assistants.catalogue.searchPlaceholder": "Nom, éditeur, ce qu'il fait", // lang: fr-ok
  "assistants.catalogue.category": "Catégorie", // lang: fr-ok
  "assistants.catalogue.allCategories": "Toutes les catégories", // lang: fr-ok
  "assistants.catalogue.count": "{total} {noun}", // lang: fr-ok
  "assistants.catalogue.countOf": "{shown} sur {total} {noun}", // lang: fr-ok
  "assistants.catalogue.install": "Installer", // lang: fr-ok
  "assistants.catalogue.projectsFor": "Projets pour", // lang: fr-ok
  "assistants.catalogue.filterProjects": "Filtrer les projets", // lang: fr-ok
  "assistants.catalogue.enablementRefused": "refusé", // lang: fr-ok
  "assistants.catalogue.selectedOnly":
    "Seuls les projets activés ci-dessous atteignent ce connecteur.", // lang: fr-ok
  "assistants.catalogue.everyProject":
    "Ce connecteur est actif pour tous les projets : son administrateur doit d'abord le restreindre.", // lang: fr-ok
  "assistants.catalogue.noProject":
    "Vous ne pouvez l'activer pour aucun projet.", // lang: fr-ok
  "assistants.catalogue.onInOne":
    "Actif dans {on} sur {total} projet que vous pouvez activer.", // lang: fr-ok
  "assistants.catalogue.onInMany":
    "Actif dans {on} des {total} projets que vous pouvez activer.", // lang: fr-ok
  "assistants.catalogue.configuredInSettings":
    "Un connecteur de projet se configure dans les paramètres de chaque projet, par son propriétaire.", // lang: fr-ok
  "assistants.catalogue.configured": "Configuré", // lang: fr-ok
  "assistants.catalogue.settings": "Paramètres", // lang: fr-ok
  "assistants.catalogue.settingsOf": "Paramètres de {project}", // lang: fr-ok
  "assistants.catalogue.inNoProject": "Dans aucun projet pour l'instant.", // lang: fr-ok
  "assistants.catalogue.notConfigured": "Non configuré", // lang: fr-ok
  "assistants.catalogue.configure": "Configurer", // lang: fr-ok
  "assistants.catalogue.configureIn": "Configurer dans {project}", // lang: fr-ok
  "assistants.catalogue.youConfigureNone":
    "Vous ne le configurez dans aucun projet.", // lang: fr-ok
  "assistants.catalogue.nowhereElse":
    "Nulle part ailleurs où vous pouvez le configurer.", // lang: fr-ok
  "assistants.catalogue.withAccount": "Avec quel compte : ", // lang: fr-ok
  "assistants.catalogue.whatNot": "Ce que ce n'est pas : ", // lang: fr-ok
  "assistants.catalogue.connectorsTitle":
    "À quoi cela sert : les intégrations propres à la plateforme", // lang: fr-ok
  "assistants.catalogue.connectorsWho":
    "Tranibor appelle ces systèmes par leurs API pour exécuter vos workflows : il lit et déplace des tickets, les commente, ouvre des pull requests, lance des pipelines, déploie et synchronise des sources de connaissances. Leurs événements (un ticket étiqueté agent-ready, un résultat de pipeline) parviennent au workflow par webhook.", // lang: fr-ok
  "assistants.catalogue.connectorsAccount":
    "Le compte configuré sur le connecteur, généralement un compte de service ou un bot : un commentaire ou une transition apparaît sous son nom, jamais sous celui de la personne qui a démarré le workflow.", // lang: fr-ok
  "assistants.catalogue.connectorsNot":
    "Un agent ne les appelle pas lui-même. Il remet ses résultats au workflow, qui les écrit (la taille et le risque du tri, un constat, une question).", // lang: fr-ok
  "assistants.catalogue.connectorsOther":
    "Outils pour les agents : serveurs MCP", // lang: fr-ok
  "assistants.library.loosen":
    "Assouplissez un filtre, ou cherchez un autre mot.", // lang: fr-ok
  "assistants.library.reading": "la bibliothèque", // lang: fr-ok
  "assistants.library.onEvery": "actif pour tous les projets", // lang: fr-ok
  "assistants.library.onNone": "actif dans aucun projet pour l'instant", // lang: fr-ok
  "assistants.library.onIn": "actif dans {projects}", // lang: fr-ok
  "assistants.library.installedAs":
    "Installé sous le nom {connector} — {where}", // lang: fr-ok
  "assistants.library.installed": "Installé", // lang: fr-ok
  "assistants.library.install": "Installer", // lang: fr-ok
  "assistants.library.installing": "Installation…", // lang: fr-ok
  "assistants.library.cancel": "Annuler", // lang: fr-ok
  "assistants.connectors.toggleOrg": "Connecteurs d'organisation", // lang: fr-ok
  "assistants.connectors.toggleProject": "Connecteurs de projet", // lang: fr-ok
  "assistants.connectors.hintProject":
    "Configuré dans les paramètres d'un projet, par son propriétaire.", // lang: fr-ok
  "assistants.connectors.hintOrg":
    "Déclaré une fois dans l'organisation par son administrateur, puis activé pour des projets.", // lang: fr-ok
  "assistants.connectors.title": "Types de connecteurs", // lang: fr-ok
  "assistants.connectors.intro":
    "Les systèmes que Tranibor peut atteindre, par famille. L'installation se fait dans Administration → Connecteurs installés. Un connecteur d'{organisation} est déclaré une fois par l'administrateur et activé pour les projets qui en ont besoin ; un connecteur de {project} se configure dans les paramètres du projet, par son propriétaire. Les serveurs MCP ont {library}.", // lang: fr-ok
  "assistants.connectors.organisation": "organisation", // lang: fr-ok
  "assistants.connectors.project": "projet", // lang: fr-ok
  "assistants.connectors.ownLibrary": "leur propre bibliothèque", // lang: fr-ok
  "assistants.connectors.configuringFor": "Configuration pour {project}.", // lang: fr-ok
  "assistants.connectors.showEvery": "Afficher tous les projets", // lang: fr-ok
  "assistants.connectors.noun": "connecteurs", // lang: fr-ok
  "assistants.connectors.view": "Affichage", // lang: fr-ok
  "assistants.connectors.list": "Liste", // lang: fr-ok
  "assistants.connectors.cards": "Cartes", // lang: fr-ok
  "assistants.connectors.configuredIn": "Configuré dans {projects}", // lang: fr-ok
  "assistants.connectors.declare": "Déclarer", // lang: fr-ok
  "assistants.connectors.configureIn": "Configurer dans {project}", // lang: fr-ok
  "assistants.connectors.otherProjects": "Autres projets…", // lang: fr-ok
  "assistants.connectors.configureEllipsis": "Configurer…", // lang: fr-ok
  "assistants.connectors.scopeProject": "Projet", // lang: fr-ok
  "assistants.connectors.scopeOrg": "Organisation", // lang: fr-ok
  "assistants.connectors.capabilities": "Capacités : {list}", // lang: fr-ok
  "assistants.connectors.operations":
    "{count} opérations qu'un agent peut appeler", // lang: fr-ok
  "assistants.connectors.needsOne": "Nécessite {count} secret", // lang: fr-ok
  "assistants.connectors.needsMany": "Nécessite {count} secrets", // lang: fr-ok
  "assistants.connectors.secretsOne": " · {count} secret", // lang: fr-ok
  "assistants.connectors.secretsMany": " · {count} secrets", // lang: fr-ok
  "assistants.connectors.connector": "Connecteur", // lang: fr-ok
  "assistants.connectors.scope": "Portée", // lang: fr-ok
  "assistants.connectors.inUse": "Utilisation", // lang: fr-ok
  "assistants.connectors.actions": "Actions", // lang: fr-ok
  "assistants.mcp.toggleOfficial": "Officiels uniquement", // lang: fr-ok
  "assistants.mcp.toggleInstallable": "Installables uniquement", // lang: fr-ok
  "assistants.mcp.toggleOperator": "Inclure les serveurs hébergés par votre opérateur", // lang: fr-ok
  "assistants.mcp.governedDocs": "Comment les serveurs MCP sont gouvernés", // lang: fr-ok
  "assistants.mcp.featured": "À la une", // lang: fr-ok
  "assistants.mcp.allServers": "Tous les serveurs", // lang: fr-ok
  "assistants.mcp.toolCount": "Outils : {count}", // lang: fr-ok
  "assistants.mcp.connectShort": "Connecter", // lang: fr-ok
  "assistants.mcp.detail.verb": "À propos de", // lang: fr-ok
  "assistants.mcp.detail.route": "Voie", // lang: fr-ok
  "assistants.mcp.detail.hostOpen": "(déclaré joignable)", // lang: fr-ok
  "assistants.mcp.detail.hostUndeclared": "(non déclaré joignable depuis l'API)", // lang: fr-ok
  "assistants.mcp.detail.publisher": "Éditeur", // lang: fr-ok
  "assistants.mcp.detail.probedOn": "Sondé le {date}", // lang: fr-ok
  "assistants.mcp.detail.licence": "Licence", // lang: fr-ok
  "assistants.mcp.detail.host": "Hôte de sortie", // lang: fr-ok
  "assistants.mcp.detail.transport": "Transport", // lang: fr-ok
  "assistants.mcp.detail.settings": "Demandé à l'installation", // lang: fr-ok
  "assistants.mcp.detail.auth": "Authentification", // lang: fr-ok
  "assistants.mcp.detail.projects": "Activé dans", // lang: fr-ok
  "assistants.mcp.detail.notInstalled": "Non installé dans cette organisation.", // lang: fr-ok
  "assistants.mcp.detail.tools": "Outils", // lang: fr-ok
  "assistants.mcp.detail.toolsUnreadable": "Les outils de {name} n'ont pas pu être lus : {message}", // lang: fr-ok
  "assistants.mcp.detail.toolsReading": "Lecture des outils de {name}…", // lang: fr-ok
  "assistants.mcp.detail.toolsOf": "Outils de {name}", // lang: fr-ok
  "assistants.mcp.detail.noTools": "Aucun outil découvert pour l'instant pour {name}.", // lang: fr-ok
  "assistants.mcp.detail.readOnlyNote": "Seul un administrateur ouvre ou ferme un outil.", // lang: fr-ok
  "assistants.mcp.request.action": "Demander", // lang: fr-ok
  "assistants.mcp.request.requested": "Demandé", // lang: fr-ok
  "assistants.mcp.request.serverButton": "Demander un serveur", // lang: fr-ok
  "assistants.mcp.request.verb": "Demander", // lang: fr-ok
  "assistants.mcp.request.intro":
    "Seul un administrateur installe un serveur. Votre demande attend dans la boîte de réception des personnes qui le peuvent ; rien n'est installé ni partagé tant qu'elles n'ont pas décidé.", // lang: fr-ok
  "assistants.mcp.request.reason": "Pourquoi vous en avez besoin (facultatif)", // lang: fr-ok
  "assistants.mcp.request.send": "Envoyer la demande", // lang: fr-ok
  "assistants.mcp.request.sent":
    "Demande envoyée. Les personnes qui peuvent installer des serveurs la verront dans leur boîte de réception ; la réponse apparaît dans l'onglet Demandes.", // lang: fr-ok
  "assistants.mcp.request.close": "Fermer", // lang: fr-ok
  "assistants.mcp.request.refused": "La demande a été refusée", // lang: fr-ok
  "assistants.mcp.request.tabLibrary": "Bibliothèque", // lang: fr-ok
  "assistants.mcp.request.tabRequests": "Demandes ({count})", // lang: fr-ok
  "assistants.mcp.request.tabs": "Vues des serveurs MCP", // lang: fr-ok
  "assistants.mcp.request.none": "Aucune demande", // lang: fr-ok
  "assistants.mcp.request.noneHint": "Personne n'a demandé de serveur.", // lang: fr-ok
  "assistants.mcp.request.adminIntro":
    "Les serveurs que des membres ont demandés. Approuver ouvre le formulaire d'installation prêt à remplir ; la demande se clôt une fois le serveur installé.", // lang: fr-ok
  "assistants.mcp.request.memberIntro": "Les serveurs que vous avez demandés, et ce que les administrateurs ont répondu.", // lang: fr-ok
  "assistants.mcp.request.askedBy": "demandé par {who} {when}", // lang: fr-ok
  "assistants.mcp.request.approve": "Approuver", // lang: fr-ok
  "assistants.mcp.request.refuse": "Refuser", // lang: fr-ok
  "assistants.mcp.request.statusWaiting": "En attente", // lang: fr-ok
  "assistants.mcp.request.statusApproved": "Approuvée", // lang: fr-ok
  "assistants.mcp.request.statusRefused": "Refusée", // lang: fr-ok
  "assistants.mcp.request.statusRefusedNote": "Refusée : {note}", // lang: fr-ok
  "assistants.mcp.request.gone": "Ce serveur n'est plus dans la bibliothèque : installez-le comme serveur personnalisé.", // lang: fr-ok
  "assistants.mcp.request.inboxTitle": "Serveurs MCP demandés", // lang: fr-ok
  "assistants.mcp.request.inboxIntro":
    "Un serveur qu'un membre a demandé. Approuver ouvre le formulaire d'installation prêt à remplir, dans la bibliothèque des serveurs MCP.", // lang: fr-ok
  "assistants.mcp.request.inboxEmpty": "Personne n'attend de serveur.", // lang: fr-ok
  "assistants.mcp.request.inboxWaiting": "{count} en attente", // lang: fr-ok
  "assistants.mcp.title": "Serveurs MCP", // lang: fr-ok
  "assistants.mcp.intro":
    "Des serveurs MCP connus, prêts à être déclarés. En installer un crée un connecteur MCP de l'organisation : ses outils sont découverts après l'installation et chacun naît fermé, si bien que rien ne s'exécute tant que vous ne l'ouvrez pas. La bibliothèque n'active rien d'elle-même.", // lang: fr-ok
  "assistants.mcp.governed":
    "Les serveurs installés sont gouvernés dans {link}.", // lang: fr-ok
  "assistants.mcp.governedLink": "Administration, Connecteurs", // lang: fr-ok
  "assistants.mcp.version":
    "Bibliothèque {version}, générée le {date}.", // lang: fr-ok
  "assistants.mcp.versionFromFeed":
    "Bibliothèque {version}, générée le {date}, issue du flux signé du projet, récupérée le {fetched}.", // lang: fr-ok
  "assistants.mcp.noun": "serveurs", // lang: fr-ok
  "assistants.mcp.official": "Officiel", // lang: fr-ok
  "assistants.mcp.yourOrg": "Votre organisation", // lang: fr-ok
  "assistants.mcp.reference": "Serveur de référence", // lang: fr-ok
  "assistants.mcp.hosted": "Hébergé", // lang: fr-ok
  "assistants.mcp.local": "Processus local", // lang: fr-ok
  "assistants.mcp.gateway": "Via votre passerelle MCP", // lang: fr-ok
  "assistants.mcp.update": "Mise à jour disponible", // lang: fr-ok
  "assistants.mcp.licence": "Licence {licence}", // lang: fr-ok
  "assistants.mcp.unnecessary":
    "Généralement inutile dans une exécution Tranibor : l'exécution dispose déjà d'un shell, de git et de fichiers.", // lang: fr-ok
  "assistants.mcp.hostOpen": "Hôte déclaré joignable : {host}", // lang: fr-ok
  "assistants.mcp.hostUndeclared":
    "Hôte non déclaré joignable depuis l'API : {host}", // lang: fr-ok
  "assistants.mcp.installAgain": "Réinstaller", // lang: fr-ok
  "assistants.mcp.gesture": "Installer le serveur MCP {id}", // lang: fr-ok
  "assistants.mcp.reason": "le serveur MCP {id}", // lang: fr-ok
  "assistants.mcp.discoveryFailed": "Échec de la découverte : {message}", // lang: fr-ok
  "assistants.mcp.discoveryFailedPlain": "Échec de la découverte", // lang: fr-ok
  "assistants.mcp.server": "Serveur : {url}", // lang: fr-ok
  "assistants.mcp.hostTitle": "Hôte non déclaré", // lang: fr-ok
  "assistants.mcp.hostAlert":
    "Ce déploiement ne déclare pas {host} joignable depuis l'API. Demandez d'abord à votre opérateur de l'ouvrir, sinon le connecteur expirera.", // lang: fr-ok
  "assistants.mcp.name": "Nom du connecteur", // lang: fr-ok
  "assistants.mcp.route": "Voie", // lang: fr-ok
  "assistants.mcp.direct": "Directement (Tranibor détient l'identifiant)", // lang: fr-ok
  "assistants.mcp.viaGateway":
    "Via la passerelle MCP de l'organisation (la passerelle le détient)", // lang: fr-ok
  "assistants.mcp.gatewayName": "Nom du serveur sur la passerelle", // lang: fr-ok
  "assistants.mcp.gatewayHint":
    "Lettres, chiffres, points, tirets et tirets bas. La passerelle détient l'identifiant : aucun n'est demandé ici.", // lang: fr-ok
  "assistants.mcp.noCredential": "Ce serveur ne demande aucun identifiant.", // lang: fr-ok
  "assistants.mcp.settings": "Ce dont ce serveur a besoin", // lang: fr-ok
  "assistants.mcp.settingUrlHint":
    "Une adresse https, la base du serveur de votre propre instance.", // lang: fr-ok
  "assistants.mcp.settingStringHint":
    "Un seul nom : lettres, chiffres, points, tirets et tirets bas.", // lang: fr-ok
  "assistants.mcp.availableTo": "Disponible pour", // lang: fr-ok
  "assistants.mcp.selected": "Projets sélectionnés (à activer par projet)", // lang: fr-ok
  "assistants.mcp.every": "Tous les projets", // lang: fr-ok
  "assistants.mcp.perPerson": "Connexion par personne", // lang: fr-ok
  "assistants.mcp.connect": "Connecter votre compte", // lang: fr-ok
  "assistants.mcp.connectNamed": "Connecter votre compte ({name})", // lang: fr-ok
  "assistants.mcp.oauth.title":
    "Chaque personne se connecte avec son propre compte", // lang: fr-ok
  "assistants.mcp.oauth.intro":
    "L'organisation ne détient aucun identifiant de ce serveur : une fois installé, chaque membre connecte son propre compte, et un agent appelle le serveur avec le jeton de cette personne uniquement.", // lang: fr-ok
  "assistants.mcp.oauth.unreadable":
    "Impossible de demander au serveur comment une personne se connecte : {message}", // lang: fr-ok
  "assistants.mcp.oauth.egress":
    "L'hôte du serveur n'est pas encore ouvert à cette organisation : il sera demandé à l'installation.", // lang: fr-ok
  "assistants.mcp.oauth.blockedTitle":
    "Une personne ne peut pas se connecter via Tranibor", // lang: fr-ok
  "assistants.mcp.oauth.looking": "Recherche de la connexion du serveur…", // lang: fr-ok
  "assistants.mcp.oauth.noDeployment":
    "Ce déploiement ne sait pas porter la connexion d'une personne.", // lang: fr-ok
  "assistants.mcp.oauth.noMetadata":
    "Le serveur n'a pas dit où une personne se connecte : enregistrez un client à la main.", // lang: fr-ok
  "assistants.mcp.oauth.registers":
    "Chaque personne se connecte sur {server}. Tranibor s'y enregistre lors de l'installation.", // lang: fr-ok
  "assistants.mcp.oauth.byHand":
    "Chaque personne se connecte sur {server}, qui ne laisse pas Tranibor s'y enregistrer : enregistrez-y un client à la main.", // lang: fr-ok
  "assistants.mcp.oauth.advanced": "Avancé", // lang: fr-ok
  "assistants.mcp.oauth.summaryManual": "un client enregistré à la main", // lang: fr-ok
  "assistants.mcp.oauth.summaryAuto": "enregistré automatiquement", // lang: fr-ok
  "assistants.mcp.oauth.redirect":
    "Enregistrez un client dont l'URI de redirection est {uri}.", // lang: fr-ok
  "assistants.mcp.oauth.authorizationEndpoint": "Point d'autorisation", // lang: fr-ok
  "assistants.mcp.oauth.tokenEndpoint": "Point de jeton", // lang: fr-ok
  "assistants.mcp.oauth.clientId": "Identifiant du client", // lang: fr-ok
  "assistants.mcp.oauth.clientSecret":
    "Secret du client (aucun pour un client public)", // lang: fr-ok
  "assistants.mcp.oauth.scopes": "Portées, séparées par des espaces", // lang: fr-ok
  "assistants.mcp.oauth.revocationEndpoint": "Point de révocation (facultatif)", // lang: fr-ok
  "assistants.mcp.oauth.missing":
    "Les points d'autorisation et de jeton et l'identifiant du client sont nécessaires", // lang: fr-ok
  "assistants.profile.title": "Profil", // lang: fr-ok
  "assistants.profile.back": "Retour aux plugins", // lang: fr-ok
  "assistants.profile.reading": "les profils de plugins", // lang: fr-ok
  "assistants.profile.noSuchTitle": "Profil introuvable", // lang: fr-ok
  "assistants.profile.noSuch": "Aucun plugin installé ne déclare {name}.", // lang: fr-ok
  "assistants.profile.thisProfile": "ce profil", // lang: fr-ok
  "assistants.profile.declaredBy":
    "Déclaré par {plugin}. Un agent qui nomme ce profil dans ses {key} obtient les outils ci-dessous de n'importe quelle instance que l'organisation exécute d'un serveur qui l'implémente.", // lang: fr-ok
  "assistants.profile.tools": "Outils ({count})", // lang: fr-ok
  "assistants.profile.implementations": "Implémentations ({count})", // lang: fr-ok
  "assistants.profile.nothingTitle": "Rien ne l'implémente", // lang: fr-ok
  "assistants.profile.nothing":
    "Aucun serveur installé ne déclare implémenter ce profil ; un agent qui le nomme n'a aucun outil tant qu'il n'y en a pas un d'installé.", // lang: fr-ok
  "assistants.profile.instancesOf": "Instances de {server}", // lang: fr-ok
  "assistants.profile.default": "Par défaut", // lang: fr-ok
  "assistants.profile.connector": "Connecteur", // lang: fr-ok
  "assistants.plugins.refused": "refusé", // lang: fr-ok
  "assistants.plugins.request.kind": "un plugin", // lang: fr-ok
  "assistants.plugins.request.ask": "Le demander à un administrateur", // lang: fr-ok
  "assistants.plugins.request.intro": "Seul un administrateur installe un plugin. Votre demande attend dans la boîte de réception des personnes qui le peuvent ; rien n'est installé avant leur décision.", // lang: fr-ok
  "assistants.plugins.request.sent": "Demandé. Les personnes qui peuvent installer des plugins le verront dans leur boîte de réception ; la réponse s'affiche sur cette page.", // lang: fr-ok
  "assistants.plugins.request.yours": "Votre demande :", // lang: fr-ok
  "assistants.plugins.request.adminHint": "Installer le plugin ci-dessous répond à cette demande.", // lang: fr-ok
  "assistants.plugins.request.inboxIntro": "Un plugin qu'un membre a demandé. Approuver ouvre la page du plugin : l'installer répond à la demande.", // lang: fr-ok
  "assistants.plugins.title": "Plugins", // lang: fr-ok
  "assistants.plugins.intro":
    "Un plugin regroupe des agents et ce dont ils ont besoin : compétences, modèles, évaluations, procédures d'installation et serveurs MCP que la plateforme exécute. Il provient d'une source que le déploiement déclare et à laquelle il se fie par sa signature. Un plugin qui apporte un serveur ou une compétence à haut risque attend un second administrateur avant toute installation.", // lang: fr-ok
  "assistants.plugins.uninstallMany":
    "Désinstaller {n} plugin(s) : {names} ? Ce que chacun a apporté et que personne n'a modifié est retiré et ses serveurs s'arrêtent ; ce que l'organisation a modifié ou qu'un projet épingle reste à l'organisation.", // lang: fr-ok
  "assistants.plugins.allPlugins": "Tous les plugins", // lang: fr-ok
  "assistants.plugins.checking": "Vérification…", // lang: fr-ok
  "assistants.plugins.check": "Rechercher des mises à jour", // lang: fr-ok
  "assistants.plugins.checkNote":
    "La version la plus récente de chaque plugin est lue depuis sa source au démarrage de la plateforme puis toutes les dix minutes. Vérifier lit les sources maintenant.", // lang: fr-ok
  "assistants.plugins.installedReading": "les plugins installés", // lang: fr-ok
  "assistants.plugins.waitingTitle":
    "En attente d'un second administrateur ({count})", // lang: fr-ok
  "assistants.plugins.waitingIntro":
    "Chaque demande a été entièrement vérifiée à la version et à l'empreinte de contenu affichées. Un autre administrateur que celui qui l'a demandée l'approuve ; le plugin est alors récupéré de nouveau et installé seulement si son empreinte est inchangée.", // lang: fr-ok
  "assistants.plugins.waitingTitleAny": "En attente d'approbation ({count})", // lang: fr-ok
  "assistants.plugins.waitingIntroAny":
    "Chaque demande a été entièrement vérifiée à la version et à l'empreinte de contenu affichées. Ce déploiement n'exige pas de second administrateur : tout administrateur l'approuve, y compris celui qui l'a demandée ; le plugin est alors récupéré de nouveau et installé seulement si son empreinte est inchangée.", // lang: fr-ok
  "assistants.plugins.approvedEarlier": "Approuvés précédemment ({count})", // lang: fr-ok
  "assistants.plugins.approvedBy": "{version} — {action}, approuvé par {by}", // lang: fr-ok
  "assistants.plugins.sources": "Sources", // lang: fr-ok
  "assistants.plugins.sourcesIntro":
    "Déclarées par l'opérateur de ce déploiement, pas ici. Chacune liste ce que son index propose ; une version hors de la plage de ce cœur est affichée mais ne peut pas être installée.", // lang: fr-ok
  "assistants.plugins.sourcesReading": "les sources de plugins", // lang: fr-ok
  "assistants.plugins.noSourceTitle": "Aucune source déclarée", // lang: fr-ok
  "assistants.plugins.noSource":
    "L'opérateur déclare les sources dans le chart (`global.plugins.sources`).", // lang: fr-ok
  "assistants.plugins.pendingTitle": "En attente d'un second administrateur", // lang: fr-ok
  "assistants.plugins.pending":
    "Rien n'est encore installé : {plugin} nécessite l'approbation d'un autre administrateur. Motif : {reason}", // lang: fr-ok
  "assistants.plugins.alsoInstalled": "Également installés, car il les requiert : {list}.", // lang: fr-ok
  "assistants.plugins.requiredTitle": "Plugins requis à installer d'abord", // lang: fr-ok
  "assistants.plugins.requiredIntro":
    "Ce geste installe aussi, depuis la même source et avant lui : {list}.", // lang: fr-ok
  "assistants.plugins.installWithRequired": "Les installer et installer", // lang: fr-ok
  "assistants.plugins.upgradeWithRequired": "Les installer et mettre à jour", // lang: fr-ok
  "assistants.plugins.installedOutcome": "Installé", // lang: fr-ok
  "assistants.plugins.isInstalled": "{name} {version} est installé.", // lang: fr-ok
  "assistants.plugins.approvedTitle": "Approuvé et installé", // lang: fr-ok
  "assistants.plugins.upgradedTitle": "Mis à jour", // lang: fr-ok
  "assistants.plugins.moved": "{name} est passé de {from} à {to}.", // lang: fr-ok
  "assistants.plugins.offered":
    " Modifiés par l'organisation, donc mise à jour proposée et non écrasée : {list}.", // lang: fr-ok
  "assistants.plugins.heldTitle": "Pas en production ({count})", // lang: fr-ok
  "assistants.plugins.held":
    "{agent} : la version {version} est enregistrée, et la précédente répond toujours. Corrigez la cause, puis publiez la version depuis la page de l'agent. Raison : {reason}", // lang: fr-ok
  "assistants.plugins.checkedTitle": "Sources vérifiées", // lang: fr-ok
  "assistants.plugins.upToDate":
    "Chaque plugin installé est à la version la plus récente que propose sa source.", // lang: fr-ok
  "assistants.plugins.available": "Disponibles : {list}.", // lang: fr-ok
  "assistants.plugins.noneList": "aucun", // lang: fr-ok
  "assistants.plugins.uninstalledTitle": "{name} {version} désinstallé", // lang: fr-ok
  "assistants.plugins.removed":
    "Supprimés — agents : {agents} ; compétences : {skills}.", // lang: fr-ok
  "assistants.plugins.kept":
    "Conservés comme propres à l'organisation (modifiés ici, épinglés par un projet ou portés par un agent conservé) — agents : {agents} ; compétences : {skills}.", // lang: fr-ok
  "assistants.plugins.nothingKept": "Rien n'a été conservé.", // lang: fr-ok
  "assistants.plugins.default": "Par défaut", // lang: fr-ok
  "assistants.plugins.latest": "{version} disponible", // lang: fr-ok
  "assistants.plugins.source": "Source", // lang: fr-ok
  "assistants.plugins.digest": "Empreinte", // lang: fr-ok
  "assistants.plugins.publisher": "Éditeur", // lang: fr-ok
  "assistants.plugins.installed": "Installé", // lang: fr-ok
  "assistants.plugins.installedBy": "{date} par {by}", // lang: fr-ok
  "assistants.plugins.thePlatform": "la plateforme (un plugin par défaut)", // lang: fr-ok
  "assistants.plugins.serversOf": "Serveurs de {plugin}", // lang: fr-ok
  "assistants.plugins.upgrading": "Mise à jour…", // lang: fr-ok
  "assistants.plugins.upgradeTo": "Mettre à jour vers {version}", // lang: fr-ok
  "assistants.plugins.uninstall": "Désinstaller", // lang: fr-ok
  "assistants.plugins.uninstallQuestion":
    "Désinstaller {name} {version} ? Ce qu'il a apporté et que personne n'a modifié est supprimé et ses serveurs s'arrêtent ; ce que l'organisation a modifié ou qu'un projet épingle reste propre à l'organisation.", // lang: fr-ok
  "assistants.plugins.broughtNothing": "Il n'a rien apporté.", // lang: fr-ok
  "assistants.plugins.brought": "Ce qu'il a apporté", // lang: fr-ok
  "assistants.plugins.profilesDeclared": "Profils qu'il déclare", // lang: fr-ok
  "assistants.plugins.profile": "Profil {profile}", // lang: fr-ok
  "assistants.plugins.toolsOne": "{count} outil", // lang: fr-ok
  "assistants.plugins.toolsMany": "{count} outils", // lang: fr-ok
  "assistants.plugins.instancesOne": "{count} instance", // lang: fr-ok
  "assistants.plugins.instancesMany": "{count} instances", // lang: fr-ok
  "assistants.plugins.server": "Serveur {server}", // lang: fr-ok
  "assistants.plugins.implements": "implémente {profiles}", // lang: fr-ok
  "assistants.plugins.instancesReading": "les instances de {server}", // lang: fr-ok
  "assistants.plugins.instancesOf": "Instances de {server}", // lang: fr-ok
  "assistants.plugins.deleteInstance":
    "Supprimer l'instance {name} ? Son connecteur, ses paramètres, ses secrets et son Deployment sont supprimés ; les agents qui la nomment directement perdent ses outils.", // lang: fr-ok
  "assistants.plugins.delete": "Supprimer", // lang: fr-ok
  "assistants.plugins.instance": "Instance {name}", // lang: fr-ok
  "assistants.plugins.noReplica":
    "aucune réplique tant que ses paramètres sont incomplets", // lang: fr-ok
  "assistants.plugins.configure": "Configurer", // lang: fr-ok
  "assistants.plugins.viewConnector": "Voir son connecteur", // lang: fr-ok
  "assistants.plugins.addInstance": "Ajouter une instance", // lang: fr-ok
  "assistants.plugins.newName": "Nom de la nouvelle instance de {server}", // lang: fr-ok
  "assistants.plugins.nameHint":
    "Il devient le nom du connecteur, et ses outils s'appellent {tool}.", // lang: fr-ok
  "assistants.plugins.namePlaceholder": "nom", // lang: fr-ok
  "assistants.plugins.invalid": " Ce nom n'est pas valide.", // lang: fr-ok
  "assistants.plugins.exists": " Cette instance existe déjà.", // lang: fr-ok
  "assistants.plugins.adding": "Ajout…", // lang: fr-ok
  "assistants.plugins.addConfigure": "Ajouter et configurer", // lang: fr-ok
  "assistants.plugins.cancel": "Annuler", // lang: fr-ok
  "assistants.plugins.approvalLine": "{version} — {action} depuis {source}", // lang: fr-ok
  "assistants.plugins.askedBy": "Demandé par {by} le {date}. Motif : {reason}", // lang: fr-ok
  "assistants.plugins.youAsked":
    "Vous l'avez demandé : un autre administrateur l'approuve.", // lang: fr-ok
  "assistants.plugins.youAskedDeployment":
    "Vous l'avez demandé, et vous pouvez l'approuver vous-même : ce déploiement n'exige pas de second administrateur.", // lang: fr-ok
  "assistants.plugins.youAskedSoleAdmin":
    "Vous l'avez demandé, et vous pouvez l'approuver vous-même : vous êtes le seul administrateur de l'organisation.", // lang: fr-ok
  "assistants.plugins.approving": "Approbation…", // lang: fr-ok
  "assistants.plugins.approve": "Approuver et installer", // lang: fr-ok
  "assistants.plugins.index": "Index", // lang: fr-ok
  "assistants.plugins.trust": "Confiance", // lang: fr-ok
  "assistants.plugins.indexError": "L'index n'a pas pu être lu", // lang: fr-ok
  "assistants.plugins.installedFrom":
    "Installé ({version}{from}).", // lang: fr-ok
  "assistants.plugins.fromSource": " depuis {source}", // lang: fr-ok
  "assistants.plugins.noVersion": "Aucune version n'admet ce cœur.", // lang: fr-ok
  "assistants.plugins.versions": "Versions :", // lang: fr-ok
  "assistants.plugins.core": "cœur {core}", // lang: fr-ok
  "assistants.plugins.needsCore": " (exige le cœur {core})", // lang: fr-ok
  "assistants.plugins.version": "Version", // lang: fr-ok
  "assistants.plugins.installing": "Installation…", // lang: fr-ok
  "assistants.plugins.install": "Installer", // lang: fr-ok
  "assistants.plugins.search": "Nom, source, éditeur ou contenu", // lang: fr-ok
  "assistants.plugins.status": "État", // lang: fr-ok
  "assistants.plugins.offeredVersion": "Proposée", // lang: fr-ok
  "assistants.plugins.statusNotInstalled": "Non installé", // lang: fr-ok
  "assistants.plugins.statusNoVersion": "Aucune version pour ce cœur", // lang: fr-ok
  "assistants.plugins.statusWaiting": "En attente d'approbation", // lang: fr-ok
  "assistants.plugins.filterLabel": "Afficher les plugins qui sont", // lang: fr-ok
  "assistants.plugins.filterAll": "Tous ({count})", // lang: fr-ok
  "assistants.plugins.filterInstalled": "Installés ({count})", // lang: fr-ok
  "assistants.plugins.filterUpdates": "Mises à jour ({count})", // lang: fr-ok
  "assistants.plugins.filterWaiting": "En attente d'approbation ({count})", // lang: fr-ok
  "assistants.plugins.filterAvailable": "Non installés ({count})", // lang: fr-ok
  "assistants.plugins.sourceFilter": "Filtrer par source", // lang: fr-ok
  "assistants.plugins.sourceAll": "Toutes les sources", // lang: fr-ok
  "assistants.plugins.noMatchFilter": "Aucun plugin ne correspond à ce filtre.", // lang: fr-ok
  "assistants.plugins.emptyTitle": "Aucun plugin pour l'instant", // lang: fr-ok
  "assistants.plugins.empty": "Les sources que le déploiement déclare n'en proposent aucun, et aucun n'est installé.", // lang: fr-ok
  "assistants.plugins.installMany": "Installer {n} plugin(s) : {names} ? Un plugin qui apporte un serveur ou une compétence à haut risque attend un second administrateur avant toute installation.", // lang: fr-ok
  "assistants.plugins.upgrade": "Mettre à jour", // lang: fr-ok
  "assistants.plugins.upgradeMany": "Mettre à jour {n} plugin(s) : {names} ? Ce que l'organisation a modifié reste en l'état ; un plugin qui apporte un nouveau serveur attend un second administrateur.", // lang: fr-ok
  "assistants.plugins.bulkWaitingTitle": "En attente d'un second administrateur ({count})", // lang: fr-ok
  "assistants.plugins.bulkWaiting": "Rien n'est encore changé pour {plugin} : il faut l'approbation d'un autre administrateur, sur sa page. Raison : {reason}", // lang: fr-ok
  "assistants.plugins.sourcesReadingNote": "Lecture des sources : les plugins qu'elles proposent rejoignent la liste à mesure qu'elles répondent.", // lang: fr-ok
  "assistants.plugins.sourceUnreadable": "La source {source} n'a pas répondu : les plugins qu'elle propose manquent à cette liste : {error}", // lang: fr-ok
  "assistants.plugins.offersCount": "Plugins proposés", // lang: fr-ok
  "assistants.plugins.sourceState": "État", // lang: fr-ok
  "assistants.plugins.sourceRead": "Lue", // lang: fr-ok
  "assistants.plugins.installSection": "Installer", // lang: fr-ok
  "assistants.plugins.versionsSection": "Versions proposées", // lang: fr-ok
  "assistants.plugins.installedSection": "Installé", // lang: fr-ok
  "assistants.plugins.unknown": "{name} n'est ni installé dans cette organisation ni proposé par une source.", // lang: fr-ok
  "assistants.plugins.noOffer": "Aucune source ne le propose.", // lang: fr-ok
  "assistants.mcp.custom.add": "Ajouter un serveur personnalisé", // lang: fr-ok
  "assistants.mcp.custom.title": "Un serveur MCP personnalisé", // lang: fr-ok
  "assistants.mcp.custom.intro":
    "Un serveur MCP absent de la bibliothèque : donnez son adresse https, Tranibor lui demande ce qu'il est et comment on s'y connecte, puis vous l'installez comme une entrée de la bibliothèque, ses outils fermés à la naissance.", // lang: fr-ok
  "assistants.mcp.custom.urlLabel": "L'adresse du serveur", // lang: fr-ok
  "assistants.mcp.custom.check": "Vérifier", // lang: fr-ok
  "assistants.mcp.custom.unreachable":
    "L'adresse n'a pas répondu comme un serveur MCP.", // lang: fr-ok
  "assistants.mcp.custom.authNone": "Sans identifiant", // lang: fr-ok
  "assistants.mcp.custom.authBearer": "Une clé", // lang: fr-ok
  "assistants.mcp.custom.authOauth": "Chaque personne se connecte", // lang: fr-ok
  "assistants.mcp.custom.tools": "Outils : {count} ({list})", // lang: fr-ok
  "assistants.mcp.custom.toolsLater":
    "Ses outils sont listés après l'installation.", // lang: fr-ok
  "assistants.mcp.custom.noSignIn":
    "Ce déploiement ne peut pas porter la connexion de chaque personne pour ce serveur.", // lang: fr-ok
  "assistants.mcp.custom.name": "Nom du connecteur", // lang: fr-ok
  "assistants.mcp.custom.perPerson":
    "Chaque personne se connecte avec son propre compte au premier appel d'un agent.", // lang: fr-ok
  "assistants.mcp.custom.availableTo": "Disponible pour", // lang: fr-ok
  "assistants.mcp.custom.selected":
    "Projets sélectionnés (à activer par projet)", // lang: fr-ok
  "assistants.mcp.custom.every": "Tous les projets", // lang: fr-ok
  "assistants.mcp.custom.install": "Installer", // lang: fr-ok
  "assistants.mcp.custom.cancel": "Annuler", // lang: fr-ok
  "assistants.mcp.custom.secretIssued":
    "Le serveur a émis un secret client : installez-le depuis la bibliothèque, ou déclarez-le dans Installés avec son secret.", // lang: fr-ok
  "assistants.mcp.custom.refused": "refusé", // lang: fr-ok
  "assistants.mcp.custom.gesture": "Ajouter un serveur MCP personnalisé", // lang: fr-ok
  "assistants.mcp.custom.reason": "le serveur MCP personnalisé", // lang: fr-ok
  "assistants.madeOf.title": "Composition", // lang: fr-ok
  "assistants.madeOf.reading": "la composition de l'assistant", // lang: fr-ok
  "assistants.madeOf.agent": "Agent", // lang: fr-ok
  "assistants.madeOf.model": "Modèle", // lang: fr-ok
  "assistants.madeOf.runBudget": "Au plus {usd} $ par réponse", // lang: fr-ok
  "assistants.madeOf.plugin": "Plugin", // lang: fr-ok
  "assistants.madeOf.connectors": "Connecteurs", // lang: fr-ok
  "assistants.madeOf.noConnector": "Aucun besoin n'est encore relié.", // lang: fr-ok
  "assistants.madeOf.caps": "Plafonds de dépense", // lang: fr-ok
  "assistants.madeOf.conversation": "Limites des conversations", // lang: fr-ok
  "assistants.madeOf.guardrails": "Garde-fous", // lang: fr-ok
  "assistants.madeOf.locked": "fixé par l'organisation", // lang: fr-ok
  "assistants.madeOf.noSpace":
    "Affiché une fois que vous avez ouvert une conversation avec l'assistant.", // lang: fr-ok
  "assistants.madeOf.readIn":
    "Le modèle et les garde-fous sont lus dans Mon espace, là où tournent vos conversations.", // lang: fr-ok
  "assistants.madeOf.wherePlugin":
    "Se change par une nouvelle version du plugin", // lang: fr-ok
  "assistants.madeOf.whereHere": "Se change sur cette page", // lang: fr-ok
  "assistants.madeOf.wherePolicy":
    "Se change dans la politique de l'organisation", // lang: fr-ok
  "assistants.installations.audienceHeader": "Public", // lang: fr-ok
  "assistants.installations.status": "État", // lang: fr-ok
  "assistants.installations.create": "Créer un assistant", // lang: fr-ok
  // lang: fr-ok
  "assistants.installations.createDescription":
    "Un assistant vient d’un plugin installé dans l’organisation : choisissez le plugin, l’assistant qu’il fournit, sa configuration, qui lui parle et qui le gère. Ses sources se lient sur sa page une fois créé.", // lang: fr-ok
  // lang: fr-ok
  "assistants.installations.morePlugins":
    "L’assistant voulu n’est pas proposé ? Installez d’abord le plugin qui le fournit :", // lang: fr-ok
  "assistants.installations.pluginLibrary": "la bibliothèque de plugins", // lang: fr-ok
  // lang: fr-ok
  "assistants.installations.adminOnly":
    "Seul un administrateur de l’organisation crée un assistant.", // lang: fr-ok
  "assistants.list.descriptionHeader": "Ce qu’il fait", // lang: fr-ok
  "assistants.list.org": "Organisation", // lang: fr-ok
  "assistants.list.status": "État", // lang: fr-ok
  "assistants.detail.assistantPage": "Page de l’assistant", // lang: fr-ok
  "assistants.workspace.manage": "Gérer cet assistant", // lang: fr-ok
  "assistants.workspace.sourcesEdit": "Modifier les sources et les opérations", // lang: fr-ok
  // lang: fr-ok
  "assistants.workspace.sourcesEditIntro":
    "Vous gérez cet assistant : ses connecteurs, ses bases de connaissances et les règles de ses opérations se modifient sur sa page de gestion.", // lang: fr-ok
  // lang: fr-ok
  "assistants.workspace.sourcesOwners":
    "Les propriétaires de cet assistant et les administrateurs de l’organisation modifient ses sources.", // lang: fr-ok
  // lang: fr-ok
  "assistants.sources.intro":
    "Chaque source que l’assistant déclare est liée à un connecteur de l’organisation ; une source facultative peut être coupée. Sous chaque source, les opérations qu’elle utilise et si une conversation peut les appeler.", // lang: fr-ok
  "assistants.sources.switchedOn": "{need} activée", // lang: fr-ok
  "assistants.sources.operationsOf": "Opérations de {need}", // lang: fr-ok
  // lang: fr-ok
  "assistants.sources.operationsRule":
    "Qu’une opération puisse être appelée est la règle de l’organisation pour le connecteur {connector} : elle vaut pour tous les agents et assistants qui l’utilisent.", // lang: fr-ok
  "assistants.sources.openConnector": "Ouvrir {connector}", // lang: fr-ok
  // lang: fr-ok
  "assistants.sources.adminDecides":
    "Un administrateur de l’organisation modifie ces règles.", // lang: fr-ok
  // lang: fr-ok
  "assistants.sources.notServed": "{connector} ne sert pas : {operations}.", // lang: fr-ok
  "assistants.sources.usedTitle": "Utilisées par cet assistant", // lang: fr-ok
  // lang: fr-ok
  "assistants.sources.usedIntro":
    "Décochez une opération que cet assistant ne doit pas appeler. Seul cet assistant est restreint : la règle du connecteur reste la même pour tous les autres agents et assistants, et cocher une opération n’ouvre jamais celle que le connecteur interdit.", // lang: fr-ok
  "assistants.sources.usedBy": "{operation} utilisée par cet assistant", // lang: fr-ok
  "assistants.sources.forbiddenByConnector": "indisponible : la règle du connecteur l’interdit", // lang: fr-ok
  "assistants.sources.offHere": "coupée pour cet assistant", // lang: fr-ok
};
