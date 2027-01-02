// SPDX-License-Identifier: Apache-2.0
// The French messages of the shell, the top-level pages, activity, spend and account (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { shell as english } from "./shell.en";

export const shell: Record<keyof typeof english, string> = {
  "shell.nav.home": "Accueil", // lang: fr-ok
  "shell.nav.ask": "Ask", // lang: fr-ok
  "shell.nav.code": "Code", // lang: fr-ok
  "shell.code.title": "Code", // lang: fr-ok
  "shell.code.description": // lang: fr-ok
    "Une session de code, c'est votre propre CLI de code (Claude Code ou opencode) sur un projet, avec la clé plafonnée de l'organisation ou votre propre compte d'IA, et vue par la plateforme.", // lang: fr-ok
  "shell.code.start": "Pour commencer", // lang: fr-ok
  "shell.code.step.install": "Installer le CLI", // lang: fr-ok
  "shell.code.step.login": "Se connecter", // lang: fr-ok
  "shell.code.step.project": "Ouvrir une session sur un projet", // lang: fr-ok
  "shell.code.step.item": "Ou reprendre un dossier", // lang: fr-ok
  "shell.code.copy": "Copier : {what}", // lang: fr-ok
  "shell.code.mine": "Vos sessions", // lang: fr-ok
  "shell.code.reading": "Lecture de vos sessions de code…", // lang: fr-ok
  "shell.code.none": "Vous n'avez pas encore ouvert de session de code.", // lang: fr-ok
  "shell.code.col.status": "Statut", // lang: fr-ok
  "shell.code.col.project": "Projet", // lang: fr-ok
  "shell.code.col.item": "Dossier", // lang: fr-ok
  "shell.code.col.tool": "Outil", // lang: fr-ok
  "shell.code.col.credential": "Identifiants", // lang: fr-ok
  "shell.code.col.duration": "Durée", // lang: fr-ok
  "shell.code.col.spent": "Dépensé", // lang: fr-ok
  "shell.code.sessions": "Vos sessions de code", // lang: fr-ok
  "shell.code.status.open": "Ouverte", // lang: fr-ok
  "shell.code.status.closed": "Fermée", // lang: fr-ok
  "shell.code.status.expired": "Expirée", // lang: fr-ok
  "shell.code.status.revoked": "Révoquée", // lang: fr-ok
  "shell.code.status.failed": "En échec", // lang: fr-ok
  "shell.code.off.title": "Les sessions de code ne sont pas ouvertes dans cette organisation", // lang: fr-ok
  "shell.code.off.admin": "L'organisation n'a pas ouvert les sessions de code. Activez-les dans {link}.", // lang: fr-ok
  "shell.code.off.member": "L'organisation n'a pas ouvert les sessions de code. Un administrateur les active dans Administration > Sessions de code.", // lang: fr-ok
  "shell.code.local.title": "Travailler dessus en local", // lang: fr-ok
  "shell.code.local.body": "Reprenez ce dossier dans votre propre CLI de code : la plateforme le met en pause et vous le rend quand vous avez fini.", // lang: fr-ok
  "shell.code.local.copy": "Copier la commande", // lang: fr-ok
  "shell.nav.artifacts": "Artefacts", // lang: fr-ok
  "shell.nav.projects": "Projets", // lang: fr-ok
  "shell.nav.agents": "Agents", // lang: fr-ok
  "shell.nav.skills": "Compétences", // lang: fr-ok
  "shell.nav.knowledge": "Connaissances", // lang: fr-ok
  "shell.nav.knowledgeBases": "Bases de connaissance", // lang: fr-ok
  "shell.nav.memories": "Mémoires", // lang: fr-ok
  "shell.nav.mcpServers": "Serveurs MCP", // lang: fr-ok
  "shell.nav.connectorTypes": "Types de connecteurs", // lang: fr-ok
  "shell.nav.plugins": "Plugins", // lang: fr-ok
  "shell.nav.assistants": "Assistants", // lang: fr-ok
  "shell.nav.inbox": "Boîte de réception", // lang: fr-ok
  "shell.nav.activity": "Activité", // lang: fr-ok
  "shell.nav.integrations": "Intégrations", // lang: fr-ok
  "shell.nav.connectAssistant": "Connecter mon assistant", // lang: fr-ok
  "shell.nav.spend": "Dépenses", // lang: fr-ok
  "shell.nav.usage": "Usage", // lang: fr-ok
  "shell.nav.admin": "Administration", // lang: fr-ok
  "shell.nav.groupWork": "Travail", // lang: fr-ok
  "shell.nav.groupLibrary": "Bibliothèque", // lang: fr-ok
  "shell.nav.groupOrganisation": "Organisation", // lang: fr-ok
  "shell.nav.groupDefine": "Définir", // lang: fr-ok
  "shell.nav.groupConfigure": "Configurer", // lang: fr-ok
  "shell.nav.overview": "Vue d'ensemble", // lang: fr-ok
  "shell.nav.board": "Tableau", // lang: fr-ok
  "shell.nav.flow": "Flux", // lang: fr-ok
  "shell.nav.findings": "Constats", // lang: fr-ok
  "shell.nav.workflows": "Workflows", // lang: fr-ok
  "shell.nav.actions": "Actions", // lang: fr-ok
  "shell.nav.memory": "Mémoire", // lang: fr-ok
  "shell.nav.members": "Membres", // lang: fr-ok
  "shell.nav.settings": "Paramètres", // lang: fr-ok
  "shell.nav.groupPeople": "Personnes et accès", // lang: fr-ok
  "shell.nav.groupNetwork": "Réseau et traçabilité", // lang: fr-ok
  "shell.nav.groupAi": "IA et modèles", // lang: fr-ok
  "shell.nav.groupUses": "Usages", // lang: fr-ok
  "shell.nav.policyCeiling": "Plafonds", // lang: fr-ok
  "shell.nav.groups": "Groupes", // lang: fr-ok
  "shell.nav.notifications": "Notifications",
  "shell.nav.automations": "Automatisations", // lang: fr-ok
  "shell.nav.codeSessions": "Sessions de code", // lang: fr-ok
  "shell.nav.artifactSettings": "Artefacts", // lang: fr-ok
  "shell.nav.installedConnectors": "Connecteurs installés", // lang: fr-ok
  "shell.nav.models": "Modèles", // lang: fr-ok
  "shell.nav.remoteAgents": "Agents distants", // lang: fr-ok
  "shell.nav.network": "Réseau", // lang: fr-ok
  "shell.nav.outposts": "Avant-postes", // lang: fr-ok
  "shell.nav.identity": "Identité", // lang: fr-ok
  "shell.nav.audit": "Journal d'audit", // lang: fr-ok
  "shell.nav.groupInstance": "Instance (toutes les organisations)", // lang: fr-ok
  "shell.nav.platform": "Plateforme", // lang: fr-ok
  "shell.nav.dataRetention": "Conservation des données", // lang: fr-ok
  "shell.nav.githubApp": "Application GitHub", // lang: fr-ok
  "shell.nav.edition": "Édition", // lang: fr-ok
  "shell.nav.profile": "Profil", // lang: fr-ok
  "shell.nav.pageLibrary": "Bibliothèque", // lang: fr-ok
  "shell.nav.pagePinAgent": "Épingler un agent", // lang: fr-ok
  "shell.nav.pageNewKnowledgeBase": "Nouvelle base de connaissances", // lang: fr-ok
  "shell.nav.pageNewWorkItem": "Nouveau dossier", // lang: fr-ok
  "shell.nav.pageNewWorkflow": "Nouveau workflow", // lang: fr-ok
  "shell.nav.pageInviteMember": "Inviter un membre", // lang: fr-ok
  "shell.nav.pageGeneral": "Général", // lang: fr-ok
  "shell.nav.pageConnections": "Connexions", // lang: fr-ok
  "shell.nav.pageGuardrails": "Garde-fous", // lang: fr-ok
  "shell.nav.pagePeople": "Personnes", // lang: fr-ok
  "shell.nav.pageDangerZone": "Zone de danger", // lang: fr-ok
  "shell.nav.recent": "Récents", // lang: fr-ok
  "shell.nav.waiting": "{n} en attente", // lang: fr-ok
  "shell.nav.allOf": "Retour à", // lang: fr-ok
  "shell.nav.allOfTitle": "Retour à {org}", // lang: fr-ok
  "shell.nav.projectSwitchLabel": "Projet {name} : changer de projet", // lang: fr-ok
  "shell.nav.switchProject": "Changer de projet", // lang: fr-ok
  "shell.sidebar.label": "Barre latérale", // lang: fr-ok
  "shell.sidebar.mainNavigation": "Navigation principale", // lang: fr-ok
  "shell.sidebar.expand": "Déplier la barre latérale", // lang: fr-ok
  "shell.sidebar.collapse": "Replier la barre latérale", // lang: fr-ok
  "shell.topNav.currentOrg": "Organisation actuelle", // lang: fr-ok
  "shell.topNav.org": "Org. {org}", // lang: fr-ok
  "shell.topNav.noOrg": "Aucune organisation", // lang: fr-ok
  "shell.topNav.signIn": "Se connecter", // lang: fr-ok
  "shell.topNav.demo": "Démo · données fictives", // lang: fr-ok
  "shell.topNav.menu": "Menu", // lang: fr-ok
  "shell.account.label": "Compte de {name}", // lang: fr-ok
  "shell.account.blockLabel": "{name}, {organisation} : menu du compte", // lang: fr-ok
  "shell.account.blockLabelAlone": "{name} : menu du compte", // lang: fr-ok
  "shell.account.myAccount": "Mon compte", // lang: fr-ok
  "shell.account.mySessions": "Mes sessions", // lang: fr-ok
  "shell.account.myTokens": "Mes jetons d'accès", // lang: fr-ok
  "shell.account.theme": "Thème", // lang: fr-ok
  "shell.account.signOut": "Se déconnecter", // lang: fr-ok
  "shell.language.label": "Langue", // lang: fr-ok
  "shell.title.ticket": "dossier", // lang: fr-ok
  "shell.title.run": "exécution", // lang: fr-ok
  "shell.title.action": "action", // lang: fr-ok
  "shell.title.section": "rubrique", // lang: fr-ok
  "shell.title.projects": "projets", // lang: fr-ok
  "shell.activity.filters": "Filtres", // lang: fr-ok
  "shell.activity.agent": "Agent", // lang: fr-ok
  "shell.activity.everyAgent": "Tous les agents", // lang: fr-ok
  "shell.activity.assistant": "Assistant", // lang: fr-ok
  "shell.activity.installationId": "Identifiant d'installation", // lang: fr-ok
  "shell.activity.kind": "Type", // lang: fr-ok
  "shell.activity.everything": "Tout", // lang: fr-ok
  "shell.activity.runs": "Exécutions", // lang: fr-ok
  "shell.activity.turns": "Tours de conversation", // lang: fr-ok
  "shell.activity.codeSessions": "Sessions de code", // lang: fr-ok
  "shell.activity.codeSessionOf": "{tool} pour {person}", // lang: fr-ok
  "shell.activity.credential.gateway": "Clé de l'organisation", // lang: fr-ok
  "shell.activity.credential.subscription": "Abonnement personnel", // lang: fr-ok
  "shell.activity.revokeBefore": "Révoquer", // lang: fr-ok
  "shell.activity.revokeAfter":
    "maintenant ? Sa clé et son jeton cessent de fonctionner aussitôt, le dossier qu'elle avait mis en pause est libéré, et l'outil de la personne l'apprend à son prochain battement.", // lang: fr-ok
  "shell.activity.revokeConfirm": "Révoquer la session", // lang: fr-ok
  "shell.activity.revoke": "Révoquer", // lang: fr-ok
  "shell.activity.openItem": "Ouvrir le dossier", // lang: fr-ok
  "shell.activity.live": "En direct", // lang: fr-ok
  "shell.activity.polled": "Relu toutes les {seconds} s", // lang: fr-ok
  "shell.activity.readWhat": "ce qui tourne", // lang: fr-ok
  "shell.activity.inFlight": "En cours ({count})", // lang: fr-ok
  "shell.activity.finished": "Terminés ({count})", // lang: fr-ok
  "shell.activity.nothingRunning": "Rien ne tourne.", // lang: fr-ok
  "shell.activity.nothingEnded":
    "Rien ne s'est terminé dans la dernière heure.", // lang: fr-ok
  "shell.activity.stepsOf": "Étapes de {label}", // lang: fr-ok
  "shell.activity.model": "Modèle", // lang: fr-ok
  "shell.activity.elapsed": "Durée écoulée", // lang: fr-ok
  "shell.activity.tokensSoFar": "Jetons à ce stade", // lang: fr-ok
  "shell.activity.declared": "(déclaré)", // lang: fr-ok
  "shell.activity.declaredHint": "Déclaré par la personne d'après le rapport de son CLI de code ; non mesuré par la plateforme, jamais compté en dépense", // lang: fr-ok
  "shell.activity.costSoFar": "Coût à ce stade", // lang: fr-ok
  "shell.activity.stopBefore": "Arrêter", // lang: fr-ok
  "shell.activity.stopAfter":
    "maintenant ? L'exécution est annulée là où elle en est ; son dossier attend une personne, qui relance l'étape, arrête le dossier ou le fait avancer.", // lang: fr-ok
  "shell.activity.stopConfirm": "Arrêter l'exécution", // lang: fr-ok
  "shell.activity.of": "de", // lang: fr-ok
  "shell.activity.onlyThisAssistant": "Seulement les tours de cet assistant", // lang: fr-ok
  "shell.activity.onlyTurnsOf": "Seulement les tours de {name}", // lang: fr-ok
  "shell.activity.for": "pour", // lang: fr-ok
  "shell.activity.readSteps": "les étapes de l'exécution", // lang: fr-ok
  "shell.activity.noStep": "Aucune étape enregistrée pour l'instant.", // lang: fr-ok
  "shell.stop.button": "Arrêter", // lang: fr-ok
  "shell.stop.reason": "Pourquoi il est arrêté", // lang: fr-ok
  "shell.spend.rowTokens":
    "{input} en entrée · {output} en sortie · {cached} en cache · {cacheWrite} écrits en cache", // lang: fr-ok
  "shell.spend.nothingSpent": "Rien n'a été dépensé ici sur cette période.", // lang: fr-ok
  "shell.spend.doorModel": "Modèle", // lang: fr-ok
  "shell.spend.doorModelMeaning": "Les appels d'outils de l'agent lui-même", // lang: fr-ok
  "shell.spend.doorScript": "Script", // lang: fr-ok
  "shell.spend.doorScriptMeaning":
    "Appels d'un script écrit par l'agent, via la passerelle d'outils", // lang: fr-ok
  "shell.spend.doorJob": "Tâche planifiée", // lang: fr-ok
  "shell.spend.doorJobMeaning": "Appels d'une étape de tâche planifiée", // lang: fr-ok
  "shell.spend.doorNone": "Aucune enregistrée", // lang: fr-ok
  "shell.spend.doorNoneMeaning":
    "Appels comptabilisés avant que la porte ne soit enregistrée", // lang: fr-ok
  "shell.spend.byDoor": "Appels d'outils par porte", // lang: fr-ok
  "shell.spend.byDoorRead": "les appels d'outils par porte", // lang: fr-ok
  "shell.spend.door": "Porte", // lang: fr-ok
  "shell.spend.shareOfCalls": "Part des appels", // lang: fr-ok
  "shell.spend.calls": "Appels", // lang: fr-ok
  "shell.spend.cost": "Coût", // lang: fr-ok
  "shell.spend.callsOne": "{count} appel", // lang: fr-ok
  "shell.spend.callsMany": "{count} appels", // lang: fr-ok
  "shell.spend.doorNote":
    "Chaque appel est gouverné de la même façon, quelle que soit sa porte : la porte dit qui l'a fait, jamais ce qu'il peut faire.", // lang: fr-ok
  "shell.month.title": "Ce mois-ci", // lang: fr-ok
  "shell.month.read": "les dépenses de ce mois-ci", // lang: fr-ok
  "shell.month.eyebrow": "Budget et réalisé", // lang: fr-ok
  "shell.month.spentIn": "Dépensé en {elapsed} jours sur {days}", // lang: fr-ok
  "shell.month.forecast": "Prévision à la fin du mois (linéaire)", // lang: fr-ok
  "shell.month.over": "Budget dépassé", // lang: fr-ok
  "shell.month.overByEnd": "Budget dépassé d'ici la fin du mois", // lang: fr-ok
  "shell.month.share": "{percent} % du budget dépensé", // lang: fr-ok
  "shell.month.defaultProject":
    "Personne n'a fixé de budget quotidien pour l'organisation. Ce qui borne la dépense est le plafond quotidien de la politique du projet ({cap} par jour), tel que son modèle ou le préréglage de la plateforme l'a écrit, sauf si quelqu'un a modifié la politique. Un administrateur fixe un budget dans le plafond de politique de l'organisation (Administration, « Dépense quotidienne par projet »).", // lang: fr-ok
  "shell.month.defaultOrg":
    "Personne n'a fixé de budget quotidien pour l'organisation. Ce qui borne la dépense est le plafond quotidien de la politique de chaque projet ({cap} par jour en tout), tel que son modèle ou le préréglage de la plateforme l'a écrit, sauf si quelqu'un a modifié la politique. Un administrateur fixe un budget dans le plafond de politique de l'organisation (Administration, « Dépense quotidienne par projet »).", // lang: fr-ok
  "shell.month.budgetSet": "Budget : budget quotidien × jours du mois", // lang: fr-ok
  "shell.month.noBudget": "Aucun budget fixé", // lang: fr-ok
  "shell.month.defaultCap":
    "Le plafond par défaut de {cap} par jour s'applique", // lang: fr-ok
  "shell.month.reading": "Lecture : un budget a-t-il été fixé ?", // lang: fr-ok
  "shell.month.unknown": "Impossible de savoir si un budget a été fixé", // lang: fr-ok
  "shell.month.noDailyBudget": "Aucun budget quotidien fixé", // lang: fr-ok
  "shell.tokens.byModel": "Par modèle", // lang: fr-ok
  "shell.tokens.byStage": "Par étape", // lang: fr-ok
  "shell.tokens.byAgent": "Par agent", // lang: fr-ok
  "shell.tokens.byWorkflow": "Par workflow", // lang: fr-ok
  "shell.tokens.byRun": "Par exécution", // lang: fr-ok
  "shell.tokens.byAssistant": "Par assistant", // lang: fr-ok
  "shell.tokens.cost": "Coût", // lang: fr-ok
  "shell.tokens.tokens": "Jetons", // lang: fr-ok
  "shell.tokens.lastDays": "{days} derniers jours", // lang: fr-ok
  "shell.tokens.title": "Jetons et coût", // lang: fr-ok
  "shell.tokens.read": "les jetons et le coût", // lang: fr-ok
  "shell.tokens.input": "Jetons en entrée", // lang: fr-ok
  "shell.tokens.output": "Jetons en sortie", // lang: fr-ok
  "shell.tokens.cached": "Jetons d'entrée en cache", // lang: fr-ok
  "shell.tokens.cachedHint":
    "Une partie de l'entrée, lue dans le cache du modèle", // lang: fr-ok
  "shell.tokens.cacheWrite": "Jetons d'entrée écrits en cache", // lang: fr-ok
  "shell.tokens.cacheWriteHint":
    "Une partie de l'entrée, écrite dans le cache du modèle : plus chère qu'un jeton d'entrée neuf", // lang: fr-ok
  "shell.tokens.groupBy": "Regrouper par", // lang: fr-ok
  "shell.tokens.measure": "Mesure", // lang: fr-ok
  "shell.tokens.tableLabel": "Jetons et coût, {group}", // lang: fr-ok
  "shell.tokensCard.refused": "jeton refusé", // lang: fr-ok
  "shell.tokensCard.title": "Jetons d'accès", // lang: fr-ok
  "shell.tokensCard.introBefore":
    "Tous les jetons que vous détenez : pour l'API et la CLI, ou pour un client d'IA à la porte MCP (créés depuis", // lang: fr-ok
  "shell.tokensCard.or": "ou", // lang: fr-ok
  "shell.tokensCard.copyNow": "Copiez-le maintenant : il ne sera plus affiché", // lang: fr-ok
  "shell.tokensCard.name": "Nom du jeton", // lang: fr-ok
  "shell.tokensCard.create": "Créer un jeton d'API (90 jours)", // lang: fr-ok
  "shell.tokensCard.yours": "Vos jetons d'accès", // lang: fr-ok
  "shell.tokensCard.expiredBadge": "Expiré", // lang: fr-ok
  "shell.tokensCard.expiredOn": "a expiré le {date}", // lang: fr-ok
  "shell.tokensCard.expiresOn": "expire le {date}", // lang: fr-ok
  "shell.tokensCard.expiresNever": "n'expire jamais", // lang: fr-ok
  "shell.tokensCard.lastUsedOn": "dernière utilisation {when}", // lang: fr-ok
  "shell.tokensCard.lastUsedNever": "jamais utilisé", // lang: fr-ok
  "shell.tokensCard.by": "par", // lang: fr-ok
  "shell.tokensCard.revokeQuestion":
    "Révoquer {name} ? Chaque client qui l'utilise est refusé dès son prochain appel ; un jeton révoqué ne revient pas.", // lang: fr-ok
  "shell.tokensCard.revokeConfirm": "Révoquer {name}", // lang: fr-ok
  "shell.tokensCard.revoke": "Révoquer", // lang: fr-ok
  "shell.tokensCard.read": "vos jetons d'accès", // lang: fr-ok
  "shell.tokensCard.none": "Aucun jeton", // lang: fr-ok
  "shell.tokensCard.col.opens": "Ouvre", // lang: fr-ok
  "shell.tokensCard.col.expires": "Expiration", // lang: fr-ok
  "shell.tokensCard.col.lastUsed": "Dernière utilisation", // lang: fr-ok
  "shell.tokensCard.search": "Rechercher un jeton", // lang: fr-ok
  "shell.tokensCard.revokeManyQuestion": "Révoquer ces {n} jetons ? Tout client qui en utilise un est refusé dès son prochain appel — un jeton ne revient pas.", // lang: fr-ok
  "shell.tokensCard.revokeMany": "Révoquer {n} jetons", // lang: fr-ok
  "shell.tokensCard.new": "Nouveau jeton d’accès", // lang: fr-ok
  "shell.tokensCard.nameHint": "À quoi sert le jeton (cli, claude-code…) : il expire dans 90 jours.", // lang: fr-ok
  "shell.tokensCard.copied": "Je l’ai copié", // lang: fr-ok
  "shell.tokensCard.back": "Retour à vos jetons d’accès", // lang: fr-ok
  "shell.common.more": "Plus", // lang: fr-ok
  "shell.tokensCard.scopeMcpWrite": "Client d'IA, peut ouvrir des dossiers", // lang: fr-ok
  "shell.tokensCard.scopeMcpAdmin": "Client d'IA, peut administrer l'organisation", // lang: fr-ok
  "shell.tokensCard.scopeMcpRead": "Client d'IA, lecture seule", // lang: fr-ok
  "shell.tokensCard.scopeApi": "API et CLI", // lang: fr-ok
  "shell.avatar.wrongType": "Une photo est une image PNG, JPEG ou WebP.", // lang: fr-ok
  "shell.avatar.tooLarge": "Une photo fait au plus 2 Mio.", // lang: fr-ok
  "shell.avatar.refused": "Refusé", // lang: fr-ok
  "shell.avatar.choose": "Choisir une photo", // lang: fr-ok
  "shell.avatar.change": "Changer de photo", // lang: fr-ok
  "shell.avatar.upload": "Téléverser une photo", // lang: fr-ok
  "shell.avatar.remove": "Retirer la photo", // lang: fr-ok
  "shell.avatar.hint":
    "PNG, JPEG ou WebP, 2 Mio au plus. Les membres de vos organisations la voient.", // lang: fr-ok
  "shell.sessions.channelOidc": "authentification unique", // lang: fr-ok
  "shell.sessions.channelDevice": "un code approuvé dans la console", // lang: fr-ok
  "shell.sessions.channelSaml": "authentification unique SAML", // lang: fr-ok
  "shell.sessions.channelPairing":
    "un code d'appairage affiché sur l'ordinateur", // lang: fr-ok
  "shell.sessions.channelPasskey": "une clé d'accès", // lang: fr-ok
  "shell.sessions.channelOwner": "la clé du propriétaire", // lang: fr-ok
  "shell.sessions.channelRenewed": "renouvelée à la fin des autres sessions", // lang: fr-ok
  "shell.sessions.signOutOthersQuestionOne":
    "Vous déconnecter de votre autre session ? Ce navigateur devra se reconnecter à son prochain clic ; celui-ci reste connecté.", // lang: fr-ok
  "shell.sessions.signOutOthersQuestionMany":
    "Vous déconnecter de vos autres sessions ? Chacun de ces navigateurs devra se reconnecter à son prochain clic ; celui-ci reste connecté.", // lang: fr-ok
  "shell.sessions.signOutOthersConfirm": "Se déconnecter des autres sessions", // lang: fr-ok
  "shell.sessions.signOutOthers":
    "Se déconnecter de toutes les autres sessions", // lang: fr-ok
  "shell.sessions.intro":
    "Les navigateurs où vous êtes connecté. Une session dure huit heures au plus ; y mettre fin déconnecte ce navigateur à son prochain clic.", // lang: fr-ok
  "shell.sessions.yours": "Vos sessions", // lang: fr-ok
  "shell.sessions.notListed":
    "Ce navigateur s'est connecté avant que les sessions soient listées : il n'apparaît donc pas ici. Sa session prend fin d'elle-même sous huit heures ; se déconnecter des autres sessions le laisse connecté.", // lang: fr-ok
  "shell.notifications.title": "Notifications",
  "shell.notifications.intro":
    "Prévenir cet appareil quand quelque chose attend votre décision. Une notification nomme un type et un lieu, jamais le contenu, et ne décide rien : elle ouvre la console.", // lang: fr-ok
  "shell.notifications.homeScreen":
    "Sur un iPhone, ajoutez d'abord cette page à l'écran d'accueil (Partager, puis Sur l'écran d'accueil), puis ouvrez-la de là.", // lang: fr-ok
  "shell.notifications.unsupported": "Ce navigateur ne peut pas recevoir de notifications.", // lang: fr-ok
  "shell.notifications.devices": "Vos appareils", // lang: fr-ok
  "shell.notifications.thisDevice": "cet appareil", // lang: fr-ok
  "shell.notifications.lastSent": "dernier envoi", // lang: fr-ok
  "shell.notifications.test": "Envoyer un essai", // lang: fr-ok
  "shell.notifications.remove": "Retirer", // lang: fr-ok
  "shell.notifications.turnOn": "Activer les notifications sur cet appareil", // lang: fr-ok
  "shell.notifications.denied": "Le navigateur a refusé l'autorisation. Autorisez les notifications pour ce site dans ses réglages, puis réessayez.", // lang: fr-ok
  "shell.notifications.failed": "Les notifications n'ont pas pu être activées.", // lang: fr-ok
  "shell.notifications.read": "vos appareils", // lang: fr-ok
  "shell.noticeChannels.title": "Où l'on me prévient", // lang: fr-ok
  "shell.noticeChannels.intro":
    "Quand quelque chose vous attend, la plateforme essaie ces canaux dans cet ordre et s'arrête au premier qui le prend. Un avis nomme un type et un lieu, jamais le contenu, et ne décide rien : il ouvre la console. Sans canal, vous n'êtes prévenu que dans la console.", // lang: fr-ok
  "shell.noticeChannels.default": "C'est l'ordre par défaut de la plateforme. Changez-le et il devient le vôtre.", // lang: fr-ok
  "shell.noticeChannels.none": "Aucun canal : vous n'êtes prévenu que dans la console.", // lang: fr-ok
  "shell.noticeChannels.web_push": "Web Push (vos appareils)", // lang: fr-ok
  "shell.noticeChannels.notOffered": "Votre organisation ne propose encore aucun canal : vous n'êtes prévenu que dans la console. Un administrateur les règle dans Administration, Notifications.", // lang: fr-ok
  "shell.noticeChannels.linkAccount": "Liez votre compte pour être joint ici", // lang: fr-ok
  "shell.noticeChannels.noDevice": "Activez les notifications sur un appareil pour être joint ici", // lang: fr-ok
  "shell.noticeChannels.up": "Monter", // lang: fr-ok
  "shell.noticeChannels.down": "Descendre", // lang: fr-ok
  "shell.noticeChannels.remove": "Retirer", // lang: fr-ok
  "shell.noticeChannels.add": "Ajouter {channel}", // lang: fr-ok
  "shell.noticeChannels.failed": "L'ordre n'a pas pu être enregistré.", // lang: fr-ok
  "shell.noticeChannels.read": "vos canaux d'avis", // lang: fr-ok
  "shell.sessions.read": "vos sessions", // lang: fr-ok
  "shell.sessions.commandLine": "Ligne de commande", // lang: fr-ok
  "shell.sessions.editor": "Éditeur", // lang: fr-ok
  "shell.sessions.surfaceCli": "{name} (ligne de commande)", // lang: fr-ok
  "shell.sessions.surfaceEditor": "{name} (éditeur)", // lang: fr-ok
  "shell.sessions.unknownBrowser": "Un navigateur pas encore vu", // lang: fr-ok
  "shell.sessions.signedIn": "connecté le {date} via {channel}", // lang: fr-ok
  "shell.sessions.activeNow": "actif maintenant", // lang: fr-ok
  "shell.sessions.active": "actif {when}", // lang: fr-ok
  "shell.sessions.idleUntil": "déconnecté en cas d'inactivité après le {date}", // lang: fr-ok
  "shell.sessions.ends": "prend fin le {date}", // lang: fr-ok
  "shell.sessions.thisSession": "Cette session", // lang: fr-ok
  "shell.sessions.endQuestion":
    "Mettre fin à cette session ({label}) ? Ce navigateur devra se reconnecter à son prochain clic.", // lang: fr-ok
  "shell.sessions.endConfirm": "Mettre fin à la session", // lang: fr-ok
  "shell.sessions.end": "Terminer", // lang: fr-ok
  "shell.sessions.col.where": "Où", // lang: fr-ok
  "shell.sessions.col.ip": "Adresse", // lang: fr-ok
  "shell.sessions.col.signedIn": "Connexion", // lang: fr-ok
  "shell.sessions.col.active": "Dernière activité", // lang: fr-ok
  "shell.sessions.col.ends": "Fin", // lang: fr-ok
  "shell.sessions.search": "Rechercher une session", // lang: fr-ok
  "shell.sessions.endManyQuestion": "Terminer ces {n} sessions ? Chacun de ces navigateurs devra se reconnecter à son prochain clic.", // lang: fr-ok
  "shell.home.title": "Projets", // lang: fr-ok
  "shell.home.eyebrow": "Organisation {org}", // lang: fr-ok
  "shell.home.description":
    "Chaque projet fait tourner ses propres workflows : une demande arrive, des agents et des personnes la font avancer selon les règles que vous fixez, et chaque étape laisse sa preuve.", // lang: fr-ok
  "shell.home.newProject": "Nouveau projet", // lang: fr-ok
  "shell.home.loading": "Chargement…", // lang: fr-ok
  "shell.home.noProject": "Aucun projet", // lang: fr-ok
  "shell.home.createFirst": "Créer le premier", // lang: fr-ok
  "shell.home.askForAProject":
    "Un administrateur de l'organisation crée les projets, ou laisse chaque membre créer les siens dans les réglages de l'organisation.", // lang: fr-ok
  "shell.home.emptyBody":
    "Un projet réunit ses workflows, les outils dont ils ont besoin et les personnes qui décident. Le provisionnement fait le reste.", // lang: fr-ok
  "shell.home.ticketsInFlight": "Dossiers en cours", // lang: fr-ok
  "shell.home.spentThisMonth": "Dépensé ce mois-ci", // lang: fr-ok
  "shell.home.activeTickets": "Dossiers actifs", // lang: fr-ok
  "shell.home.ofBudget": "sur {budget}", // lang: fr-ok
  "shell.home.costThisMonth": "Coût ce mois-ci", // lang: fr-ok
  "shell.home.prsFirstPass": "PR acceptées du premier coup", // lang: fr-ok
  "shell.home.project": "Projet", // lang: fr-ok
  "shell.home.status": "État", // lang: fr-ok
  "shell.home.updated": "Mis à jour", // lang: fr-ok
  "shell.home.created": "Créé", // lang: fr-ok
  "shell.home.showArchived": "Afficher les archivés ({n})", // lang: fr-ok
  "shell.home.search": "Nom, identifiant, workflow ou politique", // lang: fr-ok
  "shell.home.suspendQuestion":
    "Suspendre {n} projet(s) : {names} ? Les exécutions en cours se terminent ; aucune nouvelle ne démarre, et rien n'est supprimé.", // lang: fr-ok
  "shell.home.archiveQuestion":
    "Archiver {n} projet(s) : {names} ? Leur travail s'arrête et ils quittent les listes de projets. Ce n'est pas annulable depuis la console.", // lang: fr-ok
  "shell.home.eraseQuestion":
    "Supprimer définitivement {n} projet(s) archivé(s) : {names} ? Leurs dossiers, exécutions, livrables, réglages et secrets disparaissent ; leurs dépenses restent dans celles de l'organisation. C'est irréversible.", // lang: fr-ok
  "shell.home.eraseType": "Tapez {word} pour confirmer", // lang: fr-ok
  "shell.home.eraseWord": "supprimer", // lang: fr-ok
  "shell.inboxPage.project": "Projet", // lang: fr-ok
  "shell.inboxPage.allProjects": "Tous les projets", // lang: fr-ok
  "shell.activityPage.title": "Activité", // lang: fr-ok
  "shell.activityPage.eyebrow": "Ce qui tourne", // lang: fr-ok
  "shell.activityPage.description":
    "Les exécutions, sessions d'agents et tours de conversation en cours, puis ceux terminés dans la dernière heure, avec ce que chacun a dépensé jusqu'ici. Une exécution peut être arrêtée ici, avec un motif.", // lang: fr-ok
  "shell.scope.label": "Périmètre", // lang: fr-ok
  "shell.scope.wholeOrg": "Toute l'organisation", // lang: fr-ok
  "shell.activityPage.reading": "Lecture de ce qui tourne…", // lang: fr-ok
  "shell.login.title": "Connexion", // lang: fr-ok
  "shell.login.subtitle": "Connectez-vous à l'espace de votre organisation.", // lang: fr-ok
  "shell.login.tagline":
    "Un dossier entre, une mise en production maîtrisée en sort.", // lang: fr-ok
  "shell.login.demo": "Mode démo : la session est simulée, rien à faire ici.", // lang: fr-ok
  "shell.login.organization": "Organisation", // lang: fr-ok
  "shell.login.organizationPlaceholder": "ex. acme", // lang: fr-ok
  "shell.login.organizationHint": "Identifiant fourni par votre administrateur.", // lang: fr-ok
  "shell.login.sso":
    "Authentification unique (SSO) auprès du fournisseur d'identité de votre organisation.", // lang: fr-ok
  "shell.login.continue": "Continuer", // lang: fr-ok
  "shell.login.withIdp": "Continuer avec le fournisseur d'identité", // lang: fr-ok
  "shell.login.devTitle": "Connexion de développement : ce banc n'a pas d'IdP", // lang: fr-ok
  "shell.login.devEmail": "Adresse e-mail de développement", // lang: fr-ok
  "shell.login.enter": "Entrer", // lang: fr-ok
  "shell.device.kindCli": "la ligne de commande", // lang: fr-ok
  "shell.device.kindEditor": "un éditeur", // lang: fr-ok
  "shell.device.kindBrowser": "un navigateur", // lang: fr-ok
  "shell.device.kindRunner": "un runner personnel", // lang: fr-ok
  "shell.device.titleRunner": "Enrôler un runner personnel", // lang: fr-ok
  "shell.device.runnerLead":
    "Une machine demande à devenir votre runner personnel : il exécutera vos exécutions avec votre propre abonnement. Ne l'approuvez que si l'empreinte ci-dessous est exactement celle que cette machine a affichée.", // lang: fr-ok
  "shell.device.approvedRunner":
    "Approuvé. La machine s'enrôle comme votre runner personnel, puis sa connexion prend fin. Révoquez-le quand vous voulez depuis Mon runner.", // lang: fr-ok
  "shell.device.refusedRunner": "Refusé. La machine n'est pas enrôlée.", // lang: fr-ok
  "shell.device.fingerprint": "Empreinte de la machine", // lang: fr-ok
  "shell.device.title": "Connecter un outil de développement", // lang: fr-ok
  "shell.device.lead":
    "N'approuvez qu'un code qu'un de vos outils vous affiche en ce moment.", // lang: fr-ok
  "shell.device.unknownCode":
    "Ce code est inconnu, expiré ou déjà utilisé. Demandez-en un nouveau à l'outil.", // lang: fr-ok
  "shell.device.code": "Code", // lang: fr-ok
  "shell.device.continue": "Continuer", // lang: fr-ok
  "shell.device.approved":
    "Approuvé. Vous pouvez revenir à l'outil : il est connecté en votre nom. Mettez-y fin quand vous voulez depuis Mon compte.", // lang: fr-ok
  "shell.device.refused": "Refusé. L'outil n'est pas connecté.", // lang: fr-ok
  "shell.device.read": "cette demande de connexion", // lang: fr-ok
  "shell.device.asking": "Demandeur", // lang: fr-ok
  "shell.device.aTool": "Un outil", // lang: fr-ok
  "shell.device.validUntil": "Code valable jusqu'au", // lang: fr-ok
  "shell.device.approve": "Approuver", // lang: fr-ok
  "shell.device.refuse": "Refuser", // lang: fr-ok
  "shell.infoTip.about": "À propos : {title}", // lang: fr-ok
  "shell.fieldHelp.whereToFind": "Où le trouver", // lang: fr-ok
  "shell.accountPage.profile": "Profil", // lang: fr-ok
  "shell.accountPage.tokens": "Jetons d'accès", // lang: fr-ok
  "shell.standingAcceptance.title": "Accepter à l'avance", // lang: fr-ok
  "shell.standingAcceptance.info": "Un accord donné une fois, qui accepte pour vous les travaux qu'on vous proposera. Vous seul le donnez, et vous y mettez fin tout de suite.", // lang: fr-ok
  "shell.standingAcceptance.lead": "Seulement pour les travaux ouverts par une personne du projet. Ce qui vient d'un outil de suivi, d'un déclencheur, d'un horaire ou d'un constat vous attend toujours.", // lang: fr-ok
  "shell.standingAcceptance.lends": "Il prête le compte d'IA que vous avez connecté, pour ce que vous ou un mainteneur avez ouvert. Il ne prête jamais vos droits ni votre ordinateur : pour cela, acceptez le travail sur sa page.", // lang: fr-ok
  "shell.standingAcceptance.where": "Où", // lang: fr-ok
  "shell.standingAcceptance.everywhere": "Tous les projets dont je suis mainteneur", // lang: fr-ok
  "shell.standingAcceptance.whose": "Ouverts par", // lang: fr-ok
  "shell.standingAcceptance.mine": "moi", // lang: fr-ok
  "shell.standingAcceptance.maintainers": "moi ou un mainteneur du projet", // lang: fr-ok
  "shell.standingAcceptance.members": "n'importe quel membre du projet", // lang: fr-ok
  "shell.standingAcceptance.narrowed": "{project} admet moins : {admits}.", // lang: fr-ok
  "shell.standingAcceptance.admits.none": "aucun", // lang: fr-ok
  "shell.standingAcceptance.admits.mine": "seulement ce que vous avez ouvert", // lang: fr-ok
  "shell.standingAcceptance.admits.maintainers": "ce qu'un mainteneur a ouvert", // lang: fr-ok
  "shell.standingAcceptance.admits.members": "ce que n'importe quel membre a ouvert", // lang: fr-ok
  "shell.standingAcceptance.max": "Travaux ouverts au plus", // lang: fr-ok
  "shell.standingAcceptance.maxHint": "Au-delà, une proposition vous attend.", // lang: fr-ok
  "shell.standingAcceptance.days": "Pendant combien de jours", // lang: fr-ok
  "shell.standingAcceptance.daysHint": "90 au plus.", // lang: fr-ok
  "shell.standingAcceptance.wrong": "Un nombre entier, de 1 à {ceiling}.", // lang: fr-ok
  "shell.standingAcceptance.give": "J'accepte à l'avance", // lang: fr-ok
  "shell.standingAcceptance.given": "Accord donné.", // lang: fr-ok
  "shell.standingAcceptance.until": "jusqu'au {when}", // lang: fr-ok
  "shell.standingAcceptance.upTo": "{max} ouverts au plus", // lang: fr-ok
  "shell.standingAcceptance.expired": "terminé le {when}", // lang: fr-ok
  "shell.standingAcceptance.notMaintainer": "arrêté : vous n'êtes plus mainteneur", // lang: fr-ok
  "shell.standingAcceptance.end": "Y mettre fin", // lang: fr-ok
  "shell.standingAcceptance.endQuestion": "Mettre fin à cet accord ? Ce qu'il a accepté reste à vous.", // lang: fr-ok
  "shell.standingAcceptance.endConfirm": "Y mettre fin maintenant", // lang: fr-ok
  "shell.standingAcceptance.open": "Travaux ouverts acceptés de cette façon : {count}", // lang: fr-ok
  "shell.accountPage.connectorSecrets": "Secrets de connecteur", // lang: fr-ok
  "shell.accountPage.linkedAccounts": "Comptes liés", // lang: fr-ok
  "shell.lentSubscription.title": "Mes comptes IA", // lang: fr-ok
  "shell.lentSubscription.intro":
    "Connectez votre abonnement Claude : la plateforme l'utilise pour vos propres exécutions, sur ses exécuteurs, et pour celles de personne d'autre. Il répond aussi dans Ask si vous le demandez ci-dessous. Ces exécutions appellent Claude directement : la plateforme n'y masque ni les secrets ni les données personnelles. Elle en compte les tokens, pas l'argent. Le jeton est scellé et ne s'affiche plus jamais ; vous pouvez le retirer ici.", // lang: fr-ok
  "shell.lentSubscription.closed":
    "Les abonnements personnels sont désactivés sur ce déploiement : le jeton est toujours scellé et aucune exécution ne démarre dessus. Vous pouvez le retirer.", // lang: fr-ok
  "shell.lentSubscription.lentSince": "Connecté depuis le {when}", // lang: fr-ok
  "shell.lentSubscription.notLent": "Non connecté", // lang: fr-ok
  "shell.lentSubscription.tokenFor": "Jeton de votre abonnement {subscription}", // lang: fr-ok
  "shell.lentSubscription.tokenHelp": "Lancez `claude setup-token` sur votre machine et collez ce qu'il affiche.", // lang: fr-ok
  "shell.lentSubscription.lend": "Connecter", // lang: fr-ok
  "shell.lentSubscription.replace": "Remplacer", // lang: fr-ok
  "shell.lentSubscription.withdraw": "Retirer", // lang: fr-ok
  "shell.lentSubscription.sealed": "Scellé. Il ne s'affiche plus.", // lang: fr-ok
  "shell.lentSubscription.withdrawQuestion":
    "Retirer votre abonnement {subscription} ? Plus aucune de vos exécutions ne démarrera dessus.", // lang: fr-ok
  "shell.aiAccounts.serves.legend": "L'utiliser pour", // lang: fr-ok
  "shell.aiAccounts.serves.personal": "Mon espace seulement", // lang: fr-ok
  "shell.aiAccounts.serves.projects": "Mon espace et les projets que je choisis", // lang: fr-ok
  "shell.aiAccounts.serves.all": "Toutes mes exécutions", // lang: fr-ok
  "shell.aiAccounts.serves.mine":
    "Une exécution est la vôtre dans Mon espace et, dans un projet, quand vous êtes responsable de sa tâche.", // lang: fr-ok
  "shell.aiAccounts.projectsOff":
    "Votre organisation n'autorise pas les comptes IA personnels dans les projets. Un administrateur le change dans Administration, Comptes IA personnels.", // lang: fr-ok
  "shell.aiAccounts.projects": "Projets", // lang: fr-ok
  "shell.aiAccounts.masked":
    "Non utilisé dans {projects} : les secrets ou les données personnelles y sont masqués par la passerelle de l'organisation, que votre compte n'emprunte pas.", // lang: fr-ok
  "shell.aiAccounts.ask.label": "Répondre aussi à mes questions dans Ask", // lang: fr-ok
  "shell.aiAccounts.ask.help":
    "Pour les discussions dont le modèle est un modèle {subscription}, dans Mon espace et là où votre choix ci-dessus lui permet de servir. La plateforme masque ce que votre organisation masque avant tout envoi, et une réponse met quelques secondes de plus à commencer. Les autres discussions, et un message avec une image, utilisent les modèles de votre organisation.", // lang: fr-ok
  "shell.aiAccounts.check.do": "Vérifier", // lang: fr-ok
  "shell.aiAccounts.check.helpLabel": "Comment se fait le test", // lang: fr-ok
  "shell.aiAccounts.check.help":
    "Envoie un court message à {subscription} : cela use une très petite part de votre forfait et peut ouvrir votre plage de cinq heures.", // lang: fr-ok
  "shell.aiAccounts.check.running": "Vérification : un mot est demandé à {subscription}. Cela peut prendre une minute.", // lang: fr-ok
  "shell.aiAccounts.check.ok": "Il fonctionne : {subscription} a répondu le {when}.", // lang: fr-ok
  "shell.aiAccounts.check.failed":
    "La vérification n'a pas abouti et ne dit rien de votre jeton. Réessayez.", // lang: fr-ok
  "shell.aiAccounts.usage.title":
    "Remplissage de votre forfait", // lang: fr-ok
  "shell.aiAccounts.usage.window.five_hour":
    "Fenêtre de cinq heures", // lang: fr-ok
  "shell.aiAccounts.usage.window.seven_day":
    "Semaine, tous modèles", // lang: fr-ok
  "shell.aiAccounts.usage.window.seven_day_opus":
    "Semaine, Opus", // lang: fr-ok
  "shell.aiAccounts.usage.window.seven_day_sonnet":
    "Semaine, Sonnet", // lang: fr-ok
  "shell.aiAccounts.usage.used":
    "{used} utilisés, remise à zéro le {when}", // lang: fr-ok
  "shell.aiAccounts.usage.measured":
    "Indiqué par {subscription} le {when}, votre propre usage ailleurs compris.", // lang: fr-ok
  "shell.aiAccounts.usage.unknown":
    "Pas encore connu : {subscription} l'indique en répondant à une vérification ou à une exécution.", // lang: fr-ok
  "shell.aiAccounts.usage.reserved":
    "Votre réserve est atteinte : vos prochaines exécutions et réponses passent par le modèle de l'organisation jusqu'au {when}.", // lang: fr-ok
  "shell.aiAccounts.usage.spent":
    "Vos exécutions ici sur les {days} derniers jours : {runs}, et réponses dans Ask : {answers}. Tokens : {in} en entrée, dont {cached} depuis le cache, {out} en sortie.", // lang: fr-ok
  "shell.aiAccounts.usage.plan":
    "{subscription} n'indique pas le type de votre forfait (Pro, Max, Ultra) à ce genre de jeton.", // lang: fr-ok
  "shell.aiAccounts.reserve.label":
    "À garder pour moi", // lang: fr-ok
  "shell.aiAccounts.reserve.none":
    "Rien : mes exécutions peuvent tout utiliser", // lang: fr-ok
  "shell.aiAccounts.reserve.part":
    "{kept} : mes exécutions s'arrêtent à {limit}", // lang: fr-ok
  "shell.aiAccounts.reserve.help":
    "Au-delà, vos prochaines exécutions et réponses passent par le modèle de l'organisation jusqu'à la remise à zéro de la fenêtre du forfait. Une exécution déjà lancée continue.", // lang: fr-ok
  "shell.aiAccounts.onStop.label": "Quand il ne répond plus (limite atteinte, jeton expiré)", // lang: fr-ok
  "shell.aiAccounts.onStop.ask": "Arrêter et me demander", // lang: fr-ok
  "shell.aiAccounts.onStop.organisation": "Continuer sur le modèle de l'organisation", // lang: fr-ok
  "shell.aiAccounts.stopped.limit": "Il a atteint sa limite d'utilisation le {when}.", // lang: fr-ok
  "shell.aiAccounts.stopped.signedOut":
    "Claude a refusé le jeton le {when} : relancez `claude setup-token` et remplacez-le.", // lang: fr-ok
  "shell.aiAccounts.save": "Enregistrer le choix", // lang: fr-ok
  "shell.aiAccounts.saved":
    "Enregistré. Cela s'applique aux exécutions et aux réponses qui démarrent à partir de maintenant.", // lang: fr-ok
  "shell.accountPage.roles": "Rôles", // lang: fr-ok
  "shell.accountPage.preferences": "Préférences", // lang: fr-ok
  "shell.accountPage.title": "Mon compte", // lang: fr-ok
  "shell.accountPage.description":
    "Qui vous êtes ici, où vous êtes connecté, les jetons que vous détenez et l'apparence de la console pour vous.", // lang: fr-ok
  "shell.accountPage.sectionsLabel": "Sections du compte", // lang: fr-ok
  "shell.accountPage.viewProfile": "Voir mon profil", // lang: fr-ok
  "shell.accountPage.fullName": "Nom complet", // lang: fr-ok
  "shell.accountPage.organisations": "Organisations", // lang: fr-ok
  "shell.accountPage.lastSignIn": "Dernière connexion", // lang: fr-ok
  "shell.accountPage.fromIdp":
    "Votre nom, votre adresse, votre fonction et votre service viennent de votre fournisseur d'identité : ils sont actualisés à chaque connexion. Votre photo est celle que vous téléversez ici.", // lang: fr-ok
  "shell.accountPage.rolesIn": "Vos rôles dans {org}", // lang: fr-ok
  "shell.accountPage.yourRoles": "Vos rôles", // lang: fr-ok
  "shell.accountPage.theme": "Thème", // lang: fr-ok
  "shell.accountPage.keptHere":
    "Conservé dans ce navigateur : un autre navigateur garde le sien.", // lang: fr-ok
  "shell.knowledgeBase.back": "Connaissances", // lang: fr-ok
  "shell.connectedAccounts.title": "Comptes connectés", // lang: fr-ok
  "shell.costs.thisMonth": "Ce mois-ci", // lang: fr-ok
  "shell.costs.last30": "30 derniers jours", // lang: fr-ok
  "shell.costs.last90": "90 derniers jours", // lang: fr-ok
  "shell.costs.title": "Dépenses", // lang: fr-ok
  "shell.costs.eyebrow": "Où va l'argent", // lang: fr-ok
  "shell.costs.description":
    "Lu dans le registre des coûts, qu'alimentent les dépenses de la passerelle. Affiché en {currency}, la devise de l'organisation ; le CSV de chaque ventilation porte les montants en USD et en EUR tels que mesurés (et la colonne convertie quand la devise est déclarée).", // lang: fr-ok
  "shell.costs.period": "Période", // lang: fr-ok
  "shell.costs.measure": "Mesure", // lang: fr-ok
  "shell.costs.cost": "Coût", // lang: fr-ok
  "shell.costs.tokens": "Jetons", // lang: fr-ok
  "shell.costs.overTime": "Dépenses dans le temps", // lang: fr-ok
  "shell.costs.readSpend": "les dépenses", // lang: fr-ok
  "shell.costs.noSpend": "Aucune dépense enregistrée sur cette période.", // lang: fr-ok
  "shell.costs.total": "Total : {amount}", // lang: fr-ok
  "shell.costs.topAgents": "Agents les plus coûteux", // lang: fr-ok
  "shell.costs.topWorkflows": "Workflows les plus coûteux", // lang: fr-ok
  "shell.costs.topWorkItems": "Dossiers les plus coûteux", // lang: fr-ok
  "shell.costs.topRuns": "Exécutions les plus coûteuses", // lang: fr-ok
  "shell.costs.topAssistants": "Assistants les plus coûteux", // lang: fr-ok
  "shell.costs.topPeople": "Par personne", // lang: fr-ok
  "shell.costs.topCodeSessions": "Par session de code", // lang: fr-ok
  "shell.costs.projects": "Projets", // lang: fr-ok
  "shell.costs.byModel": "Par modèle", // lang: fr-ok
  "shell.costs.byTool": "Par outil", // lang: fr-ok
  "shell.costs.distillations": "Distillations de connaissances", // lang: fr-ok
  "shell.costs.periodTokens":
    "{input} jetons en entrée, dont {cached} en cache et {cacheWrite} écrits en cache · {output} jetons en sortie", // lang: fr-ok
  "shell.costs.reading": "Lecture des dépenses…", // lang: fr-ok
  "shell.memories.creationRefused": "Création refusée", // lang: fr-ok
  "shell.memories.title": "Mémoires", // lang: fr-ok
  "shell.memories.eyebrow": "Ce que les agents apprennent", // lang: fr-ok
  "shell.memories.description":
    "Des faits appris du travail, partagés entre projets. Un agent lie celles qu'il lit, dans l'ordre, et au plus une où il écrit ; ce qu'il y écrit est une proposition qu'un administrateur accepte. Les mémoires propres à un projet sont dans le projet.", // lang: fr-ok
  "shell.memories.orgMemories": "Mémoires de l'organisation", // lang: fr-ok
  "shell.memories.newMemory": "Nouvelle mémoire", // lang: fr-ok
  "shell.memories.reading": "Lecture des mémoires…", // lang: fr-ok
  "shell.memories.none": "Aucune mémoire d'organisation pour l'instant", // lang: fr-ok
  "shell.memories.noneAdmin":
    "Créez-en une : les agents la lient ensuite, et les projets à sa portée la lisent.", // lang: fr-ok
  "shell.memories.noneOther": "Un administrateur de l'organisation les crée.", // lang: fr-ok
  "shell.memories.memory": "Mémoire", // lang: fr-ok
  "shell.memories.reach": "Portée", // lang: fr-ok
  "shell.memories.status": "Statut", // lang: fr-ok
  "shell.memories.usedBy": "Utilisée par", // lang: fr-ok
  "shell.memories.noAgent": "aucun agent", // lang: fr-ok
  "shell.memories.newOrgMemory": "Nouvelle mémoire d'organisation", // lang: fr-ok
  "shell.memories.slug": "Identifiant", // lang: fr-ok
  "shell.memories.name": "Nom", // lang: fr-ok
  "shell.memories.namePlaceholder": "Leçons de sécurité", // lang: fr-ok
  "shell.memories.descriptionLabel": "Description", // lang: fr-ok
  "shell.memories.everyProject": "Tous les projets", // lang: fr-ok
  "shell.memories.someProjects": "Certains projets", // lang: fr-ok
  "shell.memories.projectsReading": "Projets qui la lisent", // lang: fr-ok
  "shell.memories.create": "Créer", // lang: fr-ok
  "shell.memories.created": "Créée", // lang: fr-ok
  "shell.memories.search": "Nom, identifiant, projet ou agent", // lang: fr-ok
  "shell.memories.allMemories": "Toutes les mémoires", // lang: fr-ok
  "shell.memories.createDescription":
    "Une mémoire que chaque projet de sa portée peut lire. Ce que les agents y écrivent attend un administrateur.", // lang: fr-ok
  "shell.memories.adminOnly": "Seul un administrateur de l'organisation crée une mémoire d'organisation.", // lang: fr-ok
  "shell.memories.archiveQuestion":
    "Archiver {n} mémoire(s) : {names} ? Les agents cessent de les lire et rien n'y est plus écrit ; elles peuvent être restaurées.", // lang: fr-ok
  "shell.memories.projectMemories": "Mémoires des projets", // lang: fr-ok
  "shell.memories.noProject": "Aucun projet lisible", // lang: fr-ok
  "shell.memories.noProjectHint": "Ce que les agents apprennent dans un projet est gardé dans la mémoire de ce projet.", // lang: fr-ok
  "shell.memories.project": "Projet", // lang: fr-ok
  "shell.memories.health": "Mémoire", // lang: fr-ok
  "shell.memories.healthOk": "répond", // lang: fr-ok
  "shell.memories.healthFailing": "ne répond pas", // lang: fr-ok
  "shell.memories.healthOff": "désactivée", // lang: fr-ok
  "shell.memories.pending": "À examiner", // lang: fr-ok
  "shell.memories.fedRuns": "Runs nourris ({weeks} sem.)", // lang: fr-ok
  "shell.memories.lastFed": "Dernier apport", // lang: fr-ok
  "shell.memories.failing": // lang: fr-ok
    "La mémoire de {projects} ne répond pas : les runs ne reçoivent aucune mémoire et ce qu'ils apprennent n'est pas enregistré. Survolez l'état pour voir l'erreur.", // lang: fr-ok
  "shell.memories.learningStopped": "La mémoire est en échec", // lang: fr-ok
  "shell.memories.learningStoppedHint":
    "La dernière écriture en mémoire des runs de ces projets, ou leur dernière lecture, a échoué : ce que les agents apprennent est perdu, ou les runs démarrent sans, tant que cela ne marche pas.", // lang: fr-ok
  "shell.memories.readsFailing": "les runs ne reçoivent aucune mémoire : leur dernière lecture a échoué", // lang: fr-ok
  "shell.memories.learningStoppedSince": "échec {when} ; dernier succès {last}", // lang: fr-ok
  "shell.memories.never": "jamais", // lang: fr-ok
  "shell.memory.decisionRefused": "décision refusée", // lang: fr-ok
  "shell.memory.changeRefused": "changement refusé", // lang: fr-ok
  "shell.memory.eyebrow": "Mémoire d'organisation", // lang: fr-ok
  "shell.memory.archived": " · archivée", // lang: fr-ok
  "shell.memory.search": "Rechercher", // lang: fr-ok
  "shell.memory.searchLabel": "Rechercher dans cette mémoire", // lang: fr-ok
  "shell.memory.searchPlaceholder": "TLS, incident, règle…", // lang: fr-ok
  "shell.memory.validFrom": "Valable depuis le {date}", // lang: fr-ok
  "shell.memory.read": "la mémoire", // lang: fr-ok
  "shell.memory.noFact": "Aucun fait pour « {query} »", // lang: fr-ok
  "shell.memory.proposed": "Proposé par les agents", // lang: fr-ok
  "shell.memory.adminDecides":
    "Un administrateur de l'organisation décide de ce que les agents proposent à cette mémoire.", // lang: fr-ok
  "shell.memory.proposedBy": "Proposé par l'exécution {run}", // lang: fr-ok
  "shell.memory.accept": "Accepter", // lang: fr-ok
  "shell.memory.reject": "Rejeter", // lang: fr-ok
  "shell.memory.readProposals": "les propositions", // lang: fr-ok
  "shell.memory.nothingWaits": "Rien n'attend de décision", // lang: fr-ok
  "shell.memory.reachAndUse": "Portée et usage", // lang: fr-ok
  "shell.memory.readByBefore": "Lue par les exécutions de", // lang: fr-ok
  "shell.memory.saveReach": "Enregistrer la portée", // lang: fr-ok
  "shell.memory.restore": "Restaurer", // lang: fr-ok
  "shell.memory.archive": "Archiver", // lang: fr-ok
  "shell.memory.noAgentBinds": "Aucun agent ne la lie pour l'instant.", // lang: fr-ok
  "shell.knowledge.filterAll": "Toutes", // lang: fr-ok
  "shell.knowledge.filterOrg": "Toute l'organisation", // lang: fr-ok
  "shell.knowledge.filterProject": "Projet", // lang: fr-ok
  "shell.knowledge.filterGroup": "Groupe", // lang: fr-ok
  "shell.knowledge.creationRefused": "Création refusée", // lang: fr-ok
  "shell.knowledge.title": "Connaissances", // lang: fr-ok
  "shell.knowledge.tabs": "Connaissances", // lang: fr-ok
  "shell.knowledge.eyebrow": "Ce que lisent les agents", // lang: fr-ok
  "shell.knowledge.descBefore":
    "Des documents que vous choisissez, convertis en markdown. Les agents les lisent, sans jamais les écrire : montés comme", // lang: fr-ok
  "shell.knowledge.descFiles": "fichiers", // lang: fr-ok
  "shell.knowledge.descMiddle": ", ou recherchés dans un", // lang: fr-ok
  "shell.knowledge.descIndex": "index", // lang: fr-ok
  "shell.knowledge.descAfter": "avec citations.", // lang: fr-ok
  "shell.knowledge.bases": "Bases de connaissances", // lang: fr-ok
  "shell.knowledge.reading": "lecture des bases de connaissances…", // lang: fr-ok
  "shell.knowledge.none": "Aucune base de connaissances pour l'instant", // lang: fr-ok
  "shell.knowledge.noneBody": "Créez-en une, puis téléversez ses documents.", // lang: fr-ok
  "shell.knowledge.filterLabel": "Filtrer par périmètre", // lang: fr-ok
  "shell.knowledge.noneInScope":
    "Aucune base de connaissances avec ce périmètre.", // lang: fr-ok
  "shell.knowledge.base": "Base", // lang: fr-ok
  "shell.knowledge.usedBy": "Utilisée par", // lang: fr-ok
  "shell.knowledge.servedAs": "Servie comme", // lang: fr-ok
  "shell.knowledge.documents": "Documents", // lang: fr-ok
  "shell.knowledge.create": "Créer une base de connaissances", // lang: fr-ok
  "shell.knowledge.slug": "Identifiant", // lang: fr-ok
  "shell.knowledge.name": "Nom", // lang: fr-ok
  "shell.knowledge.namePlaceholder": "Cadre d'architecture", // lang: fr-ok
  "shell.knowledge.scope": "Périmètre", // lang: fr-ok
  "shell.knowledge.scopeOrg": "Toute l'organisation", // lang: fr-ok
  "shell.knowledge.scopeProjects": "Certains projets", // lang: fr-ok
  "shell.knowledge.scopeGroups":
    "Certains groupes (des personnes seulement, jamais une exécution)", // lang: fr-ok
  "shell.knowledge.projectsServed": "Projets servis", // lang: fr-ok
  "shell.knowledge.idpGroups": "Groupes", // lang: fr-ok
  "shell.knowledge.servedFiles": "Fichiers : montés dans l'espace de travail", // lang: fr-ok
  "shell.knowledge.servedIndex": "Index : recherché, avec citations", // lang: fr-ok
  "shell.knowledge.projectOwn":
    "Pour donner à un projet ses propres connaissances, créez-les depuis la page Connaissances du projet.", // lang: fr-ok
  "shell.knowledge.createButton": "Créer", // lang: fr-ok
  "shell.knowledge.andMore": "et {count} de plus", // lang: fr-ok
  "shell.knowledge.search":
    "Rechercher par nom, identifiant, projet, groupe, auteur", // lang: fr-ok
  "shell.knowledge.sources": "Sources", // lang: fr-ok
  "shell.knowledge.lastSync": "Dernière synchronisation", // lang: fr-ok
  "shell.knowledge.neverSynced": "jamais", // lang: fr-ok
  "shell.knowledge.state": "État", // lang: fr-ok
  "shell.knowledge.stateActive": "En service", // lang: fr-ok
  "shell.knowledge.stateArchived": "Archivée", // lang: fr-ok
  "shell.knowledge.health": "Santé", // lang: fr-ok
  "shell.knowledge.quality": "Qualité de recherche", // lang: fr-ok
  "shell.knowledge.filterAttention": "À traiter ({count})", // lang: fr-ok
  "shell.knowledge.noneToFix": "Aucune base n'est à traiter.", // lang: fr-ok
  "shell.knowledge.created": "Créée", // lang: fr-ok
  "shell.knowledge.updated": "Modifiée", // lang: fr-ok
  "shell.knowledge.syncNow": "Synchroniser", // lang: fr-ok
  "shell.knowledge.archive": "Archiver", // lang: fr-ok
  "shell.knowledge.restore": "Restaurer", // lang: fr-ok
  "shell.knowledge.archiveQuestion":
    "Archiver {n} base(s) de connaissances ({names}) ? Plus aucun agent ni aucune conversation ne les reçoit ; Restaurer les rétablit.", // lang: fr-ok
  "shell.knowledge.bulkDone": "Fait pour {n} base(s) de connaissances.", // lang: fr-ok
  "shell.knowledge.bulkRefused": "{slug} : {reason}", // lang: fr-ok
  "shell.knowledge.createIntro":
    "Une base naît vide : une fois créée, sa page reçoit ses documents et les sources qu'elle synchronise.", // lang: fr-ok
  "shell.knowledge.createIntroExternal":
    "Une base externe ne détient aucun document : une fois créée, sa page montre ce que l'index contient et l'interroge.", // lang: fr-ok
  "shell.knowledge.description": "Présentation", // lang: fr-ok
  "shell.knowledge.slugReserved":
    "« {slug} » est réservé par les adresses de la console : choisissez un autre identifiant.", // lang: fr-ok
  "shell.newProject.stepTemplate": "modèle", // lang: fr-ok
  "shell.newProject.stepProject": "projet", // lang: fr-ok
  "shell.newProject.stepConnectors": "connecteurs", // lang: fr-ok
  "shell.newProject.stepSummary": "récapitulatif", // lang: fr-ok
  "shell.newProject.trackerInternal":
    "Tranibor (les demandes sont déposées ici)", // lang: fr-ok
  "shell.newProject.trackerCustom": "Tracker personnalisé (votre propre outil)", // lang: fr-ok
  "shell.newProject.refused": "refusé", // lang: fr-ok
  "shell.newProject.failedProvisioning":
    "{slug} a été créé, mais le provisionnement a échoué : {message}", // lang: fr-ok
  "shell.newProject.failedTracker":
    "{slug} a été créé, mais la connexion de son outil de suivi a échoué : {message}", // lang: fr-ok
  "shell.newProject.creationRefused": "création refusée : {message}", // lang: fr-ok
  "shell.newProject.waitKind": "Indiquez ce que livre le projet pour continuer", // lang: fr-ok
  "shell.newProject.waitSlug": "Un identifiant est nécessaire pour continuer", // lang: fr-ok
  "shell.newProject.waitSlugInvalid": "L'identifiant n'est pas encore valide", // lang: fr-ok
  "shell.newProject.waitRepoInvalid": "Le dépôt n'est pas encore valide", // lang: fr-ok
  "shell.newProject.waitRepo":
    "Un dépôt est nécessaire, ou choisissez un processus métier à la première étape", // lang: fr-ok
  "shell.newProject.waitTracker":
    "Renseignez les paramètres de l'outil de suivi et enregistrez-les pour continuer", // lang: fr-ok
  "shell.newProject.sumTemplate": "Modèle", // lang: fr-ok
  "shell.newProject.sumNoRepo": "Aucun : pas de dépôt de code", // lang: fr-ok
  "shell.newProject.none": "Aucun", // lang: fr-ok
  "shell.newProject.automatic": "Automatique", // lang: fr-ok
  "shell.newProject.sumIdentifier": "Identifiant", // lang: fr-ok
  "shell.newProject.sumDisplayName": "Nom affiché", // lang: fr-ok
  "shell.newProject.sumRepository": "Dépôt", // lang: fr-ok
  "shell.newProject.sumLanguage": "Langage principal", // lang: fr-ok
  "shell.newProject.sumTracker": "Outil de suivi", // lang: fr-ok
  "shell.newProject.sumGitops": "Dépôt GitOps", // lang: fr-ok
  "shell.newProject.sumSlack": "Canal Slack", // lang: fr-ok
  "shell.newProject.title": "Nouveau projet", // lang: fr-ok
  "shell.newProject.kindQuestion": "Que livre ce projet ?", // lang: fr-ok
  "shell.newProject.kindProcess": "Un processus métier, sans dépôt de code", // lang: fr-ok
  "shell.newProject.kindProcessHint":
    "Arrivées et départs RH, achats, juridique, support : des demandes traitées par des agents et des personnes.", // lang: fr-ok
  "shell.newProject.kindSoftware": "Du logiciel, à partir d'un dépôt de code", // lang: fr-ok
  "shell.newProject.kindSoftwareHint":
    "Des agents planifient, modifient et livrent le code d'un dépôt.", // lang: fr-ok
  "shell.newProject.stackTemplate": "Modèle de pile technique", // lang: fr-ok
  "shell.newProject.noTemplate": "Aucun : je branche mes connecteurs moi-même", // lang: fr-ok
  "shell.newProject.unpublished": " (non publié)", // lang: fr-ok
  "shell.newProject.templateHint":
    "Un modèle installe les étiquettes, le tableau, les webhooks, les espaces de noms et la CI.", // lang: fr-ok
  "shell.newProject.automaticRequest":
    "Automatique : default-request (sans dépôt)", // lang: fr-ok
  "shell.newProject.automaticSimple":
    "Automatique : default-simple (livre du code)", // lang: fr-ok
  "shell.newProject.agentMissing": " (un agent manque)", // lang: fr-ok
  "shell.newProject.workflowHint":
    "Tiré de la bibliothèque de workflows ; il devient celui du projet par défaut. D'autres peuvent être adoptés plus tard.", // lang: fr-ok
  "shell.newProject.slugLabel": "Identifiant (slug)", // lang: fr-ok
  "shell.newProject.slugInvalid":
    "Lettres minuscules, chiffres et tirets uniquement", // lang: fr-ok
  "shell.newProject.slugProcess": "arrivee-salarie", // lang: fr-ok
  "shell.newProject.nameProcess": "Arrivée d'un salarié", // lang: fr-ok
  "shell.newProject.repoInvalid": 
    "Attendu : l'URL complète, comme https://github.com/acme/app ou https://gitlab.com/acme/app", // lang: fr-ok
  "shell.newProject.waitOtherRepos": "Corrigez les autres dépôts pour continuer", // lang: fr-ok
  "shell.newProject.otherRepositories": "Autres dépôts", // lang: fr-ok
  "shell.newProject.otherRepositoriesHint":
    "Facultatif. Un dossier travaille sur un seul dépôt : le principal, sauf s'il en nomme un autre.", // lang: fr-ok
  "shell.newProject.addRepository": "Ajouter un dépôt", // lang: fr-ok
  "shell.newProject.otherRepoName": "Nom du dépôt {n}", // lang: fr-ok
  "shell.newProject.otherRepoUrl": "URL du dépôt {n}", // lang: fr-ok
  "shell.newProject.otherRepoRemove": "Retirer le dépôt {n}", // lang: fr-ok
  "shell.newProject.twiceUrl":
    "Deux dépôts ont la même URL ({url}) : déclarez-la une seule fois.", // lang: fr-ok
  "shell.newProject.trackerLabel":
    "Outil de suivi (d'où viennent les dossiers)", // lang: fr-ok
  "shell.newProject.settingsKept":
    "Paramètres conservés : ils sont écrits avec le projet, ses secrets scellés, jamais réaffichés.", // lang: fr-ok
  "shell.newProject.gitopsLabel": "Dépôt GitOps (environnements)", // lang: fr-ok
  "shell.newProject.slackLabel":
    "Canal Slack pour les notifications (facultatif)", // lang: fr-ok
  "shell.newProject.secretsNote":
    "Les secrets d'un outil de suivi externe sont saisis une fois ci-dessus et scellés ; ceux des autres connecteurs se règlent dans les paramètres du projet.", // lang: fr-ok
  "shell.newProject.otherProcess":
    "D'autres connecteurs (un stockage de documents, un SIRH ou un outil de tickets, des notifications) s'ajoutent dans les paramètres du projet.", // lang: fr-ok
  "shell.newProject.otherSoftware":
    "Les autres connecteurs (SCM, CI, CD, passerelle) se règlent dans les paramètres du projet.", // lang: fr-ok
  "shell.newProject.pickOnGitHub": "Choisir plutôt sur GitHub", // lang: fr-ok
  "shell.newProject.change": "Changer", // lang: fr-ok
  "shell.newProject.changeRepository": "Changer : {label}", // lang: fr-ok
  "shell.newProject.sumScm": "Code source", // lang: fr-ok
  "shell.newProject.scmComes": "GitHub, connecté avec le projet", // lang: fr-ok
  "shell.newProject.scmLater": "À connecter dans les paramètres du projet", // lang: fr-ok
  "shell.newProject.otherWithScm":
    "GitHub est connecté avec le projet ; les autres connecteurs (CI, CD, passerelle) se règlent dans les paramètres du projet.", // lang: fr-ok
  "shell.newProject.retryNote":
    "— une nouvelle tentative reprend à partir de là, ou", // lang: fr-ok
  "shell.newProject.openProject": "ouvrez le projet", // lang: fr-ok
  "shell.newProject.previous": "Précédent", // lang: fr-ok
  "shell.newProject.next": "Suivant", // lang: fr-ok
  "shell.newProject.retry": "Réessayer", // lang: fr-ok
  "shell.newProject.createProvision": "Créer et provisionner", // lang: fr-ok
  "shell.newProject.create": "Créer", // lang: fr-ok
  "shell.common.workflow": "Workflow", // lang: fr-ok
  "shell.common.sessions": "Sessions", // lang: fr-ok
  "shell.common.organisation": "Organisation", // lang: fr-ok
  "shell.sidebar.createAgent": "Créer un agent", // lang: fr-ok
  "shell.nav.providers": "Fournisseurs", // lang: fr-ok
  "shell.nav.dataClasses": "Classes de données", // lang: fr-ok
  "shell.nav.connectors": "Connecteurs", // lang: fr-ok
  "shell.connectors.tabs": "Connecteurs", // lang: fr-ok
  "shell.connectors.installed": "Installés", // lang: fr-ok
  "shell.search.close": "Fermer la recherche", // lang: fr-ok
  "shell.search.title": "Recherche", // lang: fr-ok
  "shell.search.label": "Rechercher ou demander", // lang: fr-ok
  "shell.search.placeholder":
    "Rechercher des projets, tickets, agents, pages… ou poser une question", // lang: fr-ok
  "shell.search.hint":
    "Tapez pour chercher tout ce que vous pouvez ouvrir. Entrée ouvre, Ctrl+Entrée demande à l'assistant.", // lang: fr-ok
  "shell.search.results": "Résultats", // lang: fr-ok
  "shell.search.pages": "Pages", // lang: fr-ok
  "shell.search.ask": "Demander à l'assistant : « {question} »", // lang: fr-ok
  "shell.search.askGroup": "Demander à l'assistant", // lang: fr-ok
  "shell.search.askShortcut": "Ctrl Entrée", // lang: fr-ok
  "shell.search.asking": "Ouverture…", // lang: fr-ok
  "shell.search.askFailed": "La discussion n'a pas pu être ouverte.", // lang: fr-ok
  "shell.search.searching": "Recherche…", // lang: fr-ok
  "shell.search.nothing":
    "Aucun résultat. Vous pouvez toujours demander à l'assistant.", // lang: fr-ok
  "shell.search.failed":
    "La recherche a échoué : les pages ci-dessus restent proposées.", // lang: fr-ok
  "shell.search.more": "D'autres résultats existent : précisez les mots.", // lang: fr-ok
  "shell.search.keysMove": "↑ ↓ pour se déplacer", // lang: fr-ok
  "shell.search.keysOpen": "Entrée pour ouvrir", // lang: fr-ok
  "shell.search.keysAsk": "Ctrl+Entrée pour demander", // lang: fr-ok
  "shell.search.keysClose": "Échap pour fermer", // lang: fr-ok
  "shell.search.kindProject": "Projets", // lang: fr-ok
  "shell.search.kindWorkItem": "Tickets", // lang: fr-ok
  "shell.search.kindArtifact": "Artefacts", // lang: fr-ok
  "shell.search.kindAgent": "Agents", // lang: fr-ok
  "shell.search.kindAssistant": "Assistants", // lang: fr-ok
  "shell.search.kindWorkflow": "Workflows", // lang: fr-ok
  "shell.search.kindSkill": "Compétences", // lang: fr-ok
  "shell.search.kindKnowledgeBase": "Bases de connaissances", // lang: fr-ok
  "shell.search.kindConnector": "Connecteurs et serveurs MCP", // lang: fr-ok
  "shell.search.kindMember": "Membres", // lang: fr-ok
  "shell.myRunners.title": "Mon runner", // lang: fr-ok
  "shell.myRunners.lead": "Vos propres machines, qui exécutent vos runs avec votre propre connexion. Chacune montre ce qu'elle a annoncé ; aucune page ici ne détient un jeton.", // lang: fr-ok
  "shell.myRunners.reading": "vos runners", // lang: fr-ok
  "shell.myRunners.empty": "Vous n'avez pas encore de runner. Enrôlez une machine avec `tranibor-outpost personal enrol`, puis revenez comparer son empreinte.", // lang: fr-ok
  "shell.myRunners.notServed": "Les runners personnels ne sont pas activés sur ce déploiement ; un administrateur les active (`global.outposts.personalRunners` dans le chart).", // lang: fr-ok
  "shell.myRunners.org": "Organisation : {org}", // lang: fr-ok
  "shell.myRunners.owner": "Propriétaire {owner}", // lang: fr-ok
  "shell.myRunners.waiting": "{count} runs attendent qu'une instance interroge", // lang: fr-ok
  "shell.myRunners.waitingOne": "1 run attend qu'une instance interroge", // lang: fr-ok
  "shell.myRunners.pausedBy": "Mis en pause par {who}", // lang: fr-ok
  "shell.myRunners.noInstances": "Aucune machine enrôlée pour l'instant.", // lang: fr-ok
  "shell.myRunners.instances": "Machines (instances)", // lang: fr-ok
  "shell.myRunners.modes": "Modes d'exécution", // lang: fr-ok
  "shell.myRunners.modesNone": "aucun annoncé pour l'instant", // lang: fr-ok
  "shell.myRunners.providers": "Fournisseurs annoncés", // lang: fr-ok
  "shell.myRunners.providersNone": "aucun annoncé", // lang: fr-ok
  "shell.myRunners.lastSeen": "Vue pour la dernière fois", // lang: fr-ok
  "shell.myRunners.running": "{running} en cours sur {capacity}", // lang: fr-ok
  "shell.myRunners.claudeConnected": "Claude connecté", // lang: fr-ok
  "shell.myRunners.claudeNot": "Claude non connecté", // lang: fr-ok
  "shell.myRunners.next": "Étape suivante", // lang: fr-ok
  "shell.myRunners.col.machine": "Machine", // lang: fr-ok
  "shell.myRunners.col.org": "Organisation", // lang: fr-ok
  "shell.myRunners.col.claude": "Claude", // lang: fr-ok
  "shell.myRunners.col.running": "Exécutions", // lang: fr-ok
  "shell.myRunners.search": "Rechercher parmi mes machines", // lang: fr-ok
  "shell.myRunners.nextOn": "Connecter Claude sur {machine}", // lang: fr-ok
  "shell.myRunners.stepLink": "Ouvrir la fenêtre Connect Claude de l'application de bureau", // lang: fr-ok
  "shell.myRunners.stepLinkNote": "Le lien ne transporte rien. Collez dans cette fenêtre le jeton qu'a affiché `claude setup-token`, jamais dans une page.", // lang: fr-ok
  "shell.myRunners.stepCli": "Lancez ceci dans un terminal, puis collez ce qu'a affiché `claude setup-token` quand on vous le demande :", // lang: fr-ok
  "shell.myRunners.stepDocker": "Lancez ceci là où Docker tourne, puis collez ce qu'a affiché `claude setup-token` quand on vous le demande :", // lang: fr-ok
  "shell.run.where": "Où il a tourné", // lang: fr-ok
  "shell.run.whereRunner": "Sur votre runner ({id})", // lang: fr-ok
  "shell.run.wherePlatform": "Sur la plateforme", // lang: fr-ok
  "shell.run.whereUnknown": "Non enregistré pour ce run", // lang: fr-ok
  "shell.run.credential": "Identifiant", // lang: fr-ok
  "shell.run.credentialSubscription": "Votre propre abonnement", // lang: fr-ok
  "shell.run.credentialGateway": "La passerelle de l'organisation", // lang: fr-ok
  "shell.run.signInTitle": "Ce run s'est arrêté : Claude n'est pas connecté sur votre runner", // lang: fr-ok
  "shell.run.signIn": "Il n'a pas été rejoué et n'est pas passé sur la passerelle de l'organisation. Connectez Claude sur votre runner, puis rejouez l'étape.", // lang: fr-ok
  "shell.run.signInLink": "Ouvrir Mon runner", // lang: fr-ok
  "shell.artifacts.title": "Artefacts", // lang: fr-ok
  "shell.artifacts.description":
    "Les artefacts que vous avez conservés, et ceux que d’autres ont partagés avec vous. Un artefact écrit par Ask vit aussi longtemps que sa discussion ; conservé, il reste ici jusqu’à ce que vous l’effaciez.", // lang: fr-ok
  "shell.artifacts.kept": "Artefacts que vous avez conservés", // lang: fr-ok
  "shell.artifacts.read": "vos artefacts", // lang: fr-ok
  "shell.artifacts.search": "Rechercher dans vos artefacts", // lang: fr-ok
  "shell.artifacts.col.title": "Titre", // lang: fr-ok
  "shell.artifacts.col.layout": "Mise en page", // lang: fr-ok
  "shell.artifacts.col.version": "Dernière version", // lang: fr-ok
  "shell.artifacts.col.written": "Dernière écriture", // lang: fr-ok
  "shell.artifacts.col.discussion": "Vient de", // lang: fr-ok
  "shell.artifacts.openDiscussion": "Ouvrir la discussion", // lang: fr-ok
  "shell.artifacts.discussionErased": "Effacée", // lang: fr-ok
  "shell.artifacts.none": "Rien de conservé pour l’instant", // lang: fr-ok
  "shell.artifacts.noneHint":
    "Un artefact écrit par Ask est effacé avec sa discussion. Ouvrez-en un depuis une réponse et choisissez Conserver : il reste ici après l’effacement de la discussion.", // lang: fr-ok
  "shell.artifacts.goToAsk": "Aller à Ask", // lang: fr-ok
  "shell.artifacts.unkeep": "Ne plus conserver", // lang: fr-ok
  "shell.artifacts.unkeepRefused":
    "sa discussion n’existe plus, il ne peut donc pas cesser d’être conservé : effacez-le plutôt", // lang: fr-ok
  "shell.artifacts.unkeepShared": "d’autres le lisent, il reste donc conservé : cessez d’abord de le partager", // lang: fr-ok
  "shell.artifacts.erase": "Effacer", // lang: fr-ok
  "shell.artifacts.eraseQuestion":
    "Effacer {name} ? Toutes ses versions sont effacées, sans retour possible.", // lang: fr-ok
  "shell.artifacts.eraseManyQuestion":
    "Effacer ces {n} artefacts ? Toutes les versions de chacun sont effacées, sans retour possible.", // lang: fr-ok
  "shell.artifacts.eraseConfirm": "Effacer {name}", // lang: fr-ok
  "shell.artifacts.eraseMany": "Effacer {n} artefacts", // lang: fr-ok
  "shell.artifacts.tabs": "À qui sont les artefacts", // lang: fr-ok
  "shell.artifacts.tab.mine": "Les miens", // lang: fr-ok
  "shell.artifacts.tab.shared": "Partagés avec moi", // lang: fr-ok
  "shell.artifacts.tab.automations": "Automatisations", // lang: fr-ok
  "shell.automations.col.when": "Quand", // lang: fr-ok
  "shell.automations.col.next": "Prochaine exécution", // lang: fr-ok
  "shell.automations.col.last": "Dernière exécution", // lang: fr-ok
  "shell.automations.col.attention": "À faire", // lang: fr-ok
  "shell.automations.label": "Vos automatisations", // lang: fr-ok
  "shell.automations.read": "vos automatisations", // lang: fr-ok
  "shell.automations.search": "Rechercher dans vos automatisations", // lang: fr-ok
  "shell.automations.nothing": "Rien", // lang: fr-ok
  "shell.automations.none": "Vous n'avez pas encore d'automatisation.", // lang: fr-ok
  "shell.automations.noneHint": "Une automatisation est un rapport refait selon une planification. Demandez un rapport à Ask, puis planifiez-le depuis la page de l'artefact.", // lang: fr-ok
  "shell.automations.state.off": "Désactivée", // lang: fr-ok
  "shell.automations.state.stopped": "Arrêtée", // lang: fr-ok
  "shell.automations.state.suspended": "Suspendue", // lang: fr-ok
  "shell.automations.last.none": "Pas encore exécutée", // lang: fr-ok
  "shell.automations.last.running": "En cours", // lang: fr-ok
  "shell.automations.last.succeeded": "Réussie", // lang: fr-ok
  "shell.automations.last.failed": "Échouée", // lang: fr-ok
  "shell.automations.attention.suspended": "Un administrateur l'a suspendue. Ouvrez-la pour savoir pourquoi.", // lang: fr-ok
  "shell.automations.attention.stopped": "Elle s'est arrêtée. Ouvrez-la pour savoir pourquoi, puis planifiez-la à nouveau.", // lang: fr-ok
  "shell.automations.attention.agreement_required": "Acceptez ce qu'elle lit pour qu'elle puisse s'exécuter.", // lang: fr-ok
  "shell.automations.attention.last_run_failed": "La dernière exécution a échoué. Ouvrez-la pour savoir pourquoi.", // lang: fr-ok
  "shell.automations.attention.agreement_ends": "Votre accord prend fin le {date}. Renouvelez-le.", // lang: fr-ok
  "shell.automations.attention.to_publish": "Les lecteurs voient encore une version antérieure. Publiez la nouvelle.", // lang: fr-ok
  "shell.artifacts.shared": "Artefacts partagés avec vous", // lang: fr-ok
  "shell.artifacts.sharedRead": "ce qui est partagé avec vous", // lang: fr-ok
  "shell.artifacts.sharedSearch": "Rechercher dans ce qui est partagé avec vous", // lang: fr-ok
  "shell.artifacts.col.owner": "Partagé par", // lang: fr-ok
  "shell.artifacts.col.made": "Produite le", // lang: fr-ok
  "shell.artifacts.col.published": "Publié le", // lang: fr-ok
  "shell.artifacts.sharedNone": "Rien n’est partagé avec vous pour l’instant", // lang: fr-ok
  "shell.artifacts.sharedNoneHint": "Un artefact qu’un collègue partage avec vous, avec l’un de vos groupes, avec l’un de vos projets ou avec toute l’organisation apparaît ici.", // lang: fr-ok
  "shell.artifacts.params.title": "Paramètres", // lang: fr-ok
  "shell.artifacts.params.lead": "Les valeurs que le script lit à chaque exécution. Les changer ne change ni le script ni son empreinte, et n'appelle aucun modèle : la prochaine exécution les prend.", // lang: fr-ok
  "shell.artifacts.params.save": "Enregistrer les valeurs", // lang: fr-ok
  "shell.artifacts.params.saving": "Enregistrement…", // lang: fr-ok
  "shell.artifacts.params.saved": "Enregistré : la prochaine exécution prend ces valeurs. Le script n'a pas changé.", // lang: fr-ok
  "shell.artifacts.params.required": "Obligatoire", // lang: fr-ok
  "shell.artifacts.params.none": "Aucune valeur", // lang: fr-ok
  "shell.artifacts.params.listHint": "Une valeur par ligne, {n} au plus.", // lang: fr-ok
  "shell.artifacts.params.addRow": "Ajouter une ligne", // lang: fr-ok
  "shell.artifacts.params.removeRow": "Retirer la ligne {n}", // lang: fr-ok
  "shell.artifacts.params.rows": "{n} lignes sur {max}", // lang: fr-ok
  "shell.artifacts.params.noRows": "Aucune ligne pour l'instant.", // lang: fr-ok
  "shell.artifacts.params.options": "Choisir une valeur", // lang: fr-ok
  "shell.artifacts.params.optionsUnavailable": "Ses valeurs n'ont pas pu être lues : {reason}. Saisissez la valeur.", // lang: fr-ok
  "shell.artifacts.params.optionsLoading": "Lecture de ses valeurs…", // lang: fr-ok
  "shell.artifacts.params.yes": "Oui", // lang: fr-ok
  "shell.toolOffers.title": "Proposer cet outil", // lang: fr-ok
  "shell.toolOffers.lead": "Proposez la révision courante de cette automatisation à des groupes de votre organisation. Un administrateur lit son script et l'approuve d'abord ; chaque membre qui la prend obtient une automatisation à lui, qui tourne avec ses connecteurs, jamais les vôtres, et vous ne voyez jamais ses exécutions ni ses résultats.", // lang: fr-ok
  "shell.toolOffers.revision": "Révision {n}", // lang: fr-ok
  "shell.toolOffers.groups": "Proposée à {names}", // lang: fr-ok
  "shell.toolOffers.reason": "Motif : {reason}", // lang: fr-ok
  "shell.toolOffers.takenByNobody": "Personne ne l'a encore prise.", // lang: fr-ok
  "shell.toolOffers.takenBy": "Prise par {names}", // lang: fr-ok
  "shell.toolOffers.taker": "{member} (révision {n})", // lang: fr-ok
  "shell.discussTool.title": "Sa discussion", // lang: fr-ok
  "shell.discussTool.lead": "Demandez à l'assistant pourquoi un chiffre vaut ce qu'il vaut, ou de modifier l'outil : une modification faite dans cette discussion est la version suivante de l'outil.", // lang: fr-ok
  "shell.discussTool.leadCopy": "La discussion de votre copie : interrogez l'assistant sur l'outil. Son script est celui de son propriétaire, il n'y est donc pas modifié.", // lang: fr-ok
  "shell.discussTool.open": "Discuter de cet outil", // lang: fr-ok
  "shell.discussTool.gone": "La discussion qui a écrit cet outil a été effacée, ou n'est plus la vôtre. Ouvrez-en une nouvelle : elle s'ouvre avec le script de l'outil, et une modification faite là reste sa version suivante.", // lang: fr-ok
  "shell.discussTool.start": "Ouvrir une nouvelle discussion avec cet outil", // lang: fr-ok
  "shell.toolOffers.withdraw": "Retirer", // lang: fr-ok
  "shell.toolOffers.groupsLabel": "Groupes", // lang: fr-ok
  "shell.toolOffers.descriptionLabel": "Ce qu'elle fait, pour ceux qui la prennent", // lang: fr-ok
  "shell.toolOffers.offer": "Proposer la révision courante", // lang: fr-ok
  "shell.toolOffers.offered": "Proposée : elle attend l'approbation d'un administrateur.", // lang: fr-ok
  "shell.toolOffers.state.pending": "En attente d'approbation", // lang: fr-ok
  "shell.toolOffers.state.approved": "Approuvée", // lang: fr-ok
  "shell.toolOffers.state.refused": "Refusée", // lang: fr-ok
  "shell.toolOffers.state.withdrawn": "Retirée", // lang: fr-ok
  "shell.toolOffers.state.revoked": "Révoquée", // lang: fr-ok
  "shell.toolOffers.takenTitle": "Un outil que vous avez pris", // lang: fr-ok
  "shell.toolOffers.takenLead": "Cette automatisation est l'outil « {title} » de {owner}, révision {n}. Elle tourne en votre nom, avec vos connecteurs ; vous changez ses valeurs et sa planification, jamais son script.", // lang: fr-ok
  "shell.toolOffers.takenRevoked": "Un administrateur a révoqué l'approbation de cet outil : il ne tourne plus.", // lang: fr-ok
  "shell.toolOffers.newer": "La révision {n} de cet outil est proposée (approuvée le {date}).", // lang: fr-ok
  "shell.toolOffers.follow": "Passer à la révision {n}", // lang: fr-ok
  "shell.toolOffers.followed": "Passée à la révision {n} : vos valeurs sont gardées.", // lang: fr-ok
  "shell.toolOffers.followedFix": "Passée à la révision {n}. Son formulaire a changé : {problem}. Ses valeurs proposées tournent jusqu'à ce que vous fixiez les vôtres.", // lang: fr-ok
  "shell.offeredTools.title": "Outils qui vous sont proposés", // lang: fr-ok
  "shell.offeredTools.lead": "Des automatisations que des collègues ont proposées à vos groupes, approuvées par un administrateur. En prendre une crée une automatisation à vous dans Mon espace : elle tourne avec vos connecteurs, sans planification tant que vous n'en fixez pas.", // lang: fr-ok
  "shell.offeredTools.by": "{owner}, révision {n}", // lang: fr-ok
  "shell.offeredTools.take": "La prendre", // lang: fr-ok
  "shell.offeredTools.open": "Ouvrir la vôtre", // lang: fr-ok
  "shell.automation.title": "Automatisation", // lang: fr-ok
  "shell.automation.recipeTitle": "Recette", // lang: fr-ok
  "shell.automation.lead": "Le script qui fabrique cet artefact lit par vos connecteurs et propose ses écritures en un lot que vous confirmez. Lancez-le maintenant, réglez quand il tourne seul, choisissez la révision qui tourne.", // lang: fr-ok
  "shell.automation.recipeLead": "Le script qui fabrique cet artefact. Lancez-le maintenant, réglez quand il tourne seul, choisissez la révision qui tourne.", // lang: fr-ok
  "shell.automation.off": "Les automatisations sont désactivées dans cette organisation : cette recette appelle des connecteurs, elle n'est donc ni lancée ni planifiée tant qu'un administrateur n'active pas les automatisations. Ses révisions, ses exécutions et son dernier lot restent ici.", // lang: fr-ok
  "shell.automation.runNow": "Lancer maintenant", // lang: fr-ok
  "shell.automation.started": "Lancé ({key}) : sa prochaine version apparaît ici quand il finit. Rien n'est écrit avant que vous confirmiez son lot.", // lang: fr-ok
  "shell.automation.startedEarlier": "Lancé ({key}) : ce que cette révision fabrique devient la version la plus récente, et la révision redevient courante.", // lang: fr-ok
  "shell.automation.revision.one": "Version {n}, du {date}", // lang: fr-ok
  "shell.automation.revision.many": "Versions {first} à {last}, depuis le {date}", // lang: fr-ok
  "shell.automation.schedule.title": "Planification", // lang: fr-ok
  "shell.automation.schedule.none": "Il ne tourne que quand vous le lancez.", // lang: fr-ok
  "shell.automation.schedule.next": "{schedule} ; prochaine exécution {when}.", // lang: fr-ok
  "shell.automation.schedule.off": "La planification est arrêtée : {schedule}.", // lang: fr-ok
  "shell.automation.schedule.runs": "Elle exécute la révision de {revision}.", // lang: fr-ok
  "shell.automation.schedule.stopped": "Elle s'est arrêtée d'elle-même : {why}", // lang: fr-ok
  "shell.automation.schedule.skipped": "Sa dernière fenêtre n'a rien lancé : {why}", // lang: fr-ok
  "shell.automation.schedule.revision": "Révision exécutée", // lang: fr-ok
  "shell.automation.schedule.latest": "La révision la plus récente, à chaque fois", // lang: fr-ok
  "shell.automation.schedule.runsLatest": "Elle exécute la révision la plus récente, à chaque fois.", // lang: fr-ok
  "shell.automation.schedule.hintLatest": "Chaque exécution prend la révision la plus récente. Une révision qui lit davantage en votre nom que ce que vous avez accepté demande d'abord votre accord.", // lang: fr-ok
  "shell.automation.schedule.hint": "Une révision plus récente ne tourne sur la planification qu'une fois que vous y déplacez la planification.", // lang: fr-ok
  "shell.automation.schedule.set": "Planifier", // lang: fr-ok
  "shell.automation.schedule.save": "Enregistrer la planification", // lang: fr-ok
  "shell.automation.schedule.remove": "Retirer la planification", // lang: fr-ok
  "shell.automation.schedule.rehearse": "Tester l'exécution planifiée maintenant", // lang: fr-ok
  "shell.automation.schedule.rehearsing": "Lancement du test…", // lang: fr-ok
  "shell.automation.schedule.rehearseHint": "Il exécute la révision de la planification, exactement comme sa prochaine exécution : sous votre accord à ses lectures, pas votre session. La planification reste telle quelle.", // lang: fr-ok
  "shell.automation.schedule.rehearsed": "Test lancé ({key}) : s'il réussit, l'exécution planifiée réussira aussi.", // lang: fr-ok
  "shell.automation.schedule.rehearsalRun": "Ouvrir son exécution", // lang: fr-ok
  "shell.automation.schedule.rehearsalLeft": "La planification est restée telle quelle.", // lang: fr-ok
  "shell.automation.schedule.suspended": "Un administrateur a suspendu cette automatisation le {when} : {why}", // lang: fr-ok
  "shell.automation.schedule.suspendedHint": "{schedule} : rien ne démarre sur cette planification, et seul un administrateur peut la reprendre. Vous pouvez toujours la lancer à la main.", // lang: fr-ok
  "shell.automation.reach.title": "Ce qu'une exécution planifiée atteint ({revision})", // lang: fr-ok
  "shell.automation.reach.operation": "{operation} de {connector}", // lang: fr-ok
  "shell.automation.reach.reaches": "Lu sur planification", // lang: fr-ok
  "shell.automation.reach.proposes": "Proposé", // lang: fr-ok
  "shell.automation.reach.needs_you": "Vous attend", // lang: fr-ok
  "shell.automation.reach.not_offered": "Pas appelé", // lang: fr-ok
  "shell.automation.reach.not_on_schedule": "À la main seulement", // lang: fr-ok
  "shell.automation.offSchedule.revision": "La planification ne peut pas passer à cette révision : une de ses lectures n'est pas faite sur planification. Demandez à un administrateur de l'autoriser.", // lang: fr-ok
  "shell.automation.offSchedule.title": "Sa planification ne peut pas faire ces lectures", // lang: fr-ok
  "shell.automation.offSchedule.forbidden_by_policy": "{operation} de {connector} : la politique de votre organisation l'interdit.", // lang: fr-ok
  "shell.automation.offSchedule.connector_off_schedule": "{operation} de {connector} : un administrateur tient ce connecteur à l'écart des planifications.", // lang: fr-ok
  "shell.automation.offSchedule.next": "Une exécution que vous lancez à la main les fait toujours. Pour la planifier, demandez à un administrateur de les autoriser.", // lang: fr-ok
  "shell.automation.delegation.title": "Au nom de qui lit une exécution planifiée", // lang: fr-ok
  "shell.automation.delegation.inYourName": "{operations} : en votre nom, sous votre accord", // lang: fr-ok
  "shell.automation.delegation.asTheConnector": "{operations} : avec le compte propre du connecteur", // lang: fr-ok
  "shell.automation.delegation.state.none": "Pas d'accord", // lang: fr-ok
  "shell.automation.delegation.state.active": "Accordé", // lang: fr-ok
  "shell.automation.delegation.state.expired": "Expiré", // lang: fr-ok
  "shell.automation.delegation.state.suspended": "Ne tient plus", // lang: fr-ok
  "shell.automation.delegation.state.not_needed": "Inutile", // lang: fr-ok
  "shell.automation.delegation.none": "Une exécution planifiée ne démarre pas tant que vous n'avez pas accepté les lectures qu'elle fait en votre nom.", // lang: fr-ok
  "shell.automation.delegation.until": "Jusqu'au {when}.", // lang: fr-ok
  "shell.automation.delegation.untilProvider": "Jusqu'au {when} : votre fournisseur d'identité met alors fin à la session.", // lang: fr-ok
  "shell.automation.delegation.renew": "Renouveler l'accord", // lang: fr-ok
  "shell.automation.delegation.endsSoon": "Il se termine bientôt : renouvelez-le pour que les exécutions planifiées continuent.", // lang: fr-ok
  "shell.automation.delegation.renewed": "Accord renouvelé. La planification reste telle quelle.", // lang: fr-ok
  "shell.automation.delegation.agree": "Accepter les lectures en mon nom ({reads})", // lang: fr-ok
  "shell.automation.delegation.revoke": "Révoquer l'accord", // lang: fr-ok
  "shell.automation.delegation.agreed": "Accepté auprès du fournisseur d'identité : les exécutions planifiées lisent en votre nom.", // lang: fr-ok
  "shell.automation.delegation.refused": "Rien n'a été accepté.", // lang: fr-ok
  "shell.automation.revisions.title": "Révisions", // lang: fr-ok
  "shell.automation.revisions.current": "Tourne à la main", // lang: fr-ok
  "shell.automation.revisions.scheduled": "Sur la planification", // lang: fr-ok
  "shell.automation.revisions.runThis": "Lancer cette révision", // lang: fr-ok
  "shell.automation.revisions.moveHere": "Déplacer la planification ici", // lang: fr-ok
  "shell.automation.revisions.agreeFirst": "La version {version} lit {reads} en votre nom, ce que votre accord ne couvre pas : acceptez d'abord ses lectures. Ce nouvel accord remplace l'actuel.", // lang: fr-ok
  "shell.automation.revisions.agreeAndMove": "Accepter les lectures de la version {version} et y déplacer la planification", // lang: fr-ok
  "shell.automation.refusal.delegation_required": "Cette révision lit en votre nom et vous n'avez pas accepté ses lectures : acceptez-les plus haut, puis planifiez-la de nouveau.", // lang: fr-ok
  "shell.automation.refusal.agree_to_differs": "Les lectures de cette révision ont changé depuis l'affichage de la page : rechargez-la et acceptez la liste qu'elle montre maintenant.", // lang: fr-ok
  "shell.automation.refusal.nothing_to_delegate": "Cette révision ne lit rien en votre nom : sa planification ne demande aucun accord.", // lang: fr-ok
  "shell.automation.refusal.account_not_connected": "Connectez d'abord votre compte du connecteur que cette révision lit en votre nom.", // lang: fr-ok
  "shell.automation.refusal.no_recipe": "Cet artefact n'a pas été fait par un script : il n'y a rien à relancer.", // lang: fr-ok
  "shell.automation.refusal.revision_not_a_recipe": "Cette version n'a pas été faite par un script : choisissez une révision de sa recette.", // lang: fr-ok
  "shell.automation.refusal.discussion_gone": "La discussion où cet artefact a été fait a été effacée, avec ses fichiers : demandez une nouvelle fabrication à Ask.", // lang: fr-ok
  "shell.automation.refusal.assistant_gone": "L'assistant qui a fait cet artefact n'est plus installé.", // lang: fr-ok
  "shell.automation.refusal.not_in_audience": "Vous ne faites plus partie des personnes qui utilisent l'assistant qui le fait tourner.", // lang: fr-ok
  "shell.automation.refusal.assistant_not_ready": "L'assistant n'est pas prêt : rien de ce qu'il fabrique ne tourne avant qu'il le soit.", // lang: fr-ok
  "shell.automation.refusal.owner_gone": "Son propriétaire ne détient plus cet artefact.", // lang: fr-ok
  "shell.automation.refusal.automations_off": "Votre organisation a désactivé les automatisations : une recette qui appelle des connecteurs n'est ni lancée ni planifiée.", // lang: fr-ok
  "shell.automation.refusal.automation_suspended": "Un administrateur a suspendu cette automatisation : lui seul peut la reprendre. Rechargez la page pour lire pourquoi.", // lang: fr-ok
  "shell.automation.refusal.batch_decided": "Ce lot a déjà été confirmé ou refusé.", // lang: fr-ok
  "shell.automation.refusal.not_scheduled": "Cette automatisation n'est pas planifiée : planifiez-la, puis testez-la.", // lang: fr-ok
  "shell.automation.refusal.not_on_schedule": "Une exécution planifiée ne peut pas faire certaines de ses lectures. À la main, elles se font ; pour la planifier, demandez à un administrateur de les autoriser.", // lang: fr-ok
  "shell.automation.refusal.connect": "Connecter le compte", // lang: fr-ok
  "shell.automation.batch.title": "Son dernier lot d'écritures", // lang: fr-ok
  "shell.automation.batch.state.waiting": "Vous attend", // lang: fr-ok
  "shell.automation.batch.state.confirmed": "Confirmé", // lang: fr-ok
  "shell.automation.batch.state.refused": "Refusé", // lang: fr-ok
  "shell.automation.batch.state.expired": "Expiré", // lang: fr-ok
  "shell.automation.batch.state.void": "Rien de proposé", // lang: fr-ok
  "shell.automation.batch.waiting": "{n} écriture(s) attendent votre confirmation jusqu'au {when}.", // lang: fr-ok
  "shell.automation.batch.lines": "{n} écriture(s).", // lang: fr-ok
  "shell.automation.batch.confirmHint": "Confirmer joue chaque écriture une fois, en votre nom. Il faut une connexion de moins de 15 minutes : si la vôtre est plus ancienne, vous vous reconnectez puis revenez ici.", // lang: fr-ok
  "shell.automation.batch.confirm": "Confirmer le lot", // lang: fr-ok
  "shell.automation.batch.refuse": "Refuser le lot", // lang: fr-ok
  "shell.automation.runs.title": "Ses exécutions", // lang: fr-ok
  "shell.automation.runs.none": "Elle n'a pas encore été exécutée.", // lang: fr-ok
  "shell.automation.runs.started.discussion": "Faite dans sa discussion", // lang: fr-ok
  "shell.automation.runs.started.by_hand": "Lancée à la main", // lang: fr-ok
  "shell.automation.runs.started.schedule": "Lancée par sa planification", // lang: fr-ok
  "shell.automation.runs.started.again": "Relancée après une exécution précédente", // lang: fr-ok
  "shell.automation.runs.started.replay": "Rejouée sur les réponses enregistrées d'une exécution précédente", // lang: fr-ok
  "shell.automation.runs.started.rehearsal": "Test de l'exécution planifiée", // lang: fr-ok
  "shell.automation.runs.state.running": "En cours", // lang: fr-ok
  "shell.automation.runs.state.succeeded": "Réussie", // lang: fr-ok
  "shell.automation.runs.state.failed": "Échouée", // lang: fr-ok
  "shell.automation.runs.when": "{started} le {when}.", // lang: fr-ok
  "shell.automation.runs.revision": "Elle a exécuté la recette de la version {n}.", // lang: fr-ok
  "shell.automation.runs.made": "Elle a produit la version {n}.", // lang: fr-ok
  "shell.automation.runs.duration": "Elle a duré {seconds} s.", // lang: fr-ok
  "shell.automation.runs.counts": "{reads} lecture(s) répondue(s), {proposed} écriture(s) proposée(s), {left} écartée(s) car déjà faite(s).", // lang: fr-ok
  "shell.automation.runs.batch": "Son lot : {state}.", // lang: fr-ok
  "shell.automation.runs.recording": "encore en cours d'enregistrement", // lang: fr-ok
  "shell.automation.runs.params": "Ses paramètres valaient : {values}.", // lang: fr-ok
  "shell.automation.runs.rows": "{n} ligne(s)", // lang: fr-ok
  "shell.automation.runs.fields": "{n} champ(s)", // lang: fr-ok
  "shell.automation.runs.open": "Ouvrir cette exécution", // lang: fr-ok
  "shell.automation.runs.close": "Fermer", // lang: fr-ok
  "shell.automation.run.calls": "Ses appels", // lang: fr-ok
  "shell.automation.run.noCalls": "Elle n'a appelé aucun outil.", // lang: fr-ok
  "shell.automation.run.call": "{count} appel(s) de `{operation}` sur {connector}, {identity} : {succeeded} répondu(s), {refused} refusé(s), {failed} en échec. Dernier le {when}.", // lang: fr-ok
  "shell.automation.run.identity.person": "en votre nom", // lang: fr-ok
  "shell.automation.run.identity.member_secret": "au nom du connecteur, avec votre propre secret", // lang: fr-ok
  "shell.automation.run.identity.connector": "au nom du connecteur lui-même", // lang: fr-ok
  "shell.automation.run.identity.none": "envoyé(s) au nom de personne (proposé(s), ou refusé(s) avant de partir)", // lang: fr-ok
  "shell.automation.run.output": "Les dernières lignes affichées par son script, secrets masqués", // lang: fr-ok
  "shell.automation.run.comparison": "Ses chiffres à côté de l'exécution rejouée", // lang: fr-ok
  "shell.automation.run.figureName": "Chiffre", // lang: fr-ok
  "shell.automation.run.before": "Avant", // lang: fr-ok
  "shell.automation.run.after": "Après", // lang: fr-ok
  "shell.automation.run.difference": "Écart", // lang: fr-ok
  "shell.automation.run.unchanged": "inchangé", // lang: fr-ok
  "shell.automation.run.absent": "non écrit", // lang: fr-ok
  "shell.automation.run.replay": "Rejouer la révision actuelle sur cette exécution", // lang: fr-ok
  "shell.automation.run.replayStarted": "Rejeu lancé sous {key} : il ne lit aucune source et ses chiffres reviennent à côté de ceux de cette exécution.", // lang: fr-ok
  "shell.automation.run.replayNote": "Un rejeu n'a lu aucune source, n'a rien écrit et n'a fait aucune version de l'outil.", // lang: fr-ok
  "shell.automation.run.figures": "Les chiffres qu'elle a calculés", // lang: fr-ok
  "shell.automation.run.figure": "{name} : {value}", // lang: fr-ok
  "shell.automation.run.figuresRefused": "Ses chiffres n'ont pas été gardés : {why}", // lang: fr-ok
  "shell.automation.run.printed": "Ce que son script a affiché, secrets masqués", // lang: fr-ok
  "shell.automation.run.again": "La relancer", // lang: fr-ok
  "shell.automation.run.startedAgain": "Relancée sous {key}.", // lang: fr-ok
  "shell.automation.batch.signInAgain": "Votre connexion est trop ancienne pour confirmer : vous êtes renvoyé vous reconnecter, puis ici pour confirmer.", // lang: fr-ok
  "shell.automation.batch.outcome.waiting": "Attend votre confirmation.", // lang: fr-ok
  "shell.automation.batch.outcome.already_done": "Déjà là : une exécution précédente l'a écrite.", // lang: fr-ok
  "shell.automation.batch.outcome.not_played": "Pas écrite : le lot n'a pas été confirmé.", // lang: fr-ok
  "shell.automation.batch.outcome.refused": "Refusée.", // lang: fr-ok
  "shell.automation.batch.outcome.playing": "En cours d'écriture.", // lang: fr-ok
  "shell.automation.batch.outcome.written": "Écrite.", // lang: fr-ok
  "shell.automation.batch.outcome.failed": "Échouée.", // lang: fr-ok
  "shell.automation.batch.outcome.in_doubt": "Incertaine : le serveur n'a pas dit si elle a été écrite.", // lang: fr-ok
  "shell.artifacts.page.read": "cet artefact", // lang: fr-ok
  "shell.artifacts.page.missing": "Cet artefact n’existe pas ou n’est pas partagé avec vous.", // lang: fr-ok
  "shell.artifacts.page.back": "Retour aux artefacts", // lang: fr-ok
  "shell.artifacts.page.empty": "Il n’a pas encore de version.", // lang: fr-ok
  "shell.artifacts.page.sharedBy": "Partagé par {name}", // lang: fr-ok
  "shell.artifacts.page.sharedBySomeone": "Partagé par un membre de votre organisation", // lang: fr-ok
  "shell.artifacts.someone": "Un membre de votre organisation", // lang: fr-ok
  "shell.artifacts.page.published": "Version {n}, publiée le {date}", // lang: fr-ok
  "shell.artifacts.page.made": "Produite le {date}", // lang: fr-ok
  "shell.artifacts.page.reader": "Vous lisez la version publiée par son propriétaire. Ses autres versions et la discussion qui l’a écrit ne sont qu’à lui.", // lang: fr-ok
  "shell.artifacts.from.title": "Écrit à partir de", // lang: fr-ok
  "shell.artifacts.from.titleOf": "La version {n} a été écrite à partir de", // lang: fr-ok
  "shell.artifacts.from.nothing": "Rien de ce que sa discussion a lu n’a été noté pour cette version.", // lang: fr-ok
  "shell.artifacts.from.kind.knowledge": "Bases de connaissances", // lang: fr-ok
  "shell.artifacts.from.kind.connector": "Connecteurs", // lang: fr-ok
  "shell.artifacts.from.kind.file": "Fichiers", // lang: fr-ok
  "shell.artifacts.from.kind.web": "Le Web", // lang: fr-ok
  "shell.artifacts.from.kind.platform": "Projets et tickets", // lang: fr-ok
  "shell.artifacts.from.more": "et {n} de plus", // lang: fr-ok
  "shell.artifacts.from.truncated": "La discussion avait lu plus de sources qu’il n’en est listé ici.", // lang: fr-ok
  "shell.artifacts.share.title": "Partager {name}", // lang: fr-ok
  "shell.artifacts.share.willRead": "Les personnes avec qui vous le partagez liront la version {n}.", // lang: fr-ok
  "shell.artifacts.share.read": "Ses lecteurs lisent la version {n}.", // lang: fr-ok
  "shell.artifacts.share.readSince": "Ses lecteurs lisent la version {n}, publiée le {date}.", // lang: fr-ok
  "shell.artifacts.share.fact": "Un lecteur obtient ce que dit l’artefact, quels que soient ses propres droits sur les sources dont il est tiré.", // lang: fr-ok
  "shell.artifacts.share.behind": "Les lecteurs voient la version {published} : vous êtes sur la version {n}.", // lang: fr-ok
  "shell.artifacts.share.publish": "Publier la version {n}", // lang: fr-ok
  "shell.artifacts.share.who": "Qui le lit", // lang: fr-ok
  "shell.artifacts.share.nobody": "Personne d’autre ne le lit pour l’instant.", // lang: fr-ok
  "shell.artifacts.share.with": "Partager avec", // lang: fr-ok
  "shell.artifacts.share.kindOrg": "l’organisation", // lang: fr-ok
  "shell.artifacts.share.everyMember": "Tous les membres de l’organisation.", // lang: fr-ok
  "shell.artifacts.share.action": "Partager", // lang: fr-ok
  "shell.artifacts.share.role.label": "Rôle", // lang: fr-ok
  "shell.artifacts.share.role.of": "Rôle de {name}", // lang: fr-ok
  "shell.artifacts.share.role.viewer": "lecteur", // lang: fr-ok
  "shell.artifacts.share.role.editor": "éditeur", // lang: fr-ok
  "shell.artifacts.share.role.editorNote": "Un éditeur modifie aussi les données que la page garde pour tous. Vous seul la gardez, la partagez ou la supprimez.", // lang: fr-ok
  "shell.artifacts.share.subject.user": "personne", // lang: fr-ok
  "shell.artifacts.share.subject.group": "groupe", // lang: fr-ok
  "shell.artifacts.share.subject.project": "projet", // lang: fr-ok
  "shell.artifacts.share.subject.org": "toute l’organisation", // lang: fr-ok
  "shell.artifacts.share.confirm.title": "La version {n} est restreinte", // lang: fr-ok
  "shell.artifacts.share.confirm.sources": "Elle a été écrite après la lecture, par sa discussion, de contenu restreint venant de :", // lang: fr-ok
  "shell.artifacts.share.confirm.noSource": "Elle a été écrite après la lecture de contenu restreint par sa discussion.", // lang: fr-ok
  "shell.artifacts.share.confirm.fact": "Ses lecteurs obtiendront ce qu’elle dit, même ceux qui ne peuvent pas lire ce contenu eux-mêmes.", // lang: fr-ok
  "shell.artifacts.share.confirm.share": "Partager quand même", // lang: fr-ok
  "shell.artifacts.share.confirm.publish": "Publier quand même", // lang: fr-ok
  "shell.artifacts.share.refused.sharing_off": "Votre organisation ne laisse pas ses membres partager des artefacts : personne d’autre ne lit celui-ci.", // lang: fr-ok
  "shell.artifacts.share.refused.restricted_not_shared": "La version {n} est restreinte, et votre organisation ne laisse pas partager une version restreinte.", // lang: fr-ok
  "shell.artifacts.share.refused.already_published": "La version {n} est celle que voient ses lecteurs : publiez d’abord cette version, puis partagez.", // lang: fr-ok
  "shell.artifacts.share.refused.too_many_grants": "Il est déjà partagé avec autant de personnes, de groupes et de projets qu’un artefact en accepte : partagez-le plutôt avec un groupe, un projet ou l’organisation.", // lang: fr-ok
  "shell.artifacts.share.refused.nothing_to_share": "Il n’a pas encore de version à partager.", // lang: fr-ok
  "shell.artifacts.share.refused.not_shared": "Il n’est partagé avec personne : partagez-le, et cette version est publiée.", // lang: fr-ok
  "shell.artifacts.share.refused.subject_is_owner": "Il est à vous : vous le lisez déjà, il ne se partage pas avec vous.", // lang: fr-ok
  "shell.artifacts.share.refused.unknown_subject": "Il ne peut pas être partagé avec ce nom : cette personne, ce groupe ou ce projet n’existe pas dans cette organisation, ou vous ne pouvez pas le nommer.", // lang: fr-ok
  "shell.artifacts.openTicket": "Ouvrir le ticket {key}", // lang: fr-ok
  "shell.artifacts.ticketClosed": "Un ticket que vous ne lisez plus", // lang: fr-ok
  "shell.artifacts.unkeepTicket": "c’est une copie d’une sortie de ticket, qu’aucune discussion n’a écrite : effacez-la plutôt", // lang: fr-ok
  "shell.artifacts.from.ticketOutput": "Une sortie de ticket : {name}", // lang: fr-ok
  "shell.artifacts.output.notShared": "Seules les personnes qui lisent le ticket la lisent.", // lang: fr-ok
  "shell.artifacts.output.shared": "Vous la partagez : ses lecteurs voient la version {n}.", // lang: fr-ok
  "shell.artifacts.output.behind": "Vous la partagez : ses lecteurs voient la version {published}, le ticket en est à la version {n}.", // lang: fr-ok
  "shell.artifacts.output.unpublished": "Personne ne lit votre copie.", // lang: fr-ok
  "shell.artifacts.output.suspended": "Vous la partagez, mais ses lecteurs ne lisent rien : le ticket a lu un contenu restreint depuis. Confirmez-la à nouveau.", // lang: fr-ok
  "shell.artifacts.output.copyOf": "Copié de {output}, version {n}, d’un ticket.", // lang: fr-ok
  "shell.artifacts.share.ticket.fact": "Un lecteur obtient une copie de ce que dit cette sortie, et apprend qu’elle vient d’un ticket : ni lequel, ni son projet.", // lang: fr-ok
  "shell.artifacts.share.ticket.behind": "Les lecteurs voient la version {published}, le ticket en est à la version {n}.", // lang: fr-ok
  "shell.artifacts.share.ticket.suspended": "Le ticket a lu un contenu restreint après la publication de la version {n} : ses lecteurs ne lisent rien tant que vous ne la confirmez pas.", // lang: fr-ok
  "shell.artifacts.share.ticket.confirm": "Confirmer la version {n}", // lang: fr-ok
  "shell.artifacts.share.ticket.sources": "Le ticket a lu un contenu restreint de :", // lang: fr-ok
  "shell.artifacts.share.ticket.noSource": "Le ticket a lu un contenu restreint.", // lang: fr-ok
  "shell.artifacts.share.refused.source_not_readable": "Vous ne lisez plus le ticket dont il vient : rien de plus n’en est partagé ni publié. Vous pouvez encore retirer ses lecteurs, ou l’effacer.", // lang: fr-ok
  "shell.artifacts.share.refused.organisation_role_required": "Vous n’avez un rôle que dans ce projet : demandez à un administrateur un rôle dans l’organisation pour partager ce qu’un ticket a produit.", // lang: fr-ok
  "shell.artifacts.share.refused.too_large": "C’est trop volumineux pour être partagé : 10 Mo au plus.", // lang: fr-ok
  "shell.artifacts.share.refused.too_many": "Vous avez déjà une copie d’autant de sorties de ce ticket qu’une personne peut en avoir : effacez-en d’abord une depuis votre page Artefacts.", // lang: fr-ok
  "shell.artifacts.share.failed": "Action impossible : {reason}", // lang: fr-ok
  "shell.eventRules.title": "Règles d'événements", // lang: fr-ok
  "shell.eventRules.lead": "Ce que fait un événement qui vous est adressé dans Slack, Teams ou Notion, essayé dans cet ordre : la première règle qui correspond agit, et ne fait qu'une chose. Seuls vos propres gestes peuvent lancer une tâche ou créer un élément ; ce qu'un autre a écrit ne peut que vous prévenir ou proposer.", // lang: fr-ok
  "shell.eventRules.reading": "vos règles d'événements", // lang: fr-ok
  "shell.eventRules.empty": "Vous n'avez aucune règle : un événement qui vous est adressé ne fait encore rien.", // lang: fr-ok
  "shell.eventRules.accounts": "Reliez d'abord votre compte Slack, Teams ou Notion : une règle n'agit que sur les événements dont vous êtes l'auteur.", // lang: fr-ok
  "shell.eventRules.accountsLink": "Mes comptes", // lang: fr-ok
  "shell.eventRules.disabled": "désactivée", // lang: fr-ok
  "shell.eventRules.summary": "{action}, événements de {from}, {limit} par heure au plus", // lang: fr-ok
  "shell.eventRules.delete": "Supprimer", // lang: fr-ok
  "shell.eventRules.add": "Ajouter une règle", // lang: fr-ok
  "shell.eventRules.name": "Nom", // lang: fr-ok
  "shell.eventRules.action": "Action", // lang: fr-ok
  "shell.eventRules.from": "Événements de", // lang: fr-ok
  "shell.eventRules.fromMe": "moi", // lang: fr-ok
  "shell.eventRules.fromAnyone": "n'importe qui", // lang: fr-ok
  "shell.eventRules.fromAnyoneHint": "Le message d'un autre ne peut que vous prévenir ou proposer.", // lang: fr-ok
  "shell.eventRules.fromMeOnly": "Une tâche ou un démarrage ne suit que votre propre geste.", // lang: fr-ok
  "shell.eventRules.actionNotify": "Me prévenir", // lang: fr-ok
  "shell.eventRules.actionPropose": "Proposer un dossier", // lang: fr-ok
  "shell.eventRules.actionTask": "Lancer l'une de mes tâches", // lang: fr-ok
  "shell.eventRules.actionStart": "Démarrer un workflow dans mon espace", // lang: fr-ok
  "shell.eventRules.contains": "Contient", // lang: fr-ok
  "shell.eventRules.limit": "Au plus par heure", // lang: fr-ok
  "shell.eventRules.installation": "Assistant", // lang: fr-ok
  "shell.eventRules.task": "Tâche", // lang: fr-ok
  "shell.eventRules.project": "Projet", // lang: fr-ok
  "shell.eventRules.workflow": "Workflow", // lang: fr-ok
  "shell.eventRules.submit": "Ajouter la règle", // lang: fr-ok
  "shell.eventRules.notWritten": "La règle n'a pas été écrite.", // lang: fr-ok
  "shell.eventRules.proposals": "Propositions qui vous attendent", // lang: fr-ok
  "shell.eventRules.proposalsReading": "vos propositions", // lang: fr-ok
  "shell.eventRules.noProposals": "Aucune proposition ne vous attend.", // lang: fr-ok
  "shell.eventRules.proposalFor": "Dossier dans {project}, workflow {workflow}", // lang: fr-ok
  "shell.eventRules.expires": "Expire {when}", // lang: fr-ok
  "shell.eventRules.openMessage": "Ouvrir le message", // lang: fr-ok
  "shell.eventRules.confirm": "Confirmer", // lang: fr-ok
  "shell.eventRules.refuse": "Refuser", // lang: fr-ok
  "shell.eventRules.why": "Pourquoi", // lang: fr-ok
  "shell.eventRules.whyNeeded": "Dites pourquoi vous refusez.", // lang: fr-ok
  "shell.eventRules.confirmNote": "Confirmer crée le dossier en votre nom, et demande une connexion de moins de dix minutes.", // lang: fr-ok
  "shell.eventRules.fields": "Champs pris dans l'événement", // lang: fr-ok
  "shell.eventRules.fieldsHint": "Un par ligne, nom=/pointeur, par exemple text=/text. Seul le contenu de l'événement peut être visé, jamais ses personnes.", // lang: fr-ok
  "shell.eventRules.fieldsInvalid": "Chaque ligne doit s'écrire nom=/pointeur, par exemple text=/text.", // lang: fr-ok
  "shell.eventRules.notDecided": "Elle n'a pas été décidée.", // lang: fr-ok
  "shell.eventRules.col.order": "Ordre", // lang: fr-ok
  "shell.eventRules.col.state": "État", // lang: fr-ok
  "shell.eventRules.enabled": "active", // lang: fr-ok
  "shell.eventRules.search": "Rechercher dans mes règles", // lang: fr-ok
  "shell.eventRules.deleteQuestion": "Supprimer {n} règle(s) : {names} ? Les événements auxquels elles répondaient ne font plus rien, sauf si une règle suivante correspond.", // lang: fr-ok
  "shell.eventRules.back": "Retour à mes règles d’événements", // lang: fr-ok
  "shell.knowledge.where": "Où est l'index ?", // lang: fr-ok
  "shell.knowledge.whereBuiltin": "Intégré — la plateforme indexe les documents", // lang: fr-ok
  "shell.knowledge.whereExternal": "Index externe — une fenêtre sur un index que vous exploitez", // lang: fr-ok
  "shell.knowledge.whereHelp": "L'index intégré convient à quelques centaines de documents par base : jusqu'à 5 000 documents (TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS), recherche exacte, un seul jeu de droits par base. Un corpus plus grand relève d'un index externe.", // lang: fr-ok
  "shell.knowledge.language": "Langue de recherche", // lang: fr-ok
  "shell.knowledge.languageHelp": "Trouve aussi les autres formes d'un mot dans cette langue. La changer plus tard réindexe les passages de la base en arrière-plan.", // lang: fr-ok
  "shell.knowledge.externalWhat": "Une base externe ne détient aucun document : c'est une fenêtre sur un index que votre organisation exploite et qu'un autre système alimente. La plateforme ne fait que le chercher et le lire, et montre chaque citation avec un lien vers sa source.", // lang: fr-ok
  "shell.knowledge.externalPermissions": "L'index décide, document par document, ce que chacun voit ; la portée et les droits de cette base décident seulement qui peut l'ouvrir.", // lang: fr-ok
  "shell.knowledge.connector": "Connecteur d'index", // lang: fr-ok
  "shell.knowledge.connectorPick": "Choisir un connecteur", // lang: fr-ok
  "shell.knowledge.connectorNone": "Votre organisation n'a pas encore de connecteur d'index de connaissances.", // lang: fr-ok
  "shell.knowledge.connectorDeclare": "En déclarer un sur la page des connecteurs", // lang: fr-ok
  "shell.knowledge.connectorReading": "Lecture des connecteurs…", // lang: fr-ok
  "shell.knowledge.indexProject": "Projet dans l'index", // lang: fr-ok
  "shell.knowledge.indexProjectHelp": "L'espace de noms de l'index qui contient les documents.", // lang: fr-ok
  "shell.knowledge.indexSources": "Sources (facultatif)", // lang: fr-ok
  "shell.knowledge.indexSourcesHelp": "Séparées par des virgules, par exemple confluence, sharepoint. Vide : toutes les sources.", // lang: fr-ok
  "shell.knowledge.indexContainers": "Conteneurs (facultatif)", // lang: fr-ok
  "shell.knowledge.indexContainersHelp": "Séparés par des virgules : une clé d'espace, un site ou un identifiant de lecteur. Vide : tous les conteneurs.", // lang: fr-ok
  "shell.knowledge.everyone": "Principal « tout le monde » (facultatif)", // lang: fr-ok
  "shell.knowledge.everyoneHelp": "Le principal que tout membre détient dans l'index, par exemple org:all. Laissez vide si l'index n'en utilise pas.", // lang: fr-ok
  "shell.knowledge.externalIncomplete": "Une base externe a besoin d'un connecteur et du projet de l'index.", // lang: fr-ok
  "shell.schedule.legend": "Quand il s'exécute", // lang: fr-ok
  "shell.schedule.repeat": "Répétition", // lang: fr-ok
  "shell.schedule.weekly": "Chaque semaine", // lang: fr-ok
  "shell.schedule.monthly": "Chaque mois", // lang: fr-ok
  "shell.schedule.days": "Jours de la semaine", // lang: fr-ok
  "shell.schedule.dayOfMonth": "Jour du mois", // lang: fr-ok
  "shell.schedule.time": "À", // lang: fr-ok
  "shell.schedule.timezone": "Fuseau horaire", // lang: fr-ok
  "shell.schedule.advanced": "Avancé : écrire un cron", // lang: fr-ok
  "shell.schedule.cron": "Cron (minute heure jour mois jour de la semaine)", // lang: fr-ok
  "shell.schedule.custom": "Ce cron n'est pas de ceux que font les jours et l'heure ci-dessus : les changer le remplace.", // lang: fr-ok
  "shell.schedule.withNext": "{schedule} ; prochaine exécution {when}", // lang: fr-ok
  "shell.pair.title": "Appairage de ce téléphone", // lang: fr-ok
  "shell.pair.subtitle": "Le code affiché par votre ordinateur connecte ce téléphone à votre installation. Sans mot de passe.", // lang: fr-ok
  "shell.pair.checking": "Vérification du code d'appairage…", // lang: fr-ok
  "shell.pair.missing": "Cette page a besoin du lien que porte le code d'appairage de l'ordinateur. Sur l'ordinateur, ouvrez Mon compte › Devices et scannez le code affiché.", // lang: fr-ok
  "shell.pair.refused": "Ce code d'appairage a expiré ou a déjà servi. Sur l'ordinateur, affichez-en un nouveau sous Mon compte › Devices, et scannez-le dans les cinq minutes.", // lang: fr-ok
  "shell.pair.elsewhere": "Un code d'appairage s'ouvre sur le téléphone, par le relais : scannez-le avec l'appareil photo du téléphone.", // lang: fr-ok
  "shell.notFound.title": "Page introuvable", // lang: fr-ok
  "shell.notFound.description": "Aucune page à cette adresse. Elle a pu être déplacée, ou le lien est mal saisi.", // lang: fr-ok
  "shell.notFound.home": "Aller à l'accueil", // lang: fr-ok
  "shell.nav.mySpace": "Mon espace", // lang: fr-ok
  "shell.nav.spaces": "Espaces", // lang: fr-ok
  "shell.nav.apps": "Applications", // lang: fr-ok
  "shell.space.title": "Mon espace", // lang: fr-ok
  "shell.space.description": "Ce que vous faites pour votre propre compte ici : vos discussions, ce qui tourne en votre nom, ses exécutions, et ce que tout cela coûte.", // lang: fr-ok
  "shell.space.reading": "votre espace", // lang: fr-ok
  "shell.space.tabs": "Sections de Mon espace", // lang: fr-ok
  "shell.space.tab.overview": "Vue d'ensemble", // lang: fr-ok
  "shell.space.tab.discussions": "Discussions", // lang: fr-ok
  "shell.space.tab.automations": "Tourne en mon nom", // lang: fr-ok
  "shell.space.tab.runs": "Exécutions", // lang: fr-ok
  "shell.space.tab.artifacts": "Artefacts", // lang: fr-ok
  "shell.space.tab.files": "Fichiers", // lang: fr-ok
  "shell.space.tab.memory": "Mémoire", // lang: fr-ok
  "shell.space.tab.connections": "Connexions", // lang: fr-ok
  "shell.space.tab.spend": "Dépenses", // lang: fr-ok
  "shell.space.leaving": "Si votre appartenance à cette organisation prend fin, votre espace est gelé : plus rien n'y tourne et vous ne pouvez plus l'ouvrir. L'organisation l'efface après sa durée de conservation, sauf si vous revenez avant. Téléchargez ce que vous voulez garder tant que vous êtes membre.", // lang: fr-ok
  "shell.space.monthNoCap": "Ce mois-ci {spent}", // lang: fr-ok
  "shell.space.monthOfCap": "Ce mois-ci {spent} / {cap}", // lang: fr-ok
  "shell.space.monthMeter": "Dépenses du mois par rapport au plafond mensuel", // lang: fr-ok
  "shell.space.automationsReading": "ce qui tourne en votre nom", // lang: fr-ok
  "shell.space.automationsNone": "Rien ne tourne en votre nom : un artefact planifié, une tâche d'assistant à laquelle vous êtes abonné ou une règle d'événement apparaîtrait ici.", // lang: fr-ok
  "shell.space.automationsLead": "Tout ce qui tourne en votre nom, quelle qu'en soit l'origine : mettez-le en pause, reprenez-le ou arrêtez-le pour de bon. Ses exécutions passées et leurs dépenses restent.", // lang: fr-ok
  "shell.space.more": "Afficher plus", // lang: fr-ok
  "shell.space.refused": "Cela n'a pas abouti.", // lang: fr-ok
  "shell.space.kind.recipe": "Artefact planifié", // lang: fr-ok
  "shell.space.kind.task": "Tâche d'assistant", // lang: fr-ok
  "shell.space.kind.event_rule": "Règle d'événement", // lang: fr-ok
  "shell.space.state.active": "Active", // lang: fr-ok
  "shell.space.state.paused": "En pause", // lang: fr-ok
  "shell.space.state.failing": "En échec", // lang: fr-ok
  "shell.space.state.stopped": "Arrêtée", // lang: fr-ok
  "shell.space.lastRun": "Dernière exécution {when}", // lang: fr-ok
  "shell.space.outcome.running": "en cours", // lang: fr-ok
  "shell.space.outcome.succeeded": "réussie", // lang: fr-ok
  "shell.space.outcome.failed": "échouée", // lang: fr-ok
  "shell.space.outcome.stopped": "arrêtée", // lang: fr-ok
  "shell.space.neverRan": "Jamais exécutée", // lang: fr-ok
  "shell.space.nextRun": "Prochaine {when}", // lang: fr-ok
  "shell.space.monthSpent": "{amount} ce mois-ci", // lang: fr-ok
  "shell.space.pause": "Mettre en pause", // lang: fr-ok
  "shell.space.resume": "Reprendre", // lang: fr-ok
  "shell.space.delete": "Supprimer", // lang: fr-ok
  "shell.space.deleteQuestion": "Arrêter {title} pour de bon ? Ses exécutions passées et leurs dépenses restent.", // lang: fr-ok
  "shell.space.runsReading": "les exécutions de votre espace", // lang: fr-ok
  "shell.space.runsNone": "Aucune exécution dans votre espace pour l'instant.", // lang: fr-ok
  "shell.space.runTitle": "Exécution", // lang: fr-ok
  "shell.space.runState": "État", // lang: fr-ok
  "shell.space.runStarted": "Démarrée", // lang: fr-ok
  "shell.space.runCost": "Coût", // lang: fr-ok
  "shell.space.runsShow": "Afficher", // lang: fr-ok
  "shell.space.runsAll": "Toutes", // lang: fr-ok
  "shell.space.runsOpen": "Ouvertes", // lang: fr-ok
  "shell.space.runsEnded": "Terminées", // lang: fr-ok
  "shell.space.spendTitle": "Dépenses du mois", // lang: fr-ok
  "shell.space.spendBy": "Par", // lang: fr-ok
  "shell.space.spendGroup.day": "Jour", // lang: fr-ok
  "shell.space.spendGroup.automation": "Ce qui tourne en mon nom", // lang: fr-ok
  "shell.space.spendGroup.assistant": "Assistant", // lang: fr-ok
  "shell.space.spendReading": "les dépenses de votre espace", // lang: fr-ok
  "shell.space.spendNone": "Rien de dépensé dans votre espace ce mois-ci.", // lang: fr-ok
  "shell.space.spendNoAutomation": "Discussions et lancements", // lang: fr-ok
  "shell.space.about": "à propos de {project}", // lang: fr-ok
  "shell.space.spendTotal": "Total : {amount}", // lang: fr-ok
  "shell.space.spendTotalCap": "Total : {amount}, plafond mensuel {cap}", // lang: fr-ok
  "shell.space.waitingTitle": "En attente de vous ({n})", // lang: fr-ok
  "shell.space.waitingAll": "Tout voir dans la boîte de réception", // lang: fr-ok
  "shell.space.waitingProposal": "Événement à confirmer", // lang: fr-ok
  "shell.space.waitingReading": "ce qui vous attend", // lang: fr-ok
  "shell.space.waitingNone": "Rien ne vous attend.", // lang: fr-ok
  "shell.space.statMonth": "Dépensé ce mois-ci", // lang: fr-ok
  "shell.space.statMonthCap": "Dépensé ce mois-ci, sur {cap}", // lang: fr-ok
  "shell.space.statAutomations": "Actives en mon nom", // lang: fr-ok
  "shell.space.statRunsOpen": "Exécutions ouvertes", // lang: fr-ok
  "shell.space.statDiscussions": "Discussions", // lang: fr-ok
  "shell.space.automationsTitle": "Tourne en mon nom", // lang: fr-ok
  "shell.space.seeAll": "Tout voir", // lang: fr-ok
  "shell.space.recentRuns": "Exécutions récentes", // lang: fr-ok
  "shell.space.artifactsShared": "Artefacts que d'autres vous ont partagés", // lang: fr-ok
  "shell.space.discussionsTitle": "Mes discussions", // lang: fr-ok
  "shell.space.filesTitle": "Les fichiers appartiennent à leur discussion", // lang: fr-ok
  "shell.space.filesBody": "Un fichier que vous donnez à une discussion est listé, lu et retiré dans cette discussion, et conservé aussi longtemps qu'elle.", // lang: fr-ok
  "shell.space.filesOpen": "Ouvrir mes discussions", // lang: fr-ok
  "shell.space.memoryOff": "Votre organisation a désactivé la mémoire dans les espaces des membres : les assistants ne retiennent rien de nouveau.", // lang: fr-ok
  "shell.space.searchReuse":
    "Les recherches web faites depuis votre espace, y compris dans une discussion avec un assistant, peuvent passer par un moteur de recherche qui peut réutiliser ce que vous cherchez. L'administrateur de votre organisation l'a décidé.", // lang: fr-ok
  "shell.space.memoryReading": "vos assistants", // lang: fr-ok
  "shell.space.memoryNone": "Aucun assistant de cette organisation ne retient quoi que ce soit de vous.", // lang: fr-ok
  "shell.space.memoryTitle": "Ce dont vos assistants se souviennent", // lang: fr-ok
  "shell.space.memoryOpen": "Ouvrir sa mémoire", // lang: fr-ok
  "shell.space.connectionsMore": "Aussi à vous", // lang: fr-ok
  "shell.space.connectionsAiAccount": "Mon compte IA", // lang: fr-ok
  "shell.costs.discussionsAboutOne": "Discussions à propos de ce projet : {amount}, {count} discussion, payée par l'espace de sa personne et hors du total.", // lang: fr-ok
  "shell.costs.discussionsAboutMany": "Discussions à propos de ce projet : {amount}, {count} discussions, payées par les espaces de leurs personnes et hors du total.", // lang: fr-ok
  "shell.dco.certifies": "Approuver certifie ce changement selon le Developer Certificate of Origin (DCO), sous l'identité {identity}. Le commit de fusion se terminera par une ligne Signed-off-by avec cette identité.", // lang: fr-ok
  "shell.dco.missing": "Approuver certifie ce changement selon le DCO, et vous n'avez pas déclaré d'identité Git pour le signer. Déclarez-la sur votre profil avant d'approuver.", // lang: fr-ok
  "shell.dco.declare": "Déclarer mon identité Git", // lang: fr-ok
  "shell.gitIdentity.title": "Mon identité Git", // lang: fr-ok
  "shell.gitIdentity.help": "Le nom et l'adresse e-mail qui signent les fusions que vous approuvez (Signed-off-by). Ils sont publiés dans l'historique du dépôt, et peuvent donc différer de ceux de votre compte. L'adresse e-mail de votre compte n'est jamais utilisée à leur place.", // lang: fr-ok
  "shell.gitIdentity.name": "Nom", // lang: fr-ok
  "shell.gitIdentity.email": "Adresse e-mail", // lang: fr-ok
  "shell.gitIdentity.save": "Enregistrer", // lang: fr-ok
  "shell.gitIdentity.clear": "Effacer", // lang: fr-ok
  "shell.gitIdentity.saved": "Enregistré.", // lang: fr-ok
};
