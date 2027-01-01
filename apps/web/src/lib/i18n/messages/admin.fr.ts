// SPDX-License-Identifier: Apache-2.0
// The French messages of the administration: members, groups, accounts, egress, outposts (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { admin as english } from "./admin.en";

export const admin: Record<keyof typeof english, string> = {
  "admin.common.readingSession": "Lecture de votre session…", // lang: fr-ok
  "admin.common.loading": "Chargement…", // lang: fr-ok
  "admin.layout.title": "Administration", // lang: fr-ok
  "admin.section.reading": "Lecture de la section…", // lang: fr-ok
  "admin.section.noSuchTitle": "Section introuvable", // lang: fr-ok
  "admin.section.noSuch": "Elle n'est pas déclarée ici, ou pas pour vous.", // lang: fr-ok
  "admin.section.openingIdentity": "Ouverture de la page Identité…", // lang: fr-ok
  "admin.githubApp.lead":
    "Une seule GitHub App sert cette instance : le suivi des tâches, les pull requests et le jeton git de l'exécution passent par elle. Son propriétaire sur GitHub est la personne qui l'enregistre.", // lang: fr-ok
  "admin.groupSource.internal": "Interne", // lang: fr-ok
  "admin.groupSource.scim": "Fournisseur d'identité (SCIM)", // lang: fr-ok
  "admin.groupSource.identityProvider": "Fournisseur d'identité (connexion)", // lang: fr-ok
  "admin.forge.linkError.handshake":
    "Le lien a expiré ou a été commencé dans une autre session : recommencez.", // lang: fr-ok
  "admin.forge.linkError.denied": "La forge n'a pas autorisé la liaison.", // lang: fr-ok
  "admin.forge.linkError.taken":
    "Ce compte est déjà lié à un autre membre de l'organisation.", // lang: fr-ok
  "admin.forge.linkError.forgeRefused":
    "La forge a refusé la connexion : un administrateur doit vérifier le secret de l'application et son URL de rappel.", // lang: fr-ok
  "admin.forge.linkError.forgeUnreachable":
    "La forge est injoignable : un administrateur doit vérifier la liste des sorties autorisées.", // lang: fr-ok
  "admin.forge.linkError.instanceGone":
    "Cette forge n'est plus configurée dans l'organisation.", // lang: fr-ok
  "admin.forge.linkError.foreignWorkspace":
    "Ce compte appartient à un espace de travail que l'organisation n'a pas autorisé : demandez à un administrateur.", // lang: fr-ok
  "admin.forge.linkError.instanceUnusable":
    "La configuration de cette forge est inutilisable : demandez à un administrateur.", // lang: fr-ok
  "admin.ask.refused": "Refusé", // lang: fr-ok
  "admin.remoteAgents.intro":
    "Un agent distant est appelé par une étape de workflow via A2A et s'exécute hors de la plateforme, par exemple Rovo d'Atlassian. Connectez ici son identifiant, puis enregistrez l'agent.", // lang: fr-ok
  "admin.remoteAgents.register": "Enregistrer un agent distant", // lang: fr-ok
  "admin.remoteAgents.setUpRovo": "Configurer Atlassian Rovo", // lang: fr-ok
  "admin.identity.lead":
    "Qui sont les personnes de {org} et comment elles se connectent. La connexion à l'instance est définie par le déploiement ; ce qu'une édition ajoute (authentification unique, provisionnement d'annuaire) se règle ici.", // lang: fr-ok
  "admin.identity.reading": "les réglages d'identité", // lang: fr-ok
  "admin.people.open": "Gérer les comptes", // lang: fr-ok
  "admin.people.title": "Comptes des personnes", // lang: fr-ok
  "admin.people.note":
    "Corriger une adresse, ou fusionner deux comptes d'une même personne : les rattachements et les biens du second passent au premier, ses jetons et ses sessions prennent fin, et il est retiré.", // lang: fr-ok
  "admin.people.search": "Trouver un compte", // lang: fr-ok
  "admin.people.searchHint": "Une partie d'une adresse ou d'un nom", // lang: fr-ok
  "admin.people.find": "Chercher", // lang: fr-ok
  "admin.people.none": "Aucun compte ne correspond.", // lang: fr-ok
  "admin.people.truncated":
    "D'autres comptes correspondent : affinez la recherche.", // lang: fr-ok
  "admin.people.newEmail": "Nouvelle adresse", // lang: fr-ok
  "admin.people.changeEmail": "Changer l'adresse", // lang: fr-ok
  "admin.people.emailChanged": "Adresse changée en {email}.", // lang: fr-ok
  "admin.people.mergeInto": "Fusionner dans ce compte", // lang: fr-ok
  "admin.people.pickSource": "Compte à retirer", // lang: fr-ok
  "admin.people.pickTarget": "Compte qui garde tout", // lang: fr-ok
  "admin.people.preview": "Aperçu", // lang: fr-ok
  "admin.people.merge": "Fusionner et retirer", // lang: fr-ok
  "admin.people.previewed":
    "Une fusion déplacerait {moved} lignes et mettrait fin à {dropped}.", // lang: fr-ok
  "admin.people.merged":
    "Fusionné : {moved} lignes déplacées, {dropped} terminées ou écartées.", // lang: fr-ok
  "admin.people.use": "Choisir", // lang: fr-ok
  "admin.people.taken":
    "Un autre compte porte cette adresse : fusionnez plutôt les deux.", // lang: fr-ok
  "admin.instanceIdentity.title": "Comment se connecter à cette instance", // lang: fr-ok
  "admin.instanceIdentity.missing": "manquant", // lang: fr-ok
  "admin.instanceIdentity.reading": "la configuration de connexion", // lang: fr-ok
  "admin.instanceIdentity.note":
    "Défini dans le déploiement (chart global.oidc / global.mcp.oauth) ; en lecture seule ici.", // lang: fr-ok
  "admin.identity.overview.title": "En un coup d'œil", // lang: fr-ok
  "admin.identity.overview.instance": "Connexion à l'instance", // lang: fr-ok
  "admin.identity.overview.secret": "Secret client", // lang: fr-ok
  "admin.identity.overview.devIssuer": "Émetteur de développement intégré", // lang: fr-ok
  "admin.identity.overview.devLogin": "Connexion de développement", // lang: fr-ok
  "admin.identity.overview.mcp": "MCP OAuth", // lang: fr-ok
  "admin.identity.empty.title": "Aucun réglage d'identité à afficher", // lang: fr-ok
  "admin.identity.empty.body":
    "La connexion à l'instance est montrée aux administrateurs de la plateforme, et l'édition ne déclare aucune section d'authentification unique ou de provisionnement pour {org}.", // lang: fr-ok
  "admin.identity.copy": "Copier {label}", // lang: fr-ok
  "admin.identity.status.configured": "Configuré", // lang: fr-ok
  "admin.identity.status.notSetUp": "Non configuré", // lang: fr-ok
  "admin.identity.status.excluded": "Indisponible", // lang: fr-ok
  "admin.identity.excludedBy":
    "{others} est configuré, et une organisation ne se connecte que par un seul fournisseur : retirez-le avant de configurer {title}.", // lang: fr-ok
  "admin.identity.notSetUpBody": "Pas encore configuré.", // lang: fr-ok
  "admin.identity.edit": "Modifier", // lang: fr-ok
  "admin.identity.setUp": "Configurer", // lang: fr-ok
  "admin.identity.editTitle": "Modifier {title}", // lang: fr-ok
  "admin.identity.writeOnly": "écriture seule", // lang: fr-ok
  "admin.identity.yes": "Oui", // lang: fr-ok
  "admin.identity.no": "Non", // lang: fr-ok
  "admin.identity.lines": "{n} lignes", // lang: fr-ok
  "admin.identity.more": "{n} de plus", // lang: fr-ok
  "admin.instanceIdentity.group.oidc": "OpenID Connect", // lang: fr-ok
  "admin.instanceIdentity.group.mcp": "MCP OAuth", // lang: fr-ok
  "admin.instanceIdentity.group.session": "Sessions et amorçage", // lang: fr-ok
  "admin.instanceIdentity.group.other": "Autres", // lang: fr-ok
  "admin.instanceIdentity.value.set": "défini", // lang: fr-ok
  "admin.instanceIdentity.value.enabled": "activé", // lang: fr-ok
  "admin.instanceIdentity.value.disabled": "désactivé", // lang: fr-ok
  "admin.instanceIdentity.value.notConfigured": "non configuré", // lang: fr-ok
  "admin.instanceIdentity.value.none": "aucun", // lang: fr-ok
  "admin.instanceIdentity.source.default": "par défaut", // lang: fr-ok
  "admin.instanceIdentity.source.derived": "déduit", // lang: fr-ok
  "admin.instanceIdentity.readOnly": "Lecture seule", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.issuer": "Émetteur OIDC", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.client_id": "Identifiant client OIDC", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.client_secret": "Secret client OIDC", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.scopes": "Périmètres OIDC", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.redirect_uri":
    "URI de redirection à déclarer chez le fournisseur d'identité", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.discovery": "Document de découverte", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.relink_window":
    "Fenêtre de re-liaison lors d'un changement de fournisseur d'identité", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.default_org":
    "Organisation des groupes sans préfixe", // lang: fr-ok
  "admin.instanceIdentity.row.oidc.per_organisation":
    "Fournisseurs d'identité propres aux organisations", // lang: fr-ok
  "admin.instanceIdentity.row.mcp.oauth.enabled":
    "La porte MCP accepte les jetons OAuth", // lang: fr-ok
  "admin.instanceIdentity.row.mcp.oauth.issuer": "Émetteur OAuth MCP", // lang: fr-ok
  "admin.instanceIdentity.row.mcp.oauth.audience": "Audience OAuth MCP", // lang: fr-ok
  "admin.instanceIdentity.row.mcp.oauth.admin_scope":
    "OAuth MCP annonce la portée d’administration", // lang: fr-ok
  "admin.instanceIdentity.row.mcp.oauth.client": "Client OAuth MCP {name}", // lang: fr-ok
  "admin.instanceIdentity.row.session.max_age": "Durée de session", // lang: fr-ok
  "admin.instanceIdentity.row.session.idp_max_age":
    "Durée d'une session après la dernière connexion par le fournisseur d'identité", // lang: fr-ok
  "admin.instanceIdentity.row.api_token.idp_max_age":
    "Durée d'un jeton personnel après la dernière connexion de son titulaire par le fournisseur d'identité", // lang: fr-ok
  "admin.instanceIdentity.row.dev_login.enabled": "Connexion de développement", // lang: fr-ok
  "admin.instanceIdentity.row.bootstrap.org": "Organisation d'amorçage", // lang: fr-ok
  "admin.instanceIdentity.row.bootstrap.admins": "Administrateurs d'amorçage", // lang: fr-ok
  "admin.memberSecrets.title": "Vos secrets pour les connecteurs", // lang: fr-ok
  "admin.memberSecrets.intro":
    "Certains connecteurs demandent à chaque membre un secret qui lui est propre, un jeton d'API par exemple. Il est scellé sur le serveur, utilisé uniquement quand un appel est fait pour vous, et ne s'affiche plus jamais : vous pouvez le remplacer ou le supprimer.", // lang: fr-ok
  "admin.memberSecrets.none":
    "Aucun de vos connecteurs ne demande de secret qui vous soit propre.", // lang: fr-ok
  "admin.memberSecrets.set": "Défini", // lang: fr-ok
  "admin.memberSecrets.setOn": "Défini {when}", // lang: fr-ok
  "admin.memberSecrets.notSet": "Non défini", // lang: fr-ok
  "admin.memberSecrets.notSetHint":
    "Tant que vous ne l'avez pas défini, ce connecteur répond que vous n'êtes pas lié.", // lang: fr-ok
  "admin.memberSecrets.save": "Enregistrer", // lang: fr-ok
  "admin.memberSecrets.replace": "Remplacer", // lang: fr-ok
  "admin.memberSecrets.delete": "Supprimer", // lang: fr-ok
  "admin.memberSecrets.saved": "Enregistré.", // lang: fr-ok
  "admin.memberSecrets.valueFor": "Valeur de {title}", // lang: fr-ok
  "admin.memberSecrets.deleteQuestion":
    "Supprimer votre {field} pour {connector} ? Les appels faits pour vous ne le porteront plus.", // lang: fr-ok
  "admin.memberSecrets.reading": "vos secrets de connecteur", // lang: fr-ok
  "admin.memberSecrets.adminTitle": "Secrets propres aux membres", // lang: fr-ok
  "admin.memberSecrets.adminIntro":
    "Les membres qui ont défini leur propre secret pour ce connecteur, et quand. Vous pouvez en supprimer un (un membre parti, un jeton divulgué) ; vous ne pouvez jamais en lire ni en écrire un.", // lang: fr-ok
  "admin.memberSecrets.adminNone": "Aucun membre n'en a encore défini.", // lang: fr-ok
  "admin.memberSecrets.adminDeleteQuestion":
    "Supprimer le {field} de {member} pour ce connecteur ?", // lang: fr-ok
  "admin.memberSecrets.adminReading": "les secrets des membres", // lang: fr-ok
  "admin.accounts.title": "Comptes liés", // lang: fr-ok
  "admin.accounts.linked": "Votre compte {provider} est lié.", // lang: fr-ok
  "admin.accounts.notLinked": "Le compte n'a pas été lié.", // lang: fr-ok
  "admin.accounts.linkCouldNotStart": "La liaison n'a pas pu démarrer", // lang: fr-ok
  "admin.accounts.myIntro":
    "Vos comptes sur les forges de code et les messageries. En lier un vous connecte une fois à l'outil : la plateforme conserve son identifiant et son login, jamais de jeton. Sur une forge, un commentaire signé par ce compte compte comme le vôtre ; sur une messagerie, c'est par lui que vos notifications vous parviennent.", // lang: fr-ok
  "admin.accounts.toolsElsewhere":
    "Les outils qu'un assistant utilise en votre nom se connectent sur une autre page :", // lang: fr-ok
  "admin.accounts.yours": "Vos comptes liés", // lang: fr-ok
  "admin.accounts.noneYet": "Aucun compte lié pour l'instant.", // lang: fr-ok
  "admin.accounts.link": "Lier {forge}", // lang: fr-ok
  "admin.accounts.linkInOrg": "Lier {forge} ({org})", // lang: fr-ok
  "admin.accounts.noForge":
    "Aucune forge n'est encore configurée pour la liaison : un administrateur en ajoute une dans Connecteurs.", // lang: fr-ok
  "admin.accounts.readingYours": "vos comptes liés", // lang: fr-ok
  "admin.accounts.externalId": "Identifiant {id}", // lang: fr-ok
  "admin.accounts.verifiedOn": "vérifié le {date}", // lang: fr-ok
  "admin.accounts.declaredBy": "déclaré par {who}", // lang: fr-ok
  "admin.accounts.declaredFact": "déclaré", // lang: fr-ok
  "admin.accounts.verifiedTitle":
    "Le membre s'est connecté à la forge pour le lier", // lang: fr-ok
  "admin.accounts.verified": "Vérifié", // lang: fr-ok
  "admin.accounts.declaredTitle":
    "Un administrateur l'a déclaré : le membre ne l'a pas prouvé", // lang: fr-ok
  "admin.accounts.declared": "Déclaré", // lang: fr-ok
  "admin.accounts.unlinkQuestion":
    "Délier {login} sur {forge} ? Les commentaires signés par ce compte ne seront plus attribués à ce membre.", // lang: fr-ok
  "admin.accounts.unlink": "Délier", // lang: fr-ok
  "admin.accounts.ofMember": "Comptes liés de ce membre", // lang: fr-ok
  "admin.accounts.none": "Aucun compte lié.", // lang: fr-ok
  "admin.accounts.more": "Plus", // lang: fr-ok
  "admin.accounts.login": "Nom d'utilisateur", // lang: fr-ok
  "admin.accounts.forge": "Forge", // lang: fr-ok
  "admin.accounts.gitlabSelfManaged": "GitLab auto-hébergé", // lang: fr-ok
  "admin.accounts.instance": "Instance", // lang: fr-ok
  "admin.accounts.declare": "Déclarer", // lang: fr-ok
  "admin.accounts.declareAnAccount": "Déclarer un compte", // lang: fr-ok
  "admin.accounts.declareNote":
    "Un compte déclaré reste non vérifié tant que la personne ne l'a pas lié depuis Mon compte.", // lang: fr-ok
  "admin.accounts.userId": "Identifiant utilisateur (facultatif)", // lang: fr-ok
  "admin.accounts.userIdHint":
    "Si l'instance masque ses profils à la plateforme, saisissez l'identifiant numérique du compte : la forge n'est alors pas interrogée, et le nom d'utilisateur sert seulement à l'affichage.", // lang: fr-ok
  "admin.accounts.userIdWhere.github":
    "Sur GitHub Enterprise Server, c'est le champ « id » de {instance}/api/v3/users/<login>, lu en étant connecté.", // lang: fr-ok
  "admin.accounts.userIdWhere.githubCom":
    "Sur github.com, c'est le champ « id » de https://api.github.com/users/<login>.", // lang: fr-ok
  "admin.accounts.userIdWhere.gitlab":
    "Sur GitLab, c'est l'« User ID » de la page de profil du membre, ou le champ « id » de {instance}/api/v4/users?username=<login>, lu en étant connecté.", // lang: fr-ok
  "admin.accounts.userIdWhere.forgejo":
    "Sur Forgejo, c'est le champ « id » de {instance}/api/v1/users/<login>, lu en étant connecté.", // lang: fr-ok
  "admin.accounts.userIdInvalid":
    "Un identifiant utilisateur est un nombre, par exemple 583231.", // lang: fr-ok
  "admin.accounts.refused.private":
    "{instance} ne montre pas ce profil à la plateforme (elle masque ses profils aux lecteurs anonymes). Saisissez l'identifiant numérique du compte, ajoutez un lookup_token en lecture seule au connecteur Comptes des membres de cette forge, ou demandez au membre de le lier depuis Mon compte en se connectant à la forge.", // lang: fr-ok
  "admin.accounts.refused.privateToken":
    "{instance} a refusé le jeton de recherche du connecteur {connector}. Vérifiez ce jeton (en lecture seule : read:user, ou read_user sur GitLab), ou saisissez l'identifiant numérique du compte.", // lang: fr-ok
  "admin.accounts.refused.proxy":
    "{instance} a répondu par une page de connexion ou une redirection : elle se trouve derrière un proxy d'authentification que la plateforme ne peut pas traverser, si bien que ni la recherche ni la connexion du membre ne peuvent l'atteindre. Saisissez l'identifiant numérique du compte.", // lang: fr-ok
  "admin.accounts.refused.tokenUnusable":
    "Le jeton de recherche du connecteur {connector} est illisible : saisissez-le de nouveau dans Connecteurs.", // lang: fr-ok
  "admin.accounts.declareGesture": "Déclarer le compte de forge {login}", // lang: fr-ok
  "admin.accounts.declareReason":
    "lecture du profil public de {login} pour lier le compte d'un membre", // lang: fr-ok
  "admin.policyCeiling.notObject": "un plafond est un objet JSON", // lang: fr-ok
  "admin.policyCeiling.notJson": "ce n'est pas du JSON", // lang: fr-ok
  "admin.policyCeiling.refused": "refusé", // lang: fr-ok
  "admin.policyCeiling.title": "Plafond des politiques", // lang: fr-ok
  "admin.policyCeiling.setBy": "défini par {who}", // lang: fr-ok
  "admin.policyCeiling.setByOn": "défini par {who} le {date}", // lang: fr-ok
  "admin.policyCeiling.advanced": "Avancé : JSON brut", // lang: fr-ok
  "admin.policyCeiling.rawIntro":
    "Le plafond complet, section réseau comprise. Exemple :", // lang: fr-ok
  "admin.policyCeiling.saveRaw": "Enregistrer le JSON brut", // lang: fr-ok
  "admin.openTokens.title": "Jetons d'enrôlement ouverts", // lang: fr-ok
  "admin.openTokens.intro":
    "Ces jetons peuvent encore enrôler une instance. Chacun ne sert qu'une fois et expire de lui-même ; annulez celui qui ne doit pas servir.", // lang: fr-ok
  "admin.openTokens.token": "Jeton", // lang: fr-ok
  "admin.openTokens.issued": "Émis", // lang: fr-ok
  "admin.openTokens.expires": "Expire", // lang: fr-ok
  "admin.openTokens.actions": "Actions", // lang: fr-ok
  "admin.openTokens.by": "par", // lang: fr-ok
  "admin.openTokens.cancelQuestion":
    "Annuler ce jeton ? Il n'enrôlera plus rien.", // lang: fr-ok
  "admin.openTokens.cancelConfirm": "Oui, annuler le jeton", // lang: fr-ok
  "admin.openTokens.cancel": "Annuler", // lang: fr-ok
  "admin.refusal.connectors": "Connecteurs :", // lang: fr-ok
  "admin.refusal.code": "Code", // lang: fr-ok
  "admin.refusal.outpost": "Avant-poste", // lang: fr-ok
  "admin.refusal.alias": "Alias", // lang: fr-ok
  "admin.refusal.outpostCode": "Le code de l'avant-poste", // lang: fr-ok
  "admin.networkActivity.layer.proxy": "Proxy de sortie", // lang: fr-ok
  "admin.networkActivity.layer.runner": "Exécuteur", // lang: fr-ok
  "admin.networkActivity.layer.broker": "Courtier d'outils", // lang: fr-ok
  "admin.networkActivity.layer.platform": "Plateforme", // lang: fr-ok
  "admin.networkActivity.decision.allowed": "Autorisé", // lang: fr-ok
  "admin.networkActivity.decision.denied": "Refusé", // lang: fr-ok
  "admin.networkActivity.decision.rateLimited": "Ralenti", // lang: fr-ok
  "admin.networkActivity.decision.unreachable": "Injoignable", // lang: fr-ok
  "admin.networkActivity.title": "Activité réseau", // lang: fr-ok
  "admin.networkActivity.refusedOnly": "Refus uniquement", // lang: fr-ok
  "admin.networkActivity.period": "Période", // lang: fr-ok
  "admin.networkActivity.last24h": "Dernières 24 heures", // lang: fr-ok
  "admin.networkActivity.last7d": "7 derniers jours", // lang: fr-ok
  "admin.networkActivity.reading": "l'activité réseau", // lang: fr-ok
  "admin.networkActivity.noneRefused": "Rien n'a été refusé sur cette période.", // lang: fr-ok
  "admin.networkActivity.none": "Aucune activité réseau sur cette période.", // lang: fr-ok
  "admin.networkActivity.host": "Hôte", // lang: fr-ok
  "admin.networkActivity.where": "Où", // lang: fr-ok
  "admin.networkActivity.decision": "Décision", // lang: fr-ok
  "admin.networkActivity.reason": "Motif", // lang: fr-ok
  "admin.networkActivity.count": "Nombre", // lang: fr-ok
  "admin.networkActivity.runs": "Exécutions", // lang: fr-ok
  "admin.networkActivity.projects": "Projets", // lang: fr-ok
  "admin.networkActivity.lastSeen": "Vu en dernier", // lang: fr-ok
  "admin.networkActivity.open": "Ouvrir cet hôte", // lang: fr-ok
  "admin.networkActivity.cut":
    "Seules les {count} lignes les plus récentes sont affichées.", // lang: fr-ok
  "admin.networkActivity.agents": "par {names}", // lang: fr-ok
  "admin.networkActivity.reason.notAllowed": "Aucune liste ne l'ouvre", // lang: fr-ok
  "admin.networkActivity.reason.denied": "Interdit par {pattern}", // lang: fr-ok
  "admin.networkActivity.reason.perHost": "Plus de {count} appels par minute vers cet hôte", // lang: fr-ok
  "admin.networkActivity.reason.port": "Ce port n'est pas ouvert", // lang: fr-ok
  "admin.networkActivity.reason.privateAddress": "Une adresse privée", // lang: fr-ok
  "admin.common.onlyOrgAdmin":
    "Seul un administrateur de l'organisation modifie ce réglage.", // lang: fr-ok
  "admin.personalApps.label": "Applications personnelles", // lang: fr-ok
  "admin.personalApps.intro": "Un membre peut installer une application qui travaille avec son propre compte.", // lang: fr-ok
  "admin.personalApps.option.on": "Autorisées", // lang: fr-ok
  "admin.personalApps.option.off": "Désactivées", // lang: fr-ok
  "admin.personalApps.meaning.on": "Les membres les installent pour eux-mêmes. Chacune n’est lue que par sa personne.", // lang: fr-ok
  "admin.personalApps.meaning.off": "Personne n’en installe, et celles installées ne lisent et n’envoient plus rien. Leurs personnes peuvent les exporter ou les retirer.", // lang: fr-ok
  "admin.mcpWrites.label": "Écritures par jour des assistants d'une personne", // lang: fr-ok
  "admin.mcpWrites.intro":
    "Claude, Cursor ou un autre client écrit ici au nom d'une personne. C'est le nombre d'écritures qu'une personne peut faire en 24 heures, tous ses clients confondus ; au-delà, une écriture est refusée jusqu'à ce que la plus ancienne ait un jour. Un compte machine a sa propre limite.", // lang: fr-ok
  "admin.mcpWrites.invalid": "Un nombre entier de 1 à 10 000.", // lang: fr-ok
  "admin.projectCreation.label": "Qui crée des projets", // lang: fr-ok
  "admin.projectCreation.intro":
    "La personne qui crée un projet en est propriétaire : elle choisit ses connecteurs, ses workflows et ses membres, et peut l'archiver. L'effacement d'un projet reste réservé aux administrateurs.", // lang: fr-ok
  "admin.projectCreation.option.admins": "Les administrateurs", // lang: fr-ok
  "admin.projectCreation.option.members": "Tous les membres", // lang: fr-ok
  "admin.projectCreation.meaning.admins":
    "Un membre demande un projet à un administrateur.", // lang: fr-ok
  "admin.projectCreation.meaning.members":
    "Chaque membre de l'organisation, y compris en simple lecture, peut créer un projet dont il est responsable et le connecter aux dépôts et aux outils que l'organisation a ouverts aux projets.", // lang: fr-ok
  "admin.connectorsEnabling.label": "Qui active les connecteurs", // lang: fr-ok
  "admin.connectorsEnabling.intro":
    "Qui peut activer un connecteur de l'organisation pour un projet.", // lang: fr-ok
  "admin.connectorsEnabling.option.owners": "Responsables de projet", // lang: fr-ok
  "admin.connectorsEnabling.option.administrators": "Administrateurs seulement", // lang: fr-ok
  "admin.connectorsEnabling.meaning.owners":
    "Le responsable d'un projet active les connecteurs que l'organisation propose aux projets.", // lang: fr-ok
  "admin.connectorsEnabling.meaning.administrators":
    "Seul un administrateur de l'organisation active un connecteur pour un projet. Le responsable du projet peut encore le désactiver.", // lang: fr-ok
  "admin.startWorkflows.option.person":
    "Toute personne autorisée à lancer le workflow", // lang: fr-ok
  "admin.startWorkflows.option.bound": "Uniquement via un besoin associé", // lang: fr-ok
  "admin.startWorkflows.meaning.bound":
    "Une discussion ne propose un lancement que via un besoin qu'un administrateur a associé à un workflow.", // lang: fr-ok
  "admin.startWorkflows.meaning.person":
    "Une discussion peut proposer tout workflow que sa personne peut lancer dans le projet, sauf si le workflow se retire des propositions. La personne confirme toujours chaque lancement.", // lang: fr-ok
  "admin.startWorkflows.intro":
    "Indique si une discussion peut proposer de lancer une tâche d'elle-même, ou seulement via les besoins associés à un workflow. Un workflow peut se retirer des propositions avec", // lang: fr-ok
  "admin.startWorkflows.label": "Pour qui une discussion peut lancer", // lang: fr-ok
  "admin.personalAccounts.intro":
    "Indique si l'abonnement IA qu'un membre a connecté dans son compte peut servir à ses propres exécutions dans les projets. Il sert toujours dans son propre espace (Mon espace), et jamais aux exécutions d'une autre personne.", // lang: fr-ok
  "admin.personalAccounts.label": "Comptes personnels dans les projets", // lang: fr-ok
  "admin.personalAccounts.option.off": "Pas dans les projets", // lang: fr-ok
  "admin.personalAccounts.option.unmasked":
    "Dans les projets qui ne masquent rien", // lang: fr-ok
  "admin.personalAccounts.option.every": "Dans tous les projets", // lang: fr-ok
  "admin.personalAccounts.meaning.off":
    "Dans les projets, les exécutions utilisent la passerelle de l'organisation.", // lang: fr-ok
  "admin.personalAccounts.meaning.unmasked":
    "Ces exécutions appellent le fournisseur directement : ni les secrets ni les données personnelles ne sont masqués, et seuls leurs tokens sont comptés, pas l'argent. Les projets qui masquent les uns ou les autres (les secrets le sont par défaut) restent sur la passerelle.", // lang: fr-ok
  "admin.personalAccounts.meaning.every":
    "Ces exécutions appellent le fournisseur directement, sans masquage des secrets ni des données personnelles, y compris dans les projets qui les masquent ; seuls leurs tokens sont comptés, pas l'argent. Un plafond de politique qui exige le masquage les garde sur la passerelle.", // lang: fr-ok
  "admin.artifacts.lead":
    "Les documents, présentations, pages et diagrammes qu’Ask écrit pour les personnes : avec qui ils se partagent, et ce qui s’exécute dans la console.", // lang: fr-ok
  "admin.artifactsSharing.title": "Partage", // lang: fr-ok
  "admin.artifactsSharing.intro":
    "Ce qu’un membre peut partager avec d’autres personnes de l’organisation. Restreindre ce choix arrête aussi ce qui était déjà partagé.", // lang: fr-ok
  "admin.artifactsSharing.label": "Les membres peuvent partager", // lang: fr-ok
  "admin.artifactsSharing.option.all": "Tous les artefacts", // lang: fr-ok
  "admin.artifactsSharing.option.not_restricted":
    "Seulement les versions non restreintes", // lang: fr-ok
  "admin.artifactsSharing.option.off": "Rien", // lang: fr-ok
  "admin.artifactsSharing.meaning.all":
    "Un membre partage n’importe lequel de ses artefacts. Une version écrite après la lecture de contenu restreint par sa discussion n’est partagée qu’après une seconde confirmation qui nomme ses sources restreintes.", // lang: fr-ok
  "admin.artifactsSharing.meaning.not_restricted":
    "Un membre partage un artefact, sauf si la version a été écrite après la lecture de contenu restreint par sa discussion : cette version n’est ni partagée ni lue par quelqu’un d’autre.", // lang: fr-ok
  "admin.artifactsSharing.meaning.off":
    "Personne ne partage d’artefact, et personne ne lit ceux qui étaient déjà partagés.", // lang: fr-ok
  "admin.artifactsSharing.save": "Enregistrer", // lang: fr-ok
  "admin.artifactsSharing.saved": "Partage des artefacts enregistré", // lang: fr-ok
  "admin.artifactsPages.title": "Pages web et diagrammes", // lang: fr-ok
  "admin.artifactsPages.intro":
    "Un tableau de bord, un graphique ou un petit outil écrit par Ask ou par un workflow. Il s’ouvre dans un cadre fermé, qui ne lit ni la session ni la plateforme.", // lang: fr-ok
  "admin.artifactsPages.label": "Ce qui s’exécute dans la console", // lang: fr-ok
  "admin.artifactsPages.option.not_sourced":
    "Exécuter ce qui vient de la seule discussion", // lang: fr-ok
  "admin.artifactsPages.option.all": "Exécuter aussi ce qui vient de sources", // lang: fr-ok
  "admin.artifactsPages.option.off": "Jamais exécutés", // lang: fr-ok
  "admin.artifactsPages.meaning.not_sourced":
    "Une page s’exécute quand une personne le demande et un diagramme est dessiné aussitôt, si leur version n’est tirée que des mots de la discussion : ni connecteur, ni base de connaissances, ni page web, ni ticket, ni fichier. Ce qu’une étape de workflow a écrit compte comme tiré d’une source. Une page tirée de sources s’ouvre quand même, inerte : aucun de ses scripts ne s’exécute, et elle le dit.", // lang: fr-ok
  "admin.artifactsPages.meaning.all":
    "Une page qui s’exécute peut envoyer ce qu’elle montre, et aucun navigateur ne l’empêche : ne choisissez ceci que si ce que contiennent vos connecteurs, vos bases de connaissances et vos tickets peut sortir. Ce qui a été écrit après la lecture de contenu restreint ou d’un fichier ne s’exécute toujours pas.", // lang: fr-ok
  "admin.artifactsPages.meaning.off":
    "Personne n’exécute de page ni ne voit de diagramme dessiné : chacun est montré par sa source et se télécharge.", // lang: fr-ok
  "admin.artifactsPages.reports":
    "Un rapport n’est pas une page écrite par un modèle : la plateforme le dessine à partir de ses chiffres et n’exécute rien qui vienne de lui ; il s’ouvre donc pour qui peut le lire, quel que soit ce choix.", // lang: fr-ok
  "admin.artifactsPages.noHost":
    "Ce déploiement ne déclare pas d’hôte pour les pages (`TRANIBOR_CONTENT_ORIGIN`) : rien ne s’exécute, quel que soit ce choix.", // lang: fr-ok
  "admin.artifactsPages.save": "Enregistrer", // lang: fr-ok
  "admin.artifactsPages.saved": "Enregistré", // lang: fr-ok
  "admin.artifactsRecords.title": "Enregistrements des pages", // lang: fr-ok
  "admin.artifactsRecords.intro":
    "Une page peut garder ce que ses lecteurs y écrivent (une liste, des votes, des notes), dans les collections qu’elle déclare. La console porte chaque lecture et chaque écriture pour le lecteur, avec ses droits.", // lang: fr-ok
  "admin.artifactsRecords.label": "Les pages atteignent leurs enregistrements", // lang: fr-ok
  "admin.artifactsRecords.option.off": "Non", // lang: fr-ok
  "admin.artifactsRecords.option.on": "Oui", // lang: fr-ok
  "admin.artifactsRecords.meaning.off":
    "Les pages s’exécutent comme aujourd’hui et ne gardent rien : chacune dit que les enregistrements ne sont pas disponibles ici.", // lang: fr-ok
  "admin.artifactsRecords.meaning.on":
    "Une page qui déclare des enregistrements les atteint, pour son propriétaire dès qu’il l’ouvre, et pour ses lecteurs une fois que le propriétaire a ouvert cette version.", // lang: fr-ok
  "admin.artifactsRecords.risk":
    "Ce que cela laisse ouvert : une page qui s’exécute peut envoyer ce qu’elle détient par un canal de données WebRTC, qu’aucun navigateur ne bloque encore. Une page avec des enregistrements détient ce que ses lecteurs ont écrit. Activez ceci seulement si ce qu’ils écrivent dans les pages peut sortir.", // lang: fr-ok
  "admin.artifactsRecords.save": "Enregistrer", // lang: fr-ok
  "admin.artifactsRecords.saved": "Enregistré", // lang: fr-ok
  "admin.toolScripts.option.default": "Valeur par défaut du déploiement", // lang: fr-ok
  "admin.toolScripts.option.enabled": "Activés", // lang: fr-ok
  "admin.toolScripts.option.disabled": "Désactivés", // lang: fr-ok
  "admin.toolScripts.meaning.enabled":
    "Chaque projet dont la politique les propose (tools.scripts: offer) les obtient, sauf si le plafond des politiques les interdit.", // lang: fr-ok
  "admin.toolScripts.meaning.disabled":
    "Aucune exécution de cette organisation ne les obtient, quoi que dise la politique d'un projet.", // lang: fr-ok
  "admin.toolScripts.meaning.default":
    "L'organisation suit la valeur par défaut du déploiement, fixée par son opérateur (désactivée sauf activation) ; cette page ne la voit pas.", // lang: fr-ok
  "admin.toolScripts.title": "Scripts d'outils", // lang: fr-ok
  "admin.toolScripts.intro":
    "Indique si les agents de cette organisation peuvent aussi appeler les outils de leur exécution depuis un script qu'ils écrivent, via la passerelle d'outils de l'exécuteur, et ne lire que ce que le script affiche. Chaque appel est gouverné comme un appel du modèle lui-même.", // lang: fr-ok
  "admin.toolScripts.operatorBrake":
    "L'opérateur du déploiement peut toujours les refuser à toutes les organisations", // lang: fr-ok
  "admin.groups.leadBefore": "Un workflow adresse une étape à un groupe", // lang: fr-ok
  "admin.groups.leadAfter":
    ", l'approbation d'une action nomme les groupes qui peuvent décider. Un groupe de {org} y compte pour chacun de ses membres, comme les groupes que le fournisseur d'identité transmet à la connexion.", // lang: fr-ok
  "admin.groups.reading": "les groupes", // lang: fr-ok
  "admin.groups.emptyTitle": "Aucun groupe pour l'instant", // lang: fr-ok
  "admin.groups.emptyManage":
    "Créez-en un avec « Nouveau groupe », puis ajoutez-y des membres de l'organisation.", // lang: fr-ok
  "admin.groups.emptyRead": "Un administrateur de l'organisation les crée.", // lang: fr-ok
  "admin.groups.title": "Groupes", // lang: fr-ok
  "admin.groups.group": "Groupe", // lang: fr-ok
  "admin.groups.source": "Origine", // lang: fr-ok
  "admin.groups.members": "Membres", // lang: fr-ok
  "admin.groups.description": "Description", // lang: fr-ok
  "admin.groups.newTitle": "Nouveau groupe", // lang: fr-ok
  "admin.groups.slug": "Identifiant", // lang: fr-ok
  "admin.groups.slugHint":
    "Ce qu'un workflow nomme : lettres minuscules, chiffres et tirets.", // lang: fr-ok
  "admin.groups.slugError":
    "Une lettre minuscule d'abord, puis des lettres minuscules, chiffres et tirets : de 2 à 63 caractères.", // lang: fr-ok
  "admin.groups.name": "Nom", // lang: fr-ok
  "admin.groups.nameHint":
    "Ce que lisent les personnes ; l'identifiant s'il est laissé vide.", // lang: fr-ok
  "admin.groups.create": "Créer le groupe", // lang: fr-ok
  "admin.groups.search": "Rechercher un groupe", // lang: fr-ok
  "admin.groups.delete": "Supprimer", // lang: fr-ok
  "admin.groups.deleteQuestion":
    "Supprimer {n} groupe(s) : {names} ? Les étapes et les approbations qui les nomment n’y trouvent plus personne.", // lang: fr-ok
  "admin.groups.slugReserved":
    "« new » est l’adresse de cette page : choisissez un autre slug.", // lang: fr-ok
  "admin.groups.back": "Retour aux groupes", // lang: fr-ok
  "admin.groups.forbidden": "Seul un administrateur de {org} crée ses groupes.", // lang: fr-ok
  "admin.egressProvider.refused": "la demande a été refusée", // lang: fr-ok
  "admin.group.reading": "le groupe", // lang: fr-ok
  "admin.group.scimTitle": "Ce groupe vient du fournisseur d'identité", // lang: fr-ok
  "admin.group.scimBody":
    "Son nom et ses membres sont transmis par le fournisseur d'identité via SCIM, et modifiés là-bas. Il est en lecture seule ici.", // lang: fr-ok
  "admin.group.readingMembers": "les membres", // lang: fr-ok
  "admin.group.inWorkflow": "Dans un workflow", // lang: fr-ok
  "admin.group.edit": "Modifier", // lang: fr-ok
  "admin.group.deleteQuestion":
    "Supprimer {slug} ? Ses membres le quittent, et un workflow qui le nomme affiche de nouveau un avertissement, sauf si le fournisseur d'identité transmet ce groupe.", // lang: fr-ok
  "admin.group.deleteConfirm": "Supprimer le groupe", // lang: fr-ok
  "admin.group.delete": "Supprimer", // lang: fr-ok
  "admin.group.save": "Enregistrer", // lang: fr-ok
  "admin.group.emptyTitle": "Personne dans ce groupe", // lang: fr-ok
  "admin.group.empty":
    "Une étape qui lui est adressée attend un administrateur de l'organisation jusqu'à ce que quelqu'un en fasse partie.", // lang: fr-ok
  "admin.group.person": "Personne", // lang: fr-ok
  "admin.group.addedBy": "Ajouté par", // lang: fr-ok
  "admin.group.remove": "Retirer", // lang: fr-ok
  "admin.group.removeWho": "Retirer {email}", // lang: fr-ok
  "admin.group.addTitle": "Ajouter un membre", // lang: fr-ok
  "admin.group.searchPlaceholder": "adresse e-mail", // lang: fr-ok
  "admin.group.memberOfOrg": "Membre de l'organisation", // lang: fr-ok
  "admin.group.add": "Ajouter au groupe", // lang: fr-ok
  "admin.egressModal.honest":
    "Tranibor ne peut pas modifier la politique réseau du cluster : il ne détient aucun accès au dépôt de la plateforme et ne doit pas en détenir.", // lang: fr-ok
  "admin.egressModal.title": "Accès réseau nécessaire", // lang: fr-ok
  "admin.egressModal.introGestureOne":
    "Pour {gesture}, Tranibor doit appeler l'hôte ci-dessous depuis ses propres pods. Une organisation autorise d'abord chacun d'eux.", // lang: fr-ok
  "admin.egressModal.introGestureMany":
    "Pour {gesture}, Tranibor doit appeler les hôtes ci-dessous depuis ses propres pods. Une organisation autorise d'abord chacun d'eux.", // lang: fr-ok
  "admin.egressModal.introOne":
    "Pour cela, Tranibor doit appeler l'hôte ci-dessous depuis ses propres pods. Une organisation autorise d'abord chacun d'eux.", // lang: fr-ok
  "admin.egressModal.introMany":
    "Pour cela, Tranibor doit appeler les hôtes ci-dessous depuis ses propres pods. Une organisation autorise d'abord chacun d'eux.", // lang: fr-ok
  "admin.egressModal.calledBy": "appelé par {family}", // lang: fr-ok
  "admin.egressModal.thisOrg": "Cette organisation :", // lang: fr-ok
  "admin.egressModal.platformNetwork": "Le réseau de la plateforme :", // lang: fr-ok
  "admin.egressModal.onlyAdmin": "Seul un administrateur peut l'autoriser.", // lang: fr-ok
  "admin.egressModal.noAdmin":
    "Aucun administrateur n'est indiqué : demandez à la personne qui gère cette organisation.", // lang: fr-ok
  "admin.egressModal.askThem":
    "Demandez-leur ci-dessous : la demande attend dans leur boîte de réception, et vous réessayez une fois qu'elle est approuvée.", // lang: fr-ok
  "admin.egressModal.platformChange": "Modification de la plateforme", // lang: fr-ok
  "admin.egressModal.untilApplied":
    "Tant que l'équipe plateforme n'a pas appliqué cette modification, les appels vers {hosts} seront refusés par le réseau.", // lang: fr-ok
  "admin.egressModal.noTemplate":
    "Ce déploiement ne fournit aucun modèle pour cette modification : demandez à l'équipe plateforme d'ouvrir {hosts}.", // lang: fr-ok
  "admin.egressModal.allow": "Autoriser et continuer", // lang: fr-ok
  "admin.egressModal.ask": "Demander à un administrateur", // lang: fr-ok
  "admin.egressModal.appliedBy":
    "Appliqué par {owner} — pour {host} ({family}) :", // lang: fr-ok
  "admin.egressModal.copied": "Copié", // lang: fr-ok
  "admin.egressModal.copy": "Copier la modification", // lang: fr-ok
  "admin.egressModal.openIssue": "Ouvrir un ticket prérempli", // lang: fr-ok
  "admin.statements.title": "Comment {operation} est livrée", // lang: fr-ok
  "admin.statements.saysNeither":
    "Ne dit ni l'un ni l'autre : elle reste interdite", // lang: fr-ok
  "admin.statements.both": "Les deux sont déclarés", // lang: fr-ok
  "admin.statements.takesKey": "Prend la clé", // lang: fr-ok
  "admin.statements.doubtAccepted": "Doute accepté", // lang: fr-ok
  "admin.statements.intro":
    "Une écriture via un avant-poste est livrée au plus une fois : quand l'instance qui l'a prise ne répond jamais, personne ne sait si elle a été faite. Elle n'est ouverte ({allowed} ou {approval}) que si sa règle dit l'une de deux choses ; le silence n'ouvre rien.", // lang: fr-ok
  "admin.statements.keyLabel":
    "Elle prend la clé d'idempotence de la plateforme ({code})", // lang: fr-ok
  "admin.statements.keyHelp":
    "L'outil a un argument `action_key` et rend inoffensif un appel qui arrive deux fois avec la même clé. Tranibor le remplit ; après un doute, l'écriture peut être livrée de nouveau avec la même clé. Tranibor ne vérifie pas que le serveur la respecte.", // lang: fr-ok
  "admin.statements.keyClosed":
    "Le schéma d'entrée de l'outil n'a pas d'argument `action_key` : la plateforme ne peut pas lui en fournir.", // lang: fr-ok
  "admin.statements.doubtLabel":
    "Une issue incertaine est acceptée pour elle, explicitement ({code})", // lang: fr-ok
  "admin.statements.doubtHelp":
    "Une action qui l'appelle peut se terminer en {code} : jamais rejouée, jamais compensée automatiquement. Une personne vérifie le système derrière l'avant-poste.", // lang: fr-ok
  "admin.statements.set": "Définir", // lang: fr-ok
  "admin.statements.alsoSent":
    "Envoyé aussi avec la prochaine politique qui l'ouvre.", // lang: fr-ok
  "admin.common.reading": "Lecture…", // lang: fr-ok
  "admin.calls.serverError": ", le serveur a répondu une erreur", // lang: fr-ok
  "admin.calls.title": "Appels récents", // lang: fr-ok
  "admin.calls.state": "État", // lang: fr-ok
  "admin.calls.any": "Tous", // lang: fr-ok
  "admin.calls.intro":
    "Empreintes uniquement : la plateforme ne conserve ni les arguments ni le résultat d'un appel. L'empreinte des arguments est celle qu'écrit le journal d'audit de l'avant-poste, ce qui permet de comparer les deux.", // lang: fr-ok
  "admin.calls.noneInState": "Aucun appel dans cet état.", // lang: fr-ok
  "admin.calls.none":
    "Aucun appel n'a encore été acheminé vers cet avant-poste.", // lang: fr-ok
  "admin.calls.when": "Quand", // lang: fr-ok
  "admin.calls.call": "Appel", // lang: fr-ok
  "admin.calls.endpoint": "Point d'accès", // lang: fr-ok
  "admin.calls.connector": "Connecteur", // lang: fr-ok
  "admin.calls.outcome": "Issue ou refus", // lang: fr-ok
  "admin.calls.arguments": "Arguments", // lang: fr-ok
  "admin.calls.result": "Résultat", // lang: fr-ok
  "admin.calls.for": "Pour", // lang: fr-ok
  "admin.calls.write": "Écriture", // lang: fr-ok
  "admin.calls.older": "Appels plus anciens", // lang: fr-ok
  "admin.networkCeiling.nameOne":
    "Indiquez au moins un hôte autorisé, ou choisissez « Aucun plafond » ou « Tout hôte public ».", // lang: fr-ok
  "admin.networkCeiling.title": "Ce que les agents peuvent joindre", // lang: fr-ok
  "admin.networkCeiling.intro":
    "Ce que les agents de {org} peuvent joindre sur internet. Un projet et un agent ne peuvent que le restreindre. Un nom d'hôte couvre ses sous-domaines ; {wildcard} ne couvre que les sous-domaines.", // lang: fr-ok
  "admin.networkCeiling.allowed": "Hôtes autorisés", // lang: fr-ok
  "admin.networkCeiling.noCap": "Aucun plafond", // lang: fr-ok
  "admin.networkCeiling.noCapHint":
    "Les projets choisissent leurs propres hôtes.", // lang: fr-ok
  "admin.networkCeiling.any": "Tout hôte public", // lang: fr-ok
  "admin.networkCeiling.anyHint":
    "Tout nom d'hôte public ; les hôtes interdits ci-dessous s'appliquent toujours.", // lang: fr-ok
  "admin.networkCeiling.listed": "Uniquement ces hôtes", // lang: fr-ok
  "admin.networkCeiling.listedHint":
    "Projets et agents restent dans cette liste.", // lang: fr-ok
  "admin.networkCeiling.onePerLine": "Un par ligne.", // lang: fr-ok
  "admin.networkCeiling.denied": "Hôtes interdits", // lang: fr-ok
  "admin.networkCeiling.deniedHint":
    "Un par ligne. Aucune exécution ne les joint, quoi que dise un projet ou un agent.", // lang: fr-ok
  "admin.networkCeiling.perHost": "Requêtes par minute, par hôte", // lang: fr-ok
  "admin.networkCeiling.perHostHint":
    "Comptées sur toute l'organisation. Vide : aucun plafond.", // lang: fr-ok
  "admin.networkCeiling.perRun": "Requêtes par minute, par exécution", // lang: fr-ok
  "admin.networkCeiling.perRunHint": "Vide : aucun plafond.", // lang: fr-ok
  "admin.networkCeiling.webTools": "Outils web intégrés", // lang: fr-ok
  "admin.networkCeiling.webToolsHint":
    "Les WebFetch et WebSearch propres à la CLI de l'agent.", // lang: fr-ok
  "admin.networkCeiling.inherit": "Hériter (les projets décident)", // lang: fr-ok
  "admin.networkCeiling.allow": "Autoriser", // lang: fr-ok
  "admin.networkCeiling.deny": "Interdire", // lang: fr-ok
  "admin.networkCeiling.contact": "Contact dans le User-Agent", // lang: fr-ok
  "admin.networkCeiling.contactHint":
    "Une adresse ou une page où les opérateurs d'un site peuvent vous joindre.", // lang: fr-ok
  "admin.networkCeiling.save": "Enregistrer l'accès réseau", // lang: fr-ok
  "admin.networkCeiling.saved": "Accès réseau enregistré", // lang: fr-ok
  "admin.networkCeiling.summaryAllowed": "Hôtes autorisés : {count}", // lang: fr-ok
  "admin.networkCeiling.summaryDenied": "hôtes interdits : {count}", // lang: fr-ok
  "admin.networkCeiling.summaryPerHost": "{count}/min par hôte", // lang: fr-ok
  "admin.networkCeiling.summaryPerRun": "{count}/min par exécution", // lang: fr-ok
  "admin.networkCeiling.summaryToolsAllowed": "outils web intégrés autorisés", // lang: fr-ok
  "admin.networkCeiling.summaryToolsDenied": "outils web intégrés interdits", // lang: fr-ok
  "admin.gatewayKeys.title": "Clés de passerelle", // lang: fr-ok
  "admin.gatewayKeys.filterKeys": "Filtrer les clés", // lang: fr-ok
  "admin.gatewayKeys.placeholder": "Clé, exécution ou projet", // lang: fr-ok
  "admin.gatewayKeys.filterState": "Filtrer par état", // lang: fr-ok
  "admin.gatewayKeys.allStates": "Tous les états", // lang: fr-ok
  "admin.gatewayKeys.active": "Active", // lang: fr-ok
  "admin.gatewayKeys.revoked": "Révoquée", // lang: fr-ok
  "admin.gatewayKeys.filter": "Filtrer", // lang: fr-ok
  "admin.gatewayKeys.reading": "Lecture des clés…", // lang: fr-ok
  "admin.gatewayKeys.noMatch": "Aucune clé ne correspond à ce filtre", // lang: fr-ok
  "admin.gatewayKeys.none": "Aucune clé de passerelle", // lang: fr-ok
  "admin.gatewayKeys.key": "Clé", // lang: fr-ok
  "admin.gatewayKeys.run": "Exécution", // lang: fr-ok
  "admin.gatewayKeys.project": "Projet", // lang: fr-ok
  "admin.gatewayKeys.spent": "Dépensé / budget", // lang: fr-ok
  "admin.gatewayKeys.created": "Créée", // lang: fr-ok
  "admin.gatewayKeys.noBudget": "sans budget", // lang: fr-ok
  "admin.enrol.title": "Enrôler une instance", // lang: fr-ok
  "admin.enrol.intro":
    "Une instance est une copie du programme {program}, avec des clés qu'elle crée sur sa propre machine. Elle s'enrôle avec un jeton à usage unique valable 15 minutes, et ne reçoit rien tant que vous ne l'avez pas approuvée d'après son empreinte.", // lang: fr-ok
  "admin.enrol.unavailable": "Aucun jeton d'enrôlement ne peut être émis", // lang: fr-ok
  "admin.enrol.creating": "Création du jeton…", // lang: fr-ok
  "admin.enrol.create": "Créer un jeton d'enrôlement", // lang: fr-ok
  "admin.enrol.copyNow":
    "Copiez dès maintenant ce qui suit : le jeton ne sera plus affiché.", // lang: fr-ok
  "admin.enrol.expiresIn": "({relative}), et il ne sert qu'une fois", // lang: fr-ok
  "admin.enrol.origin": "Origine de la porte", // lang: fr-ok
  "admin.enrol.noOrigin":
    "Ce déploiement n'en déclare aucune : demandez à son opérateur.", // lang: fr-ok
  "admin.enrol.keys": "Clés à épingler", // lang: fr-ok
  "admin.enrol.signsNow": "signe actuellement", // lang: fr-ok
  "admin.enrol.announced": "annoncée pour une rotation", // lang: fr-ok
  "admin.enrol.step1":
    "1. Dans le fichier de politique de l'avant-poste ({file} par défaut), avant le démarrage du programme :", // lang: fr-ok
  "admin.enrol.step2":
    "2. Sur la machine de l'avant-poste, avant l'expiration du jeton :", // lang: fr-ok
  "admin.enrol.step3":
    "3. La commande affiche l'empreinte de la clé de signature de l'instance. L'instance apparaît alors ci-dessus en attente : approuvez-la uniquement si l'empreinte qui y figure est celle qui a été affichée.", // lang: fr-ok
  "admin.install.title": "Installer le démon", // lang: fr-ok
  "admin.install.summary":
    "Ce qu'il faut télécharger et lancer dans votre réseau, avant de créer un jeton", // lang: fr-ok
  "admin.install.again": "Comment installer le démon (pour une autre instance)", // lang: fr-ok
  "admin.install.intro":
    "L'avant-poste est le programme {program}, lancé dans votre propre réseau : il ne fait qu'appeler la porte ci-dessous et n'ouvre aucun port. Installez-le et donnez-lui sa politique d'abord ; créez ensuite un jeton d'enrôlement, valable 15 minutes, et transmettez-le au démon.", // lang: fr-ok
  "admin.install.image": "Image de conteneur", // lang: fr-ok
  "admin.install.chart": "Chart Helm", // lang: fr-ok
  "admin.install.chartVersion": "version {version}, celle de la plateforme", // lang: fr-ok
  "admin.install.notARelease":
    "cette plateforme n'est pas une version publiée : utilisez le numéro d'une version publiée", // lang: fr-ok
  "admin.install.noBinary":
    "Ce sont les deux artefacts que publie chaque version, signés. Il n'y a ni binaire autonome ni paquet à télécharger : le démon tourne dans cette image, sous Kubernetes ou sous Docker.", // lang: fr-ok
  "admin.install.helmTitle": "Sur Kubernetes (Helm)", // lang: fr-ok
  "admin.install.helmValues":
    "1. Enregistrez dans un fichier les valeurs du chart, avec la porte et les clés de cet avant-poste :", // lang: fr-ok
  "admin.install.helmInstall":
    "2. Installez le chart. Son conteneur d'enrôlement attend le jeton que vous créerez ci-dessous :", // lang: fr-ok
  "admin.install.dockerTitle":
    "Avec Docker, sans Kubernetes (Compose et systemd)", // lang: fr-ok
  "admin.install.dockerSupported":
    "Un mode pris en charge : le fichier compose et l'unité de service de la version, sur une machine Linux avec Docker et systemd. Docker n'a pas de NetworkPolicy : c'est le pare-feu de la machine qui limite les connexions du conteneur.", // lang: fr-ok
  "admin.install.dockerDirectory":
    "1. En tant que root, créez le répertoire de l'installation, et celui des identifiants pour l'utilisateur du conteneur :", // lang: fr-ok
  "admin.install.dockerCompose":
    "2. Enregistrez le fichier compose de la version sous {file} :", // lang: fr-ok
  "admin.install.show": "Afficher {file}", // lang: fr-ok
  "admin.install.dockerPolicy":
    "3. Enregistrez le fichier de politique, avec la porte et les clés de cet avant-poste, sous {file} :", // lang: fr-ok
  "admin.install.dockerDigest":
    "4. Vérifiez la signature de l'image de la version, puis écrivez le digest affiché (sha256:…) dans {file} :", // lang: fr-ok
  "admin.install.dockerUnit":
    "5. Enregistrez l'unité de service sous {file}, puis rechargez systemd et activez-la (les commandes de l'étape 1). Elle démarre dès que la carte du jeton ci-dessous lui a donné un jeton.", // lang: fr-ok
  "admin.install.next":
    "Ajoutez ensuite vos serveurs MCP sous endpoints, redémarrez le démon, et déclarez un connecteur sur cet avant-poste pour chaque alias.", // lang: fr-ok
  "admin.install.guide":
    "Le guide de l'opérateur d'avant-poste : règle de pare-feu, fichier de politique, mises à jour", // lang: fr-ok
  "admin.enrol.withHelm": "Sur Kubernetes, avec le chart installé ci-dessus :", // lang: fr-ok
  "admin.enrol.withDocker":
    "Avec Docker et systemd, l'unité installée ci-dessus (le jeton va dans un fichier que seul root lit) :", // lang: fr-ok
  "admin.enrol.installed": "Avec le démon déjà installé sur la machine :", // lang: fr-ok
  "admin.enrol.done": "Terminé, masquer le jeton", // lang: fr-ok
  "admin.enrol.cancelQuestion":
    "Annuler ce jeton ? Il n'enrôlera plus rien. Un jeton qui a déjà enrôlé une instance n'est pas annulé : révoquez plutôt cette instance.", // lang: fr-ok
  "admin.enrol.cancel": "Annuler le jeton", // lang: fr-ok
  "admin.organisation.slugInvalid":
    "Un identifiant se compose de lettres minuscules, de chiffres et de tirets, et commence par une lettre ou un chiffre.", // lang: fr-ok
  "admin.organisation.slugSame": "C'est déjà l'identifiant.", // lang: fr-ok
  "admin.organisation.title": "Organisation", // lang: fr-ok
  "admin.organisation.displayName": "Nom affiché", // lang: fr-ok
  "admin.organisation.currency": "Devise", // lang: fr-ok
  "admin.organisation.rate": "Taux déclaré (1 USD = … {currency})", // lang: fr-ok
  "admin.organisation.rateNote":
    "Les dépenses sont mesurées en USD et restent en USD dans le registre. En {currency}, elles sont affichées converties à ce taux, que l'organisation déclare ; les budgets restent en USD.", // lang: fr-ok
  "admin.organisation.rateNoteSet":
    "Les dépenses sont mesurées en USD et restent en USD dans le registre. En {currency}, elles sont affichées converties à ce taux, que l'organisation déclare (fixé le {date}) ; les budgets restent en USD.", // lang: fr-ok
  "admin.organisation.slugLine":
    "Identifiant {slug} — utilisé dans chaque URL, adresse MCP et groupe du fournisseur d'identité.", // lang: fr-ok
  "admin.organisation.slugQuestion":
    "Changer l'identifiant de {slug} ? Tout ce qui le désigne par son identifiant cesse de fonctionner jusqu'à sa mise à jour : les URL de la console déjà copiées, les adresses MCP {mcp}, les adresses A2A {a2a}, les groupes du fournisseur d'identité {idp} et les profils de la CLI {cli}. Les projets, les membres, les jetons et les mémoires globales suivent. Saisissez le nouvel identifiant pour confirmer.", // lang: fr-ok
  "admin.organisation.changeSlug": "Changer l'identifiant", // lang: fr-ok
  "admin.organisation.newSlug": "Nouvel identifiant", // lang: fr-ok
  "admin.outposts.lead":
    "Un avant-poste est un lieu de {org} que la plateforme ne peut pas joindre, par exemple un réseau derrière un pare-feu. Un petit programme installé là-bas ouvre lui-même chaque connexion, prend les appels d'outils qui lui sont acheminés et y répond ; la plateforme ne s'y connecte jamais. Une organisation qui exploite déjà une passerelle MCP joignable par la plateforme n'en a pas besoin.", // lang: fr-ok
  "admin.outposts.reading": "les avant-postes", // lang: fr-ok
  "admin.outposts.switchedOff": "Les avant-postes sont désactivés", // lang: fr-ok
  "admin.outposts.emptyTitle": "Aucun avant-poste pour l'instant", // lang: fr-ok
  "admin.outposts.empty":
    "Créez-en un avec « Nouvel avant-poste », puis enrôlez sa première instance avec un jeton.", // lang: fr-ok
  "admin.outposts.title": "Avant-postes", // lang: fr-ok
  "admin.outposts.status": "Statut", // lang: fr-ok
  "admin.outposts.instances": "Instances", // lang: fr-ok
  "admin.outposts.presence": "Présence", // lang: fr-ok
  "admin.outposts.endpoints": "Points d'accès", // lang: fr-ok
  "admin.outposts.connectors": "Connecteurs", // lang: fr-ok
  "admin.outposts.approvedOne": "{count} approuvée", // lang: fr-ok
  "admin.outposts.approvedMany": "{count} approuvées", // lang: fr-ok
  "admin.outposts.pending": "{count} en attente", // lang: fr-ok
  "admin.outposts.revokedOne": "{count} révoquée", // lang: fr-ok
  "admin.outposts.revokedMany": "{count} révoquées", // lang: fr-ok
  "admin.outposts.newTitle": "Nouvel avant-poste", // lang: fr-ok
  "admin.outposts.slugHint":
    "Ce par quoi les connecteurs acheminent : lettres minuscules, chiffres et tirets.", // lang: fr-ok
  "admin.outposts.slugError":
    "Lettres minuscules, chiffres et tirets, 63 au plus, sans tiret au début.", // lang: fr-ok
  "admin.outposts.create": "Créer l'avant-poste", // lang: fr-ok
  "admin.outposts.search": "Rechercher un avant-poste", // lang: fr-ok
  "admin.outposts.deleteManyQuestion":
    "Supprimer ces {n} avant-postes ? Leurs instances, la mémoire de leurs clés et ce qui reste de leurs appels partent avec eux, et rien ne revient. Un avant-poste se supprime une fois révoqué et quand aucun connecteur n’y passe plus.", // lang: fr-ok
  "admin.outposts.back": "Retour aux avant-postes", // lang: fr-ok
  "admin.connectorFields.notForTools": "non activé pour les outils", // lang: fr-ok
  "admin.connectorFields.revoked": "révoqué", // lang: fr-ok
  "admin.connectorFields.createInOutposts": "En créer un dans Avant-postes", // lang: fr-ok
  "admin.connectorFields.empty":
    "Un connecteur d'avant-poste achemine vers un avant-poste de {org} : créez d'abord l'avant-poste.", // lang: fr-ok
  "admin.connectorFields.noUrl":
    "Ni URL ni secret : l'adresse du serveur et son identifiant sont écrits dans le fichier de politique de l'avant-poste, jamais dans Tranibor.", // lang: fr-ok
  "admin.connectorFields.outpostHint":
    "Un avant-poste de cette organisation, activé pour les outils.", // lang: fr-ok
  "admin.connectorFields.notAnOutpost": "{slug} — pas un avant-poste de {org}", // lang: fr-ok
  "admin.connectorFields.endpoint": "Point d'accès", // lang: fr-ok
  "admin.connectorFields.endpointHint":
    "Les alias qu'annoncent les instances de {slug}, d'après son fichier de politique.", // lang: fr-ok
  "admin.connectorFields.notAnnounced": "{endpoint} — non annoncé actuellement", // lang: fr-ok
  "admin.connectorFields.noAnnounced":
    "Aucune instance de {slug} n'annonce encore de point d'accès : saisissez l'alias tel que son fichier de politique l'écrit.", // lang: fr-ok
  "admin.connectorFields.chooseFirst":
    "Choisissez d'abord l'avant-poste : ses instances annoncent les alias parmi lesquels choisir.", // lang: fr-ok
  "admin.connectorFields.timeout": "Délai d'expiration (secondes)", // lang: fr-ok
  "admin.connectorFields.between": "Entre {min} et {max}", // lang: fr-ok
  "admin.connectorFields.seconds": "Secondes", // lang: fr-ok
  "admin.connectorFields.fallback": ", {fallback} si laissé vide", // lang: fr-ok
  "admin.connectorFields.timeoutRest":
    ". Il borne l'appel entier : l'attente qu'une instance le prenne, puis la réponse du serveur.", // lang: fr-ok
  "admin.proxy.title": "Proxy sortant", // lang: fr-ok
  "admin.proxy.summaryNone": "Non configuré", // lang: fr-ok
  "admin.proxy.summaryOff": "{endpoint}, désactivé", // lang: fr-ok
  "admin.proxy.intro":
    "Un seul proxy pour la recherche et la lecture web de {org}. Lorsqu'il est activé pour un type de trafic, ce trafic passe par lui ou pas du tout : un proxy injoignable est une erreur, jamais un appel direct. La cible reste vérifiée par rapport à l'accès réseau de l'organisation. Les exécutions d'agents ne sont pas concernées.", // lang: fr-ok
  "admin.proxy.enabled": "Activé", // lang: fr-ok
  "admin.proxy.endpointHint": "hôte:port, sans schéma ni identifiants.", // lang: fr-ok
  "admin.proxy.scheme": "Schéma", // lang: fr-ok
  "admin.proxy.schemeHint":
    "Le protocole parlé avec le proxy ; une cible https passe par CONNECT.", // lang: fr-ok
  "admin.proxy.username": "Nom d'utilisateur", // lang: fr-ok
  "admin.proxy.usernameHint":
    "Les options du fournisseur, comme un pays ou une session persistante, vont dans le nom d'utilisateur, selon la documentation de votre fournisseur (par exemple user-…-country-fr-session-…). Tranibor ne les construit pas.", // lang: fr-ok
  "admin.proxy.tooLong": "512 caractères au plus.", // lang: fr-ok
  "admin.proxy.password": "Mot de passe", // lang: fr-ok
  "admin.proxy.passwordKeep":
    "Laissez vide pour conserver le mot de passe enregistré. Saisi une fois, scellé dans le coffre de secrets, plus jamais affiché.", // lang: fr-ok
  "admin.proxy.passwordFirst":
    "Obligatoire la première fois. Saisi une fois, scellé dans le coffre de secrets, plus jamais affiché.", // lang: fr-ok
  "admin.proxy.set": "défini", // lang: fr-ok
  "admin.proxy.appliesTo": "S'applique à", // lang: fr-ok
  "admin.proxy.chooseKind": "Choisissez au moins un type de trafic.", // lang: fr-ok
  "admin.proxy.save": "Enregistrer le proxy sortant", // lang: fr-ok
  "admin.proxy.testTitle":
    "Teste le proxy enregistré, pas le formulaire non enregistré", // lang: fr-ok
  "admin.proxy.testing": "Test en cours…", // lang: fr-ok
  "admin.proxy.test": "Tester le proxy", // lang: fr-ok
  "admin.proxy.removeQuestion":
    "Supprimer le proxy sortant et son mot de passe scellé ? La recherche et la lecture web repassent en direct, et le mot de passe ne revient pas.", // lang: fr-ok
  "admin.proxy.removeConfirm": "Supprimer le proxy", // lang: fr-ok
  "admin.proxy.saved": "Proxy sortant enregistré", // lang: fr-ok
  "admin.proxy.unknown": "inconnu", // lang: fr-ok
  "admin.proxy.testOk": "IP de sortie {ip}, pays {country}, {elapsed} ms", // lang: fr-ok
  "admin.proxy.testFailed": "Échec du test après {elapsed} ms : {reason}", // lang: fr-ok
  "admin.proxy.noReason": "aucun motif donné", // lang: fr-ok
  "admin.proxy.remove": "Supprimer", // lang: fr-ok
  "admin.platform.executor.agentSandbox":
    "Un pod bac à sable jetable par étape, sur le cluster (le choix par défaut d'un vrai déploiement).", // lang: fr-ok
  "admin.platform.executor.k8sJob":
    "Un Job Kubernetes par étape, dans l'espace de noms de l'exécuteur.", // lang: fr-ok
  "admin.platform.executor.tekton":
    "Un PipelineRun Tekton par étape, là où Tekton est installé.", // lang: fr-ok
  "admin.platform.executor.aca": "Un job Azure Container Apps par étape.", // lang: fr-ok
  "admin.platform.executor.localDocker":
    "Un conteneur sur le Docker du worker lui-même, pour l'installation locale.", // lang: fr-ok
  "admin.platform.executor.outpost":
    "Runner personnel : la machine d'une personne exécute les exécutions de cette personne, par la porte des outposts.", // lang: fr-ok
  "admin.platform.needs.agentSandbox":
    "Nécessite l'opérateur kubernetes-sigs/agent-sandbox sur le cluster.", // lang: fr-ok
  "admin.platform.needs.tekton": "Nécessite Tekton Pipelines sur le cluster.", // lang: fr-ok
  "admin.platform.needs.aca":
    "Nécessite un environnement Azure Container Apps.", // lang: fr-ok
  "admin.platform.needs.localDocker":
    "Uniquement pour l'installation locale (docker compose).", // lang: fr-ok
  "admin.platform.backendsTitle": "Agents de code (backends)", // lang: fr-ok
  "admin.platform.backendsIntro":
    "Un backend est la CLI d'agent de code que fournit l'image de l'exécuteur et qui exécute une étape d'agent (voir {link}).", // lang: fr-ok
  "admin.platform.actorLink": "Acteur dans les concepts", // lang: fr-ok
  "admin.platform.backendsNote":
    "Un interrupteur pour toute la plateforme : un backend désactivé n'exécute aucune étape, nulle part. Celui d'un projet se choisit dans le projet, Paramètres, Agents et modèles : son moteur par défaut, et ceux qu'il autorise (un seul coché est le seul à s'exécuter). La version d'un agent ou une étape de workflow peut en nommer un autre parmi eux. {env} et {chart} (chart) ne remplissent que les nouveaux projets.", // lang: fr-ok
  "admin.platform.readingBackends": "les backends d'agents", // lang: fr-ok
  "admin.platform.noBackend": "Aucun backend enregistré", // lang: fr-ok
  "admin.platform.executorsTitle":
    "Exécuteurs (où s'exécutent les étapes d'agent)", // lang: fr-ok
  "admin.platform.executorsIntro":
    "Un exécuteur est l'endroit où s'exécute une étape d'agent. Cette liste est en lecture seule : elle montre ce que ce déploiement exécute. Modifiez-la dans le déploiement : chart {chart} / {env}.", // lang: fr-ok
  "admin.platform.noneRunning":
    "Aucun exécuteur n'est activé dans ce déploiement.", // lang: fr-ok
  "admin.platform.running":
    "Les étapes d'agent s'exécutent sur {executors} dans ce déploiement.", // lang: fr-ok
  "admin.platform.or": " ou ", // lang: fr-ok
  "admin.platform.notOn": "Non activé ici", // lang: fr-ok
  "admin.platform.inUse": "Utilisé", // lang: fr-ok
  "admin.platform.procedure": "Procédure d'installation", // lang: fr-ok
  "admin.platform.readingExecutors": "les exécuteurs", // lang: fr-ok
  "admin.platform.noExecutor": "Aucun exécuteur enregistré", // lang: fr-ok
  "admin.platform.disabled": "Désactivé", // lang: fr-ok
  "admin.platform.disableWho": "Désactiver {name}", // lang: fr-ok
  "admin.platform.enableWho": "Activer {name}", // lang: fr-ok
  "admin.platform.disable": "Désactiver", // lang: fr-ok
  "admin.platform.enable": "Activer", // lang: fr-ok
  "admin.platform.capabilities": "Capacités : {list}", // lang: fr-ok
  "admin.platform.conformance": "Conformité : {passed}/{total} réussis", // lang: fr-ok
  "admin.platform.lastRun": ", dernière exécution {date}", // lang: fr-ok
  "admin.platform.report": "Rapport", // lang: fr-ok
  "admin.platform.failures": "Échecs : {list}", // lang: fr-ok
  "admin.platform.disabledBecause":
    "Désactivé pour la raison suivante : {reason}", // lang: fr-ok
  "admin.platform.whyDisable": "Pourquoi désactiver {name} ?", // lang: fr-ok
  "admin.platform.confirmDisable": "Confirmer la désactivation", // lang: fr-ok
  "admin.platform.onlyPlatformAdmin":
    "Seul un administrateur de la plateforme peut modifier ceci.", // lang: fr-ok
  "admin.platform.couldNotSave": "Enregistrement impossible : {reason}", // lang: fr-ok
  "admin.egress.hostsTitle": "Hôtes appelés par Tranibor", // lang: fr-ok
  "admin.egress.hostsIntro":
    "Les hôtes que Tranibor peut appeler pour {org} : un serveur MCP, un dépôt git, un site web. Un administrateur les autorise, toute autre personne en fait la demande.", // lang: fr-ok
  "admin.egress.reading": "l'accès réseau", // lang: fr-ok
  "admin.egress.tabs": "Pages du réseau", // lang: fr-ok
  "admin.egress.tabHosts": "Hôtes", // lang: fr-ok
  "admin.egress.tabActivity": "Activité", // lang: fr-ok
  "admin.egress.tabSettings": "Réglages", // lang: fr-ok
  "admin.egress.gatewayElsewhere": "La passerelle MCP de l'organisation se règle dans {link}.", // lang: fr-ok
  "admin.egress.gatewayLink": "Connecteurs, Serveurs MCP", // lang: fr-ok
  "admin.egress.origin.connector": "Connecteur {name}", // lang: fr-ok
  "admin.egress.origin.mcpServer": "Serveur MCP {name}", // lang: fr-ok
  "admin.egress.origin.mcpCustom": "Serveur MCP ajouté par son adresse", // lang: fr-ok
  "admin.egress.origin.knowledgeSource": "Source de connaissances {name}", // lang: fr-ok
  "admin.egress.origin.knowledge": "Base de connaissances", // lang: fr-ok
  "admin.egress.origin.skill": "Compétences de {name}", // lang: fr-ok
  "admin.egress.origin.agentImport": "Agents de {name}", // lang: fr-ok
  "admin.egress.origin.modelProvider": "Fournisseur de modèles {name}", // lang: fr-ok
  "admin.egress.origin.remoteAgent": "Agent distant {name}", // lang: fr-ok
  "admin.egress.origin.linkedAccount": "Compte lié, {name}", // lang: fr-ok
  "admin.egress.origin.manual": "Ajouté à la main", // lang: fr-ok
  "admin.egress.origin.migration": "Ouvert par une mise à jour", // lang: fr-ok
  "admin.egress.deployment": "Déploiement", // lang: fr-ok
  "admin.egress.mode": "Mode", // lang: fr-ok
  "admin.egress.modeEnforce":
    "un hôte non autorisé est refusé avant d'être appelé", // lang: fr-ok
  "admin.egress.modeWarn": "un hôte non autorisé est journalisé, puis appelé", // lang: fr-ok
  "admin.egress.modeOff": "la liste n'est pas vérifiée", // lang: fr-ok
  "admin.egress.ceilingNote":
    "Le plafond est ce que le réseau du cluster laisse passer, tel que l'opérateur le déclare. Une famille sans plafond n'est pas vérifiée ici : le cluster décide toujours.", // lang: fr-ok
  "admin.egress.requests": "Demandes", // lang: fr-ok
  "admin.egress.opensOne": "port {ports}, appelé par {families}", // lang: fr-ok
  "admin.egress.opens": "ports {ports}, appelé par {families}", // lang: fr-ok
  "admin.egress.closedByBounds": "fermé par les réglages", // lang: fr-ok
  "admin.egress.boundsDenied":
    "Les réglages de l'organisation interdisent {pattern} : tout appel à cet hôte est refusé, quelle que soit la décision prise ici.", // lang: fr-ok
  "admin.egress.boundsNotAllowed":
    "Les réglages de l'organisation n'autorisent que les hôtes qu'ils nomment, et celui-ci n'y est pas : tout appel est refusé.", // lang: fr-ok
  "admin.egress.waiting": "{count} en attente", // lang: fr-ok
  "admin.egress.approve": "Approuver", // lang: fr-ok
  "admin.egress.refuse": "Refuser", // lang: fr-ok
  "admin.egress.adminDecides": "un administrateur décide", // lang: fr-ok
  "admin.egress.rules": "Règles", // lang: fr-ok
  "admin.egress.allowedOne": "{count} autorisé", // lang: fr-ok
  "admin.egress.allowedMany": "{count} autorisés", // lang: fr-ok
  "admin.egress.noRule":
    "Ajouter un serveur MCP, une compétence git ou une source de connaissances ouvre son hôte.", // lang: fr-ok
  "admin.egress.calledBy": "Appelé par", // lang: fr-ok
  "admin.egress.origin": "Origine", // lang: fr-ok
  "admin.egress.decided": "Décidé", // lang: fr-ok
  "admin.egress.ports": "ports {ports}", // lang: fr-ok
  "admin.egress.revoke": "Révoquer", // lang: fr-ok
  "admin.egress.mustOpen": "Ce que la plateforme doit encore ouvrir", // lang: fr-ok
  "admin.egress.mustOpenAlert":
    "Ces hôtes sont autorisés ici, mais le plafond du déploiement ne les couvre pas : les appels vers eux sont refusés jusqu'à ce que l'équipe plateforme les ouvre.", // lang: fr-ok
  "admin.egress.showChange": "Afficher la modification", // lang: fr-ok
  "admin.egress.someone": "quelqu'un", // lang: fr-ok
  "admin.egress.askedBy": "demandé par {who}", // lang: fr-ok
  "admin.egress.askedByWhen": "demandé par {who} {when}", // lang: fr-ok
  "admin.egress.ceilingOf": "Plafond, {family}", // lang: fr-ok
  "admin.egress.notDeclared": "non déclaré", // lang: fr-ok
  "admin.egress.add": "Ajouter un hôte", // lang: fr-ok
  "admin.egress.search":
    "Rechercher un hôte, une famille, une origine, une raison", // lang: fr-ok
  "admin.egress.host": "Hôte", // lang: fr-ok
  "admin.egress.status": "Statut", // lang: fr-ok
  "admin.egress.status.allowed": "autorisé", // lang: fr-ok
  "admin.egress.status.requested": "demandé", // lang: fr-ok
  "admin.egress.status.refused": "refusé", // lang: fr-ok
  "admin.egress.status.revoked": "révoqué", // lang: fr-ok
  "admin.egress.lastCall": "Dernier appel", // lang: fr-ok
  "admin.egress.noCallSince": "Aucun relevé ; suivi commencé {when}", // lang: fr-ok
  "admin.egress.usedBy": "Utilisé par", // lang: fr-ok
  "admin.egress.moreUses": "et {count} de plus", // lang: fr-ok
  "admin.egress.unused": "Aucun usage connu", // lang: fr-ok
  "admin.egress.unusedCount": "{count} sans usage connu", // lang: fr-ok
  "admin.egress.unusedWhy":
    "Aucun usage connu : plus aucun connecteur ni aucune source de connaissances ne nomme cet hôte. Si rien d'autre ne l'appelle, révoquez-le.", // lang: fr-ok
  "admin.egress.stops": "Ce qui s'en sert aujourd'hui cessera de fonctionner : {names}.", // lang: fr-ok
  "admin.egress.revokeConfirmOne":
    "Révoquer {host} ? Les clients de la plateforme le refusent dès le prochain appel ; le rouvrir sera une nouvelle décision.", // lang: fr-ok
  "admin.egress.revokeConfirmMany":
    "Révoquer ces {count} hôtes ? Les clients de la plateforme les refusent dès le prochain appel ; en rouvrir un sera une nouvelle décision.", // lang: fr-ok
  "admin.egress.newTitle": "Ouvrir un hôte", // lang: fr-ok
  "admin.egress.newIntro":
    "Les hôtes que Tranibor peut appeler pour {org}. Un administrateur les ouvre immédiatement ; toute autre personne envoie une demande qu'un administrateur tranche.", // lang: fr-ok
  "admin.egress.prefilled":
    "Prérempli par la page qui vous a envoyé ici : vérifiez avant de confirmer.", // lang: fr-ok
  "admin.egress.hostsField": "Hôtes", // lang: fr-ok
  "admin.egress.hostsHint":
    "Un ou plusieurs, séparés par des virgules ou des retours à la ligne. *.example.com couvre ses sous-domaines, jamais example.com lui-même.", // lang: fr-ok
  "admin.egress.portsField": "Ports", // lang: fr-ok
  "admin.egress.portsHint": "Séparés par des virgules ; 443 dans le doute.", // lang: fr-ok
  "admin.egress.reasonField": "Raison", // lang: fr-ok
  "admin.egress.reasonHint":
    "À quoi il sert : la personne qui décide le lit, le journal d'audit aussi.", // lang: fr-ok
  "admin.egress.submitAllow": "Ouvrir", // lang: fr-ok
  "admin.egress.submitRequest": "Demander à un administrateur", // lang: fr-ok
  "admin.egress.cancel": "Annuler", // lang: fr-ok
  "admin.egress.badPort": "{raw} n'est pas un port (1 à 65535).", // lang: fr-ok
  "admin.egress.noHost": "Indiquez au moins un hôte.", // lang: fr-ok
  "admin.egress.noPort": "Indiquez au moins un port.", // lang: fr-ok
  "admin.egress.noFamily": "Choisissez qui l'appelle.", // lang: fr-ok
  "admin.egress.partial": "Non fait pour {failed} : {reason}", // lang: fr-ok
  "admin.egress.requestSent":
    "Demande envoyée pour {hosts} : un administrateur décide.", // lang: fr-ok
  "admin.egress.ruleTitle": "Règle", // lang: fr-ok
  "admin.egress.readingRule": "la règle", // lang: fr-ok
  "admin.egress.notFound": "Cette règle n'existe pas dans {org}.", // lang: fr-ok
  "admin.egress.save": "Enregistrer", // lang: fr-ok
  "admin.egress.saved": "Enregistré.", // lang: fr-ok
  "admin.egress.hostFixed":
    "L'hôte ne change pas : un autre hôte est une autre règle.", // lang: fr-ok
  "admin.egress.closed":
    "Cette règle est {status} : elle n'ouvre plus rien. Rouvrir l'hôte sera une nouvelle décision.", // lang: fr-ok
  "admin.egress.openAgain": "Le rouvrir", // lang: fr-ok
  "admin.egress.waitsDecision": "Cet hôte attend une décision.", // lang: fr-ok
  "admin.egress.onlyAdmin":
    "Seul un administrateur de {org} modifie une règle.", // lang: fr-ok
  "admin.egress.backToList": "Retour aux hôtes", // lang: fr-ok
  "admin.egress.revokeOne": "Révoquer cet hôte", // lang: fr-ok
  "admin.egress.requestedBy": "Demandé par", // lang: fr-ok
  "admin.audit.title": "Journal d'audit", // lang: fr-ok
  "admin.audit.export": "Exporter (CSV)", // lang: fr-ok
  "admin.audit.exportLimit": "100 000 entrées au plus, les plus récentes. L’export est journalisé.", // lang: fr-ok
  "admin.audit.searchSince": "Recherche depuis le {date}. Indiquez une date de début pour remonter plus loin.", // lang: fr-ok
  "admin.audit.actor": "Acteur", // lang: fr-ok
  "admin.audit.actorPlaceholder": "Acteur (e-mail, agent)", // lang: fr-ok
  "admin.audit.targetType": "Type de cible", // lang: fr-ok
  "admin.audit.targetPlaceholder": "Type de cible (work_item, user…)", // lang: fr-ok
  "admin.audit.onePerson": "Ce qu'un membre a fait, et ce qui a été fait à son sujet.", // lang: fr-ok
  "admin.audit.theirPage": "Sa page", // lang: fr-ok
  "admin.audit.everyone": "Afficher tout le journal", // lang: fr-ok
  "admin.audit.none": "Aucune entrée d'audit", // lang: fr-ok
  "admin.audit.entries": "Entrées d'audit", // lang: fr-ok
  "admin.audit.action": "Action", // lang: fr-ok
  "admin.audit.target": "Cible", // lang: fr-ok
  "admin.audit.filters": "Filtrer le journal sur le serveur", // lang: fr-ok
  "admin.audit.search": "Rechercher dans le journal", // lang: fr-ok
  "admin.audit.trace": "Trace", // lang: fr-ok
  "admin.audit.copyId": "Copier l'identifiant de la trace", // lang: fr-ok
  "admin.audit.outcome": "Résultat", // lang: fr-ok
  "admin.audit.organisation": "Organisation", // lang: fr-ok
  "admin.audit.platform": "Plateforme", // lang: fr-ok
  "admin.audit.outcome.ok": "Fait", // lang: fr-ok
  "admin.audit.outcome.failed": "Échec", // lang: fr-ok
  "admin.audit.outcome.refused": "Refusé", // lang: fr-ok
  "admin.audit.integrity.title": "Intégrité", // lang: fr-ok
  "admin.audit.integrity.none":
    "Hors chaîne (SQLite, ou entrée hors de la chaîne).", // lang: fr-ok
  "admin.audit.integrity.previous": "précédent", // lang: fr-ok
  "admin.audit.integrity.contentOk": "Le contenu donne son empreinte", // lang: fr-ok
  "admin.audit.integrity.contentBad": "Le contenu ne donne plus son empreinte", // lang: fr-ok
  "admin.audit.integrity.linkOk": "Se lie à l'entrée précédente", // lang: fr-ok
  "admin.audit.integrity.linkBad": "Ne se lie pas à l'entrée précédente", // lang: fr-ok
  "admin.audit.integrity.note":
    "Une vérification de cette seule entrée. La chaîne entière est vérifiée par `tranibor-admin audit verify`.", // lang: fr-ok
  "admin.audit.family.connector": "Connecteurs", // lang: fr-ok
  "admin.audit.family.member": "Membres et connexions", // lang: fr-ok
  "admin.audit.family.plugin": "Plugins et assistants", // lang: fr-ok
  "admin.audit.family.agent": "Agents", // lang: fr-ok
  "admin.audit.family.work": "Travail et exécutions", // lang: fr-ok
  "admin.audit.family.credential": "Jetons et identifiants", // lang: fr-ok
  "admin.audit.family.policy": "Politiques et réglages", // lang: fr-ok
  "admin.audit.family.knowledge": "Connaissances et mémoire", // lang: fr-ok
  "admin.audit.family.project": "Projets et workflows", // lang: fr-ok
  "admin.audit.family.door": "Portes (MCP, A2A)", // lang: fr-ok
  "admin.audit.family.personal": "Usage personnel", // lang: fr-ok
  "admin.audit.aMember": "Un membre", // lang: fr-ok
  "admin.audit.verb.model": "Modèle changé", // lang: fr-ok
  "admin.audit.verb.edit": "Modification", // lang: fr-ok
  "admin.audit.verb.erase": "Effacement", // lang: fr-ok
  "admin.audit.verb.export": "Exportation", // lang: fr-ok
  "admin.audit.family.chain": "Audit et plateforme", // lang: fr-ok
  "admin.audit.family.other": "Autre", // lang: fr-ok
  "admin.audit.verb.create": "Créer", // lang: fr-ok
  "admin.audit.verb.finish": "Fin", // lang: fr-ok
  "admin.audit.verb.pause": "Mettre en pause", // lang: fr-ok
  "admin.audit.verb.ask": "Demander", // lang: fr-ok
  "admin.audit.verb.withdraw": "Retirer", // lang: fr-ok
  "admin.audit.verb.read": "Consulter", // lang: fr-ok
  "admin.audit.verb.update": "Modifier", // lang: fr-ok
  "admin.audit.verb.delete": "Supprimer", // lang: fr-ok
  "admin.audit.verb.remove": "Retirer", // lang: fr-ok
  "admin.audit.verb.revoke": "Révoquer", // lang: fr-ok
  "admin.audit.verb.install": "Installer", // lang: fr-ok
  "admin.audit.verb.uninstall": "Désinstaller", // lang: fr-ok
  "admin.audit.verb.upgrade": "Mettre à niveau", // lang: fr-ok
  "admin.audit.verb.approve": "Approuver", // lang: fr-ok
  "admin.audit.verb.refuse": "Refuser", // lang: fr-ok
  "admin.audit.verb.deny": "Refuser", // lang: fr-ok
  "admin.audit.verb.reject": "Rejeter", // lang: fr-ok
  "admin.audit.verb.enable": "Activer", // lang: fr-ok
  "admin.audit.verb.disable": "Désactiver", // lang: fr-ok
  "admin.audit.verb.rotate": "Renouveler", // lang: fr-ok
  "admin.audit.verb.stop": "Arrêter", // lang: fr-ok
  "admin.audit.verb.resume": "Reprendre", // lang: fr-ok
  "admin.audit.verb.add": "Ajouter", // lang: fr-ok
  "admin.audit.verb.set": "Définir", // lang: fr-ok
  "admin.audit.verb.put": "Écrire", // lang: fr-ok
  "admin.audit.verb.bind": "Lier", // lang: fr-ok
  "admin.audit.verb.upsert": "Créer ou modifier", // lang: fr-ok
  "admin.audit.verb.claim": "Réclamer", // lang: fr-ok
  "admin.audit.verb.release": "Libérer", // lang: fr-ok
  "admin.audit.verb.register": "Enregistrer", // lang: fr-ok
  "admin.audit.verb.verify": "Vérifier", // lang: fr-ok
  "admin.audit.verb.login": "Connexion", // lang: fr-ok
  "admin.audit.verb.logout": "Déconnexion", // lang: fr-ok
  "admin.audit.verb.connect": "Brancher", // lang: fr-ok
  "admin.audit.verb.disconnect": "Débrancher", // lang: fr-ok
  "admin.audit.verb.tighten": "Durcir", // lang: fr-ok
  "admin.audit.verb.relax": "Desserrer", // lang: fr-ok
  "admin.audit.verb.cancel": "Annuler", // lang: fr-ok
  "admin.audit.verb.reroute": "Réorienter", // lang: fr-ok
  "admin.audit.verb.transfer": "Transférer", // lang: fr-ok
  "admin.audit.filter.family": "Famille d'actions", // lang: fr-ok
  "admin.audit.filter.allFamilies": "Toutes les actions", // lang: fr-ok
  "admin.audit.filter.since": "Du", // lang: fr-ok
  "admin.audit.filter.until": "Au", // lang: fr-ok
  "admin.audit.detail.notFoundTitle": "Entrée introuvable", // lang: fr-ok
  "admin.audit.detail.notFound":
    "Cette entrée n'existe pas, ou vous n'avez pas le droit de la lire.", // lang: fr-ok
  "admin.audit.detail.what": "l'entrée d'audit", // lang: fr-ok
  "admin.audit.detail.body": "Ce qui s'est passé", // lang: fr-ok
  "admin.audit.detail.changes": "Changements", // lang: fr-ok
  "admin.audit.detail.field": "Champ", // lang: fr-ok
  "admin.audit.detail.before": "Avant", // lang: fr-ok
  "admin.audit.detail.after": "Après", // lang: fr-ok
  "admin.audit.detail.otherFields": "Autres champs", // lang: fr-ok
  "admin.audit.detail.raw": "Charge brute (JSON)", // lang: fr-ok
  "admin.audit.detail.correlated": "Identifiants liés", // lang: fr-ok
  "admin.audit.detail.openConnector": "Ouvrir le connecteur {name}", // lang: fr-ok
  "admin.audit.detail.openMember": "Ouvrir le membre", // lang: fr-ok
  "admin.audit.detail.openRun": "Ouvrir l'exécution", // lang: fr-ok
  "admin.audit.detail.openItem": "Ouvrir le dossier", // lang: fr-ok
  "admin.audit.detail.openRule": "Ouvrir la règle", // lang: fr-ok
  "admin.audit.detail.openTarget": "Ouvrir la cible", // lang: fr-ok
  "admin.githubApp.onlyPlatformAdmin":
    "Seul un administrateur de la plateforme gère la GitHub App de l'instance.", // lang: fr-ok
  "admin.githubApp.createdTitle": "La GitHub App est créée", // lang: fr-ok
  "admin.githubApp.created":
    "Ses identifiants sont scellés sur cette instance. Installez-la sur les dépôts depuis les connecteurs d'un projet.", // lang: fr-ok
  "admin.githubApp.reading": "la GitHub App", // lang: fr-ok
  "admin.githubApp.noneTitle": "Aucune GitHub App pour l'instant", // lang: fr-ok
  "admin.githubApp.none":
    "Les connecteurs GitHub, le sélecteur de dépôts et le jeton git de l'exécution en ont besoin. Créez-la ci-dessous : GitHub l'enregistre sous votre compte ou celui d'une organisation, et son propriétaire est la personne qui l'enregistre.", // lang: fr-ok
  "admin.githubApp.deploymentTitle": "La GitHub App du déploiement", // lang: fr-ok
  "admin.githubApp.deployment":
    "App {id}, désignée par les réglages du déploiement ({env} et sa clé privée). Ils l'emportent sur une App créée ici.", // lang: fr-ok
  "admin.githubApp.consoleTitle": "La GitHub App créée depuis cette console", // lang: fr-ok
  "admin.githubApp.publicBadge": "publique", // lang: fr-ok
  "admin.githubApp.privateBadge": "privée", // lang: fr-ok
  "admin.githubApp.appId": "Identifiant de l'App", // lang: fr-ok
  "admin.githubApp.owner": "Propriétaire", // lang: fr-ok
  "admin.githubApp.createdBy": "Créée par", // lang: fr-ok
  "admin.githubApp.unusableTitle": "Ses identifiants ne s'ouvrent pas", // lang: fr-ok
  "admin.githubApp.unusable":
    "La clé qui les a scellés n'est plus dans {env} : remettez-la, ou oubliez cette App et créez-en une autre.", // lang: fr-ok
  "admin.githubApp.open": "L'ouvrir sur GitHub", // lang: fr-ok
  "admin.githubApp.forgetNote":
    "Ses identifiants sont supprimés ici ; l'App reste sur GitHub jusqu'à ce que son propriétaire la supprime.", // lang: fr-ok
  "admin.githubApp.forget": "L'oublier", // lang: fr-ok
  "admin.githubApp.keep": "La conserver", // lang: fr-ok
  "admin.githubApp.forgetThis": "Oublier cette App…", // lang: fr-ok
  "admin.githubApp.blocked":
    "Impossible de créer une GitHub App ici pour le moment", // lang: fr-ok
  "admin.githubApp.createTitle": "Créer la GitHub App", // lang: fr-ok
  "admin.githubApp.nameLabel": "Nom sur GitHub", // lang: fr-ok
  "admin.githubApp.nameHint": "Unique sur GitHub, 34 caractères au plus.", // lang: fr-ok
  "admin.githubApp.orgLabel":
    "Organisation propriétaire sur GitHub (facultatif)", // lang: fr-ok
  "admin.githubApp.orgHint":
    "Vide : votre compte personnel. Vous devez être propriétaire de l'organisation pour y enregistrer une App.", // lang: fr-ok
  "admin.githubApp.whoInstalls": "Qui peut l'installer", // lang: fr-ok
  "admin.githubApp.privateName": "Privée", // lang: fr-ok
  "admin.githubApp.private":
    "{name} : uniquement sur le compte qui la possède. Suffisant quand tous les dépôts où travaille Tranibor appartiennent à ce compte.", // lang: fr-ok
  "admin.githubApp.publicName": "Publique", // lang: fr-ok
  "admin.githubApp.public":
    "{name} : tout compte GitHub peut l'installer, comme le fait chaque organisation utilisant cette instance sur son propre compte.", // lang: fr-ok
  "admin.githubApp.reachable":
    "GitHub peut joindre cette instance : livrer ses événements à l'URL de webhook ci-dessous.", // lang: fr-ok
  "admin.githubApp.continue": "Continuer sur GitHub", // lang: fr-ok
  "admin.githubApp.flowNote":
    "GitHub montre l'App avant de l'enregistrer, puis vous renvoie ici ; les identifiants qu'il émet sont scellés sur cette instance. Voir {link} dans le guide de déploiement.", // lang: fr-ok
  "admin.githubApp.docLink": "la GitHub App", // lang: fr-ok
  "admin.githubApp.asksTitle": "Ce qui est demandé pour l'App", // lang: fr-ok
  "admin.githubApp.permissions": "Autorisations", // lang: fr-ok
  "admin.githubApp.events": "Événements", // lang: fr-ok
  "admin.githubApp.installEvents":
    "GitHub livre les événements d'installation à chaque App.", // lang: fr-ok
  "admin.githubApp.webhookUrl": "URL de webhook", // lang: fr-ok
  "admin.githubApp.callbackUrl": "URL de rappel", // lang: fr-ok
  "admin.githubApp.redirectUrl": "URL de redirection", // lang: fr-ok
  "admin.outpost.reading": "l'avant-poste", // lang: fr-ok
  "admin.outpost.readingInstances": "les instances", // lang: fr-ok
  "admin.outpost.pausedTitle": "Cet avant-poste est en pause", // lang: fr-ok
  "admin.outpost.paused":
    "Plus rien ne lui est confié, et un appel qui lui est acheminé est refusé. Ce que ses instances détiennent peut se terminer. Reprenez-le pour lui confier de nouveau des appels.", // lang: fr-ok
  "admin.outpost.revokedTitle": "Cet avant-poste est révoqué", // lang: fr-ok
  "admin.outpost.revoked":
    "C'est définitif : chacune de ses instances est révoquée et plus rien ne lui est confié. Les connecteurs qui y acheminent encore sont refusés jusqu'à ce qu'ils soient acheminés ailleurs. Il peut être supprimé dès qu'aucun ne le fait.", // lang: fr-ok
  "admin.outpost.counts":
    "approuvées : {active}, en attente : {pending}, révoquées : {revoked}", // lang: fr-ok
  "admin.outpost.endpoints": "Points d'accès annoncés", // lang: fr-ok
  "admin.outpost.connectors": "Connecteurs qui y acheminent", // lang: fr-ok
  "admin.outpost.epoch": "Époque", // lang: fr-ok
  "admin.outpost.epochNote":
    "avancée à chaque révocation : ce qui était en cours avant n'est pas pris", // lang: fr-ok
  "admin.outpost.created": "Créé", // lang: fr-ok
  "admin.outpost.pauseQuestion":
    "Mettre {slug} en pause ? Plus rien ne lui est confié et un appel qui lui est acheminé est refusé jusqu'à sa reprise. Ce que ses instances détiennent peut se terminer.", // lang: fr-ok
  "admin.outpost.pauseConfirm": "Mettre l'avant-poste en pause", // lang: fr-ok
  "admin.outpost.pause": "Mettre en pause", // lang: fr-ok
  "admin.outpost.resume": "Reprendre", // lang: fr-ok
  "admin.outpost.revokeQuestion":
    "Révoquer {slug} ? C'est définitif. Chacune de ses instances est révoquée, rien de ce qu'elles avaient en cours n'est pris, et une écriture parmi elles se termine en doute. Les connecteurs qui y acheminent sont refusés jusqu'à ce qu'ils soient acheminés ailleurs. Pour suspendre un avant-poste sain, mettez-le plutôt en pause.", // lang: fr-ok
  "admin.outpost.revokeConfirm": "Révoquer l'avant-poste", // lang: fr-ok
  "admin.outpost.deleteQuestion":
    "Supprimer {slug} ? Ses instances, la mémoire de leurs clés et ce qui reste de ses appels disparaissent avec lui, sans retour possible. Un avant-poste est supprimé une fois révoqué et quand plus aucun connecteur n'y achemine.", // lang: fr-ok
  "admin.outpost.deleteConfirm": "Supprimer l'avant-poste", // lang: fr-ok
  "admin.outpost.noKey":
    "Il n'y a pas encore de clé à épingler : la porte de ce déploiement n'a pas de clé de signature, donc aucune instance ne peut être enrôlée. Son opérateur en définit une.", // lang: fr-ok
  "admin.outpost.keysIntro":
    "Un avant-poste n'effectue que les appels signés par une clé qu'épingle son propre fichier de politique ({file} par défaut). La première clé signe actuellement ; toute autre est annoncée pour une rotation et ajoutée avant que la porte ne signe avec elle. Rien de ce qu'envoie la plateforme ne modifie cette liste.", // lang: fr-ok
  "admin.ceilingForm.noCap": "aucun plafond", // lang: fr-ok
  "admin.ceilingForm.defaultRole": "par défaut (tout autre rôle)", // lang: fr-ok
  "admin.ceilingForm.platform": "plateforme : {n}", // lang: fr-ok
  "admin.ceilingForm.intro":
    "Plafonds sous lesquels reste toute politique de projet de {org} : un projet peut choisir tout ce qui est en dessous d'un plafond, rien au-dessus. Laissez un champ vide pour ne fixer aucun plafond ; le chiffre grisé est ce que la plateforme applique quand personne n'en fixe.", // lang: fr-ok
  "admin.ceilingForm.budgets": "Budgets", // lang: fr-ok
  "admin.ceilingForm.budgetsExplain":
    "L'argent, les tours et le temps qu'un agent peut dépenser. Par taille de ticket : S, M, L, XL.", // lang: fr-ok
  "admin.ceilingForm.perTicket": "Par ticket", // lang: fr-ok
  "admin.ceilingForm.size": "Taille {size}", // lang: fr-ok
  "admin.ceilingForm.ticketBudget": "Budget par ticket {size}", // lang: fr-ok
  "admin.ceilingForm.perStage": "Budgets par étape", // lang: fr-ok
  "admin.ceilingForm.perStageExplain":
    "Ce qu'une étape (une exécution d'agent) peut coûter, par rôle et taille de ticket, en dollars.", // lang: fr-ok
  "admin.ceilingForm.role": "Rôle", // lang: fr-ok
  "admin.ceilingForm.stageBudget": "Budget d'étape {role} {size}", // lang: fr-ok
  "admin.ceilingForm.perRole": "Par rôle", // lang: fr-ok
  "admin.ceilingForm.maxTurns": "Tours max", // lang: fr-ok
  "admin.ceilingForm.maxMinutes": "Minutes max", // lang: fr-ok
  "admin.ceilingForm.maxTurnsOf": "Tours max {role}", // lang: fr-ok
  "admin.ceilingForm.maxMinutesOf": "Minutes max {role}", // lang: fr-ok
  "admin.ceilingForm.unit.turns": "tours", // lang: fr-ok
  "admin.ceilingForm.unit.min": "min", // lang: fr-ok
  "admin.ceilingForm.toolCalls": "Appels d'outils par exécution", // lang: fr-ok
  "admin.ceilingForm.dailyProject": "Dépense quotidienne par projet", // lang: fr-ok
  "admin.ceilingForm.monthlyOrg": "Dépense mensuelle de l'organisation", // lang: fr-ok
  "admin.ceilingForm.unit.calls": "appels", // lang: fr-ok
  "admin.ceilingForm.unit.perDay": "$ / jour", // lang: fr-ok
  "admin.ceilingForm.unit.perMonth": "$ / mois", // lang: fr-ok
  "admin.ceilingForm.attempts": "Tentatives", // lang: fr-ok
  "admin.ceilingForm.attemptsExplain":
    "Combien de fois une étape est retentée, et combien de fois la définition de terminé peut renvoyer le travail.", // lang: fr-ok
  "admin.ceilingForm.defaultAttempts":
    "Tentatives par défaut (acceptées, non appliquées)", // lang: fr-ok
  "admin.ceilingForm.defaultAttemptsLabel": "Tentatives par défaut", // lang: fr-ok
  "admin.ceilingForm.dodIterations": "Itérations de la définition de terminé", // lang: fr-ok
  "admin.ceilingForm.unit.tries": "essais", // lang: fr-ok
  "admin.ceilingForm.unit.rounds": "tours", // lang: fr-ok
  "admin.ceilingForm.attemptsPerRole": "Tentatives par rôle", // lang: fr-ok
  "admin.ceilingForm.attemptsOf": "Tentatives {role}", // lang: fr-ok
  "admin.ceilingForm.scope": "Périmètre", // lang: fr-ok
  "admin.ceilingForm.scopeExplain":
    "Quelle part d'un dépôt un agent peut modifier.", // lang: fr-ok
  "admin.ceilingForm.autoGrant": "Fichiers accordés sans demande", // lang: fr-ok
  "admin.ceilingForm.diffFiles": "Fichiers dans un diff", // lang: fr-ok
  "admin.ceilingForm.diffLines": "Lignes dans un diff", // lang: fr-ok
  "admin.ceilingForm.unit.files": "fichiers", // lang: fr-ok
  "admin.ceilingForm.unit.lines": "lignes", // lang: fr-ok
  "admin.ceilingForm.findings": "Constats", // lang: fr-ok
  "admin.ceilingForm.findingsExplain":
    "Combien de constats une seule exécution peut signaler.", // lang: fr-ok
  "admin.ceilingForm.findingsPerRun": "Constats par exécution", // lang: fr-ok
  "admin.ceilingForm.unit.findings": "constats", // lang: fr-ok
  "admin.ceilingForm.save": "Enregistrer le plafond", // lang: fr-ok
  "admin.ceilingForm.saved": "Plafond enregistré", // lang: fr-ok
  "admin.ceilingForm.fixFields":
    "Corrigez les champs signalés avant d'enregistrer.", // lang: fr-ok
  "admin.instances.emptyTitle": "Aucune instance pour l'instant", // lang: fr-ok
  "admin.instances.empty":
    "Enrôlez-en une ci-dessous : elle apparaît ici en attente, avec son empreinte.", // lang: fr-ok
  "admin.instances.waiting": "Instances en attente d'approbation", // lang: fr-ok
  "admin.instances.fingerprint": "Empreinte", // lang: fr-ok
  "admin.instances.program": "Programme", // lang: fr-ok
  "admin.instances.inFlight": "En cours", // lang: fr-ok
  "admin.instances.enrolled": "Enrôlée {when}, programme {version}", // lang: fr-ok
  "admin.instances.saysOfItself": "Ce qu'elle dit d'elle-même, non vérifié :", // lang: fr-ok
  "admin.instances.fingerprintLabel": "Empreinte de sa clé de signature", // lang: fr-ok
  "admin.instances.outpostRevoked":
    "L'avant-poste est révoqué : cette instance ne peut pas être approuvée.", // lang: fr-ok
  "admin.instances.compared":
    "Je les ai comparées : c'est l'empreinte que {command} a affichée sur la machine de l'avant-poste.", // lang: fr-ok
  "admin.instances.approving": "Approbation…", // lang: fr-ok
  "admin.instances.approve": "Approuver l'instance", // lang: fr-ok
  "admin.instances.revokePending": "Révoquer cette instance en attente ?", // lang: fr-ok
  "admin.instances.revokeThis": "Révoquer cette instance ?", // lang: fr-ok
  "admin.instances.revokeFinal":
    "C'est définitif : sa clé ne revient pas tant que l'avant-poste existe, et rien de ce qui est en cours à l'avant-poste n'est pris, de cette instance ou d'une autre. Pour retirer une instance saine, mettez d'abord l'avant-poste en pause et laissez ses appels se terminer.", // lang: fr-ok
  "admin.instances.revokeConfirm": "Révoquer l'instance", // lang: fr-ok
  "admin.instances.rule":
    "N'approuvez que ce que vous avez comparé : une empreinte différente est une instance que personne ne doit approuver, révoquez-la donc. L'approbation exige une connexion datant de moins de {minutes} minutes ; si la vôtre est plus ancienne, il vous est demandé de vous reconnecter, puis de confirmer de nouveau l'empreinte sur cette page.", // lang: fr-ok
  "admin.instances.enrolledWith": "Enrôlée avec le jeton", // lang: fr-ok
  "admin.instances.issuedBy": ", émis par", // lang: fr-ok
  "admin.instances.versionProtocol": "{version}, protocole {protocol}", // lang: fr-ok
  "admin.instances.revokedOn": "Révoquée le {date}", // lang: fr-ok
  "admin.instances.approvedOn": "Approuvée le {date}", // lang: fr-ok
  "admin.themePreview.card": "Vue d'un agent", // lang: fr-ok
  "admin.themePreview.button": "Lancer", // lang: fr-ok
  "admin.themePreview.rowOne": "Mes agents", // lang: fr-ok
  "admin.themePreview.rowTwo": "Tableau", // lang: fr-ok
  "admin.themePreview.rowThree": "Activité", // lang: fr-ok
  "admin.themePreview.inUse": "Appliqué", // lang: fr-ok
  "admin.themePreview.notInUse": "Non appliqué", // lang: fr-ok
  "admin.themePreview.light": "Clair", // lang: fr-ok
  "admin.themePreview.dark": "Sombre", // lang: fr-ok
  "admin.sectionBlocks.facts": "Valeurs fixées par la plateforme", // lang: fr-ok
  "admin.sectionBlocks.saved": "Enregistré", // lang: fr-ok
  "admin.sectionBlocks.nothingYet": "Rien pour l'instant", // lang: fr-ok
  "admin.sectionBlocks.refreshed":
    "Votre connexion a été renouvelée : confirmez de nouveau pour appliquer.", // lang: fr-ok
  "admin.sectionBlocks.done": "{label} : fait", // lang: fr-ok
  "admin.sectionBlocks.working": "En cours : {label}…", // lang: fr-ok
  "admin.sectionBlocks.confirm": "Confirmer {label}", // lang: fr-ok
  "admin.sectionBlocks.reauth":
    "Il pourra vous être demandé de vous reconnecter.", // lang: fr-ok
  "admin.sectionBlocks.copyNow":
    "Copiez-le maintenant : il n'est affiché qu'une fois, et Tranibor ne le conserve pas.", // lang: fr-ok
  "admin.sectionBlocks.theSecret": "{label} : le secret", // lang: fr-ok
  "admin.sectionBlocks.copied": "Je l'ai copié", // lang: fr-ok
  "admin.sectionBlocks.secretKept": "Défini, laisser vide pour le garder", // lang: fr-ok
  "admin.sectionBlocks.search": "Rechercher dans {title}", // lang: fr-ok
  "admin.sectionBlocks.create": "Créer", // lang: fr-ok
  "admin.sectionBlocks.actions": "Gestes", // lang: fr-ok
  "admin.sectionBlocks.bulkQuestion":
    "{label} : {n} lignes sélectionnées, un appel chacune.", // lang: fr-ok
  "admin.sectionBlocks.bulkMissing": "À remplir : {fields}", // lang: fr-ok
  "admin.sectionBlocks.bulkRefused": "{n} sur {total} refusées : {detail}", // lang: fr-ok
  "admin.sectionBlocks.backToList": "Retour à {title}", // lang: fr-ok
  "admin.sectionBlocks.noBlock": "Cette section n'a pas cette liste.", // lang: fr-ok
  "admin.sectionBlocks.noCreate": "Cette liste ne déclare pas de création.", // lang: fr-ok
  "admin.sectionBlocks.noRow": "Cette ligne n'est plus dans la liste.", // lang: fr-ok
  "admin.sectionBlocks.reading": "Lecture de la liste…", // lang: fr-ok
  "admin.gateway.title": "Passerelle MCP", // lang: fr-ok
  "admin.gateway.timeoutError": "Un nombre entier de secondes, de 1 à 300.", // lang: fr-ok
  "admin.gateway.gesture": "Définir la passerelle MCP", // lang: fr-ok
  "admin.gateway.intro":
    "Une seule passerelle MCP pour {org}. Tranibor appelle la passerelle, qui se place devant les serveurs MCP ; il n'en est jamais une. Le secret est saisi une fois, scellé dans le coffre de secrets et plus jamais affiché.", // lang: fr-ok
  "admin.gateway.directWarning":
    "Ces connecteurs MCP directs ne seront pas appelés tant que la passerelle est obligatoire :", // lang: fr-ok
  "admin.gateway.endpointHint":
    "http ou https ; {server} est remplacé par le nom du serveur. Ni identifiants, ni requête, ni fragment.", // lang: fr-ok
  "admin.gateway.routing": "Routage", // lang: fr-ok
  "admin.gateway.routingHint":
    "Comment le serveur est désigné auprès de la passerelle.", // lang: fr-ok
  "admin.gateway.inPath": "Dans le chemin", // lang: fr-ok
  "admin.gateway.inHeader": "Dans un en-tête", // lang: fr-ok
  "admin.gateway.serverHeader": "En-tête du serveur", // lang: fr-ok
  "admin.gateway.serverHeaderHint": "L'en-tête qui porte le nom du serveur.", // lang: fr-ok
  "admin.gateway.authType": "Type d'authentification", // lang: fr-ok
  "admin.gateway.headerName": "Nom de l'en-tête", // lang: fr-ok
  "admin.gateway.headerNameHint": "L'en-tête qui porte le secret.", // lang: fr-ok
  "admin.gateway.tokenUrl": "URL du jeton", // lang: fr-ok
  "admin.gateway.clientId": "Identifiant client", // lang: fr-ok
  "admin.gateway.scope": "Portée", // lang: fr-ok
  "admin.gateway.resource": "Ressource", // lang: fr-ok
  "admin.gateway.resourceHint": "Indicateur de ressource RFC 8707.", // lang: fr-ok
  "admin.gateway.tokenAudience": "Audience du jeton", // lang: fr-ok
  "admin.gateway.secret": "Secret", // lang: fr-ok
  "admin.gateway.secretKeep":
    "Laissez vide pour conserver le secret enregistré. Saisi une fois, scellé dans le coffre de secrets, plus jamais affiché.", // lang: fr-ok
  "admin.gateway.audience": "Audience", // lang: fr-ok
  "admin.gateway.audienceRequired":
    "Obligatoire : l'audience de l'assertion signée que reçoit la passerelle.", // lang: fr-ok
  "admin.gateway.audienceHint":
    "Audience de l'assertion signée, si la passerelle en vérifie une.", // lang: fr-ok
  "admin.gateway.audienceError": "Obligatoire pour une assertion signée.", // lang: fr-ok
  "admin.gateway.identityHeader": "En-tête d'identité", // lang: fr-ok
  "admin.gateway.identityHeaderHint":
    "L'en-tête qui porte l'assertion signée de l'identité de l'appelant.", // lang: fr-ok
  "admin.gateway.save": "Enregistrer la passerelle MCP", // lang: fr-ok
  "admin.gateway.removeQuestion":
    "Supprimer la passerelle MCP et son secret scellé ? Les connecteurs qui passent par elle doivent d'abord être modifiés, et le secret ne revient pas.", // lang: fr-ok
  "admin.gateway.removeConfirm": "Supprimer la passerelle", // lang: fr-ok
  "admin.gateway.stillUsed": "Encore utilisée par : {list}", // lang: fr-ok
  "admin.gateway.someConnectors": "certains connecteurs", // lang: fr-ok
  "admin.gateway.saved": "Passerelle MCP enregistrée", // lang: fr-ok
  "admin.gateway.serverToTest": "Serveur à tester", // lang: fr-ok
  "admin.gateway.serverToTestHint":
    "Le nom du serveur sur la passerelle. Teste la passerelle enregistrée, pas le formulaire non enregistré.", // lang: fr-ok
  "admin.gateway.test": "Tester la passerelle", // lang: fr-ok
  "admin.gateway.testOk":
    "ok : serveur {server}, version {version}, {tools} outils, {elapsed} ms", // lang: fr-ok
  "admin.gateway.copy": "Copier", // lang: fr-ok
  "admin.gateway.assertion": "Assertion signée", // lang: fr-ok
  "admin.gateway.assertionIntro":
    "Donnez à la passerelle l'émetteur et l'URL JWKS pour qu'elle puisse vérifier l'identité que signe Tranibor.", // lang: fr-ok
  "admin.gateway.issuer": "Émetteur", // lang: fr-ok
  "admin.gateway.copyIssuer": "Copier l'émetteur", // lang: fr-ok
  "admin.gateway.jwksUrl": "URL JWKS", // lang: fr-ok
  "admin.gateway.copyJwks": "Copier l'URL JWKS", // lang: fr-ok
  "admin.gateway.noKey": "Aucune clé d'assertion pour l'instant.", // lang: fr-ok
  "admin.gateway.keyCreated": ", créée le {date}", // lang: fr-ok
  "admin.gateway.current": " (actuelle)", // lang: fr-ok
  "admin.gateway.rotateQuestion":
    "Créer une nouvelle clé d'assertion ? Elle signe dès maintenant ; les clés précédentes restent publiées jusqu'à leur retrait.", // lang: fr-ok
  "admin.gateway.rotateConfirm": "Renouveler la clé", // lang: fr-ok
  "admin.gateway.rotate": "Renouveler la clé", // lang: fr-ok
  "admin.connectors.allows.allowed":
    "les agents l'exécutent sans rien demander à personne", // lang: fr-ok
  "admin.connectors.allows.afterPerson": "l'étape d'un workflow l'exécute quand une personne a décidé à l'étape juste avant ; tout le reste attend une approbation", // lang: fr-ok
  "admin.connectors.allows.approval":
    "les agents l'exécutent une fois qu'une personne a approuvé", // lang: fr-ok
  "admin.connectors.allows.forbidden": "personne ne l'exécute", // lang: fr-ok
  "admin.connectors.title": "Connecteurs installés", // lang: fr-ok
  "admin.connectors.intro":
    "Les connecteurs que cette organisation a installés. Les projets les activent ; les outils de livraison des projets (tracker, scm, ci, cd, notify) se configurent dans chaque projet.", // lang: fr-ok
  "admin.connectors.addFromLibrary": "Ajouter depuis la bibliothèque", // lang: fr-ok
  "admin.connectors.browseMcp": "Parcourir les serveurs MCP", // lang: fr-ok
  "admin.connectors.browseTypes": "Parcourir les types de connecteurs", // lang: fr-ok
  "admin.connectors.installed": "{name} installé depuis la bibliothèque.", // lang: fr-ok
  "admin.connectors.tools": "Outils : {list}.", // lang: fr-ok
  "admin.connectors.openTools":
    "Ouvrez ci-dessous les outils dont vos agents ont besoin.", // lang: fr-ok
  "admin.connectors.operationsIntro":
    "Chaque opération d'un connecteur installé est autorisée, soumise à approbation (une action gouvernée) ou interdite — et s'ouvre aux groupes de projets que vous nommez (aucun : tous les projets). Un projet peut restreindre une opération, jamais l'élargir.", // lang: fr-ok
  "admin.connectors.openToAsk":
    "Ce connecteur est ouvert à Ask, où ces politiques ne s'appliquent pas : Ask propose ses outils avec les droits de chaque membre, et une écriture attend sa confirmation. Les politiques valent pour les agents, les workflows et les assistants.", // lang: fr-ok
  "admin.connectors.openToAskLink": "Ce qu'Ask peut utiliser", // lang: fr-ok
  "admin.connectors.discoveryFailed": "la découverte a échoué", // lang: fr-ok
  "admin.connectors.viaGateway": "via la passerelle", // lang: fr-ok
  "admin.connectors.viaGatewayServer": "via la passerelle : {server}", // lang: fr-ok
  "admin.connectors.atOutpost": "à l'avant-poste : {outpost}/{endpoint}", // lang: fr-ok
  "admin.connectors.discover": "Découvrir", // lang: fr-ok
  "admin.connectors.pluginServer":
    "Le serveur du plugin {plugin} {version}, exécuté par la plateforme. Ses réglages sont propres au serveur ; tant qu'ils ne sont pas complets, il n'a aucune réplique.", // lang: fr-ok
  "admin.connectors.plugins": "Plugins", // lang: fr-ok
  "admin.connectors.noTool":
    "Aucun outil connu pour l'instant : la découverte interroge le serveur ; chaque nouvel outil naît fermé.", // lang: fr-ok
  "admin.connectors.noOperation":
    "Ce type ne déclare aucune opération qu'un agent puisse appeler.", // lang: fr-ok
  "admin.connectors.changeSettingsGesture": "Modifier les réglages de {name}", // lang: fr-ok
  "admin.connectors.needed.title": "Configuration requise", // lang: fr-ok
  "admin.connectors.needed.intro":
    "Ce connecteur ne fonctionne pas tant que les éléments suivants ne sont pas fournis.", // lang: fr-ok
  "admin.connectors.needed.give":
    "Le serveur ne peut pas encore répondre. À renseigner dans ses réglages : {fields}.", // lang: fr-ok
  "admin.connectors.needed.secret": "secret, scellé", // lang: fr-ok
  "admin.connectors.needed.configure": "Configurer", // lang: fr-ok
  "admin.connectors.secretsTitle": "Secrets et réglages", // lang: fr-ok
  "admin.connectors.closeSettings": "Fermer les réglages", // lang: fr-ok
  "admin.connectors.editSettings": "Modifier les réglages", // lang: fr-ok
  "admin.connectors.saveSettings": "Enregistrer les réglages", // lang: fr-ok
  "admin.connectors.policyOf": "Politique de {name}", // lang: fr-ok
  "admin.connectors.loosen":
    "Assouplir {name} en « {policy} » ? {allows}, dans chaque projet concerné.", // lang: fr-ok
  "admin.connectors.setPolicy": "Passer en « {policy} »", // lang: fr-ok
  "admin.connectors.groupsOf": "Groupes de projets de {name}", // lang: fr-ok
  "admin.connectors.everyProject": "Tous les projets", // lang: fr-ok
  "admin.connectors.approverOf": "Groupe d'approbation de {name}", // lang: fr-ok
  "admin.connectors.projectOwners": "Propriétaires du projet", // lang: fr-ok
  "admin.connectors.readNoApproval": "Une lecture : personne ne l'approuve", // lang: fr-ok
  "admin.connectors.resultCapOf": "Plafond de résultat de {name}", // lang: fr-ok
  "admin.connectors.platformDefault": "Valeur par défaut de la plateforme", // lang: fr-ok
  "admin.connectors.atLeastBytes": "au moins {min} octets", // lang: fr-ok
  "admin.connectors.business": "Systèmes métier (API)", // lang: fr-ok
  "admin.connectors.mcp": "Serveurs MCP", // lang: fr-ok
  "admin.connectors.modelGateway": "Passerelle de modèles (LLM)", // lang: fr-ok
  "admin.connectors.declareGesture": "Déclarer le connecteur {type} {name}", // lang: fr-ok
  "admin.connectors.declareTitle": "Déclarer un connecteur", // lang: fr-ok
  "admin.connectors.noType":
    "Aucun type de connecteur n'expose encore d'opérations : un plugin (ou le type {mcp}) les apporte.", // lang: fr-ok
  "admin.connectors.nameRule":
    "Lettres minuscules, chiffres et tirets, en commençant par une lettre (de 2 à 63 caractères).", // lang: fr-ok
  "admin.connectors.type": "Type", // lang: fr-ok
  "admin.connectors.gatewayFirst":
    "Définissez d'abord la passerelle MCP de l'organisation, dans {link}.", // lang: fr-ok
  "admin.connectors.availableTo": "Disponible pour", // lang: fr-ok
  "admin.connectors.selectedProjects": "Projets sélectionnés", // lang: fr-ok
  "admin.connectors.reserveTo": "Réserver à un projet", // lang: fr-ok
  "admin.connectors.reserveToNone": "Aucune réservation", // lang: fr-ok
  "admin.connectors.servesAs": "Nom utilisé par ses workflows (facultatif)", // lang: fr-ok
  "admin.connectors.reserveHint":
    "Une instance réservée ne sert que ce projet, et la réservation ne peut pas être levée. Sans réservation, activez-la projet par projet. ", // lang: fr-ok
  "admin.connectors.reservedTo": "Réservé au projet {project}", // lang: fr-ok
  "admin.connectors.reservedRemoval":
    "Elle est réservée au projet {project}, qui l'appelle {name}. Une fois supprimée, ce projet atteint le connecteur {name} de l'organisation, s'il existe.", // lang: fr-ok
  "admin.connectors.reservedAs":
    "Réservé au projet {project}, dont les workflows l'appellent {name}", // lang: fr-ok
  "admin.connectors.onInNone": "activé dans aucun projet pour l'instant", // lang: fr-ok
  "admin.connectors.onIn": "activé dans {list}", // lang: fr-ok
  "admin.connectors.restrictQuestion":
    "Chaque projet perd {name} jusqu'à ce qu'il soit activé pour lui.", // lang: fr-ok
  "admin.connectors.restrictConfirm": "Restreindre aux projets sélectionnés", // lang: fr-ok
  "admin.orgLanguage.title": "Langue de la console", // lang: fr-ok
  // lang: fr-ok
  "admin.orgLanguage.intro":
    "La langue de la console pour un membre qui n'en a choisi aucune. Le choix d'une personne, dans le menu sous son nom, l'emporte toujours.", // lang: fr-ok
  "admin.orgLanguage.option.browser": "Le navigateur de chacun", // lang: fr-ok
  "admin.orgLanguage.option.en": "Anglais", // lang: fr-ok
  "admin.orgLanguage.option.fr": "Français", // lang: fr-ok
  "admin.connectors.panel.allowed": "Autorisé", // lang: fr-ok
  "admin.connectors.panel.approval": "Approbation", // lang: fr-ok
  "admin.connectors.panel.forbidden": "Interdit", // lang: fr-ok
  "admin.connectors.policy.allowed": "S'exécute seule", // lang: fr-ok
  "admin.connectors.policy.afterPerson": "S'exécute quand une personne a décidé à l'étape précédente", // lang: fr-ok
  "admin.connectors.policy.approval": "Attend une approbation", // lang: fr-ok
  "admin.connectors.policy.forbidden": "Fermée", // lang: fr-ok
  "admin.connectors.panel.afterPerson": "Après une personne", // lang: fr-ok
  "admin.connectors.panel.afterPersonCount": "après une personne : {count}", // lang: fr-ok
  "admin.connectors.panel.putAfterPerson": "Exécuter après une personne", // lang: fr-ok
  "admin.connectors.panel.toolCount": "Outils : {count}", // lang: fr-ok
  "admin.connectors.panel.operationCount": "Opérations : {count}", // lang: fr-ok
  "admin.connectors.panel.allowedCount": "autorisés : {count}", // lang: fr-ok
  "admin.connectors.panel.approvalCount": "sur approbation : {count}", // lang: fr-ok
  "admin.connectors.panel.allClosed": "tous fermés aux agents", // lang: fr-ok
  "admin.connectors.panel.refused": "refusé", // lang: fr-ok
  "admin.connectors.panel.toolsOf": "Outils de {name}", // lang: fr-ok
  "admin.connectors.panel.byPolicy": "Filtrer par politique", // lang: fr-ok
  "admin.connectors.panel.all": "Tous", // lang: fr-ok
  "admin.connectors.panel.onApproval": "Sur approbation", // lang: fr-ok
  "admin.connectors.panel.byAccess": "Filtrer par accès", // lang: fr-ok
  "admin.connectors.panel.readsAndWrites": "Lectures et écritures", // lang: fr-ok
  "admin.connectors.panel.reads": "Lectures", // lang: fr-ok
  "admin.connectors.panel.writes": "Écritures", // lang: fr-ok
  "admin.connectors.panel.searchOf": "Chercher dans les outils de {name}", // lang: fr-ok
  "admin.connectors.panel.search": "Chercher un outil", // lang: fr-ok
  "admin.connectors.panel.allBornClosed":
    "Chaque outil est fermé aux agents, aux workflows et aux assistants, comme à sa naissance.", // lang: fr-ok
  "admin.connectors.panel.theReads": "les lectures ({count})", // lang: fr-ok
  "admin.connectors.panel.allowReads": "Autoriser les lectures ({count})", // lang: fr-ok
  "admin.connectors.panel.theWrites": "les écritures ({count})", // lang: fr-ok
  "admin.connectors.panel.writesOnApproval":
    "Mettre les écritures sur approbation ({count})", // lang: fr-ok
  "admin.connectors.panel.selectedTools": "Outils sélectionnés", // lang: fr-ok
  "admin.connectors.panel.selected": "Sélectionnés : {count}", // lang: fr-ok
  "admin.connectors.panel.theSelected": "les outils sélectionnés ({count})", // lang: fr-ok
  "admin.connectors.panel.allow": "Autoriser", // lang: fr-ok
  "admin.connectors.panel.putOnApproval": "Mettre sur approbation", // lang: fr-ok
  "admin.connectors.panel.forbid": "Interdire", // lang: fr-ok
  "admin.connectors.panel.clear": "Effacer", // lang: fr-ok
  "admin.connectors.panel.outpostOwnRow":
    "Une écriture sur un avant-poste se règle sur sa propre ligne, avec ses déclarations.", // lang: fr-ok
  "admin.connectors.panel.bulkQuestion":
    "Passer {what} en « {policy} » ? {allows}, dans chaque projet concerné.", // lang: fr-ok
  "admin.connectors.panel.bulkConfirm": "Passer {count} en « {policy} »", // lang: fr-ok
  "admin.connectors.panel.noMatch": "Aucun outil ne correspond.", // lang: fr-ok
  "admin.connectors.panel.select": "Sélectionner {name}", // lang: fr-ok
  "admin.connectors.panel.customised": "personnalisé", // lang: fr-ok
  "admin.connectors.panel.settingsOf": "Réglages de {name}", // lang: fr-ok
  "admin.connectors.panel.hideSettings": "Masquer les réglages", // lang: fr-ok
  "admin.connectors.panel.settings": "Réglages", // lang: fr-ok
  "admin.connectors.panel.set": "Valider", // lang: fr-ok
  "admin.connectors.suggestApproval":
    "Ses effets suggèrent plutôt de la soumettre à approbation.", // lang: fr-ok
  "admin.connectors.effect.destructive": "destructrice", // lang: fr-ok
  "admin.connectors.effect.external": "externe", // lang: fr-ok
  "admin.connectors.effect.exportsData": "exporte des données", // lang: fr-ok
  "admin.connectors.classification.of": "Classification de {name}", // lang: fr-ok
  "admin.connectors.classification.access": "Accès", // lang: fr-ok
  "admin.connectors.classification.accessOf": "Accès de {name}", // lang: fr-ok
  "admin.connectors.classification.noEffect": "aucun effet", // lang: fr-ok
  "admin.connectors.classification.noHint":
    "Son serveur n'a donné aucune indication.", // lang: fr-ok
  "admin.connectors.classification.serverSuggests":
    "Son serveur suggère : {access}, {effects}.", // lang: fr-ok
  "admin.connectors.classification.setByPerson":
    "Une personne a fixé la classification en vigueur : une découverte ne l'écrase jamais.", // lang: fr-ok
  "admin.connectors.classification.fromHints":
    "La classification en vigueur vient des indications du serveur tant qu'une personne ne l'a pas fixée.", // lang: fr-ok
  "admin.connectors.classification.differs": "diffère de la suggestion", // lang: fr-ok
  "admin.connectors.classification.toReadStepUp":
    "Faire d'une écriture une lecture l'ouvre aux sessions et aux conversations : il vous est demandé de vous reconnecter.", // lang: fr-ok
  "admin.connectors.condition.badge": "approbation conditionnelle", // lang: fr-ok
  "admin.connectors.timeout.badge": "attend jusqu'à {seconds} s", // lang: fr-ok
  "admin.connectors.timeout.title":
    "Ce que son serveur de plugin déclare pour un appel ; tout autre outil est coupé à 30 s.", // lang: fr-ok
  "admin.connectors.condition.asksWhen":
    "Condition d'approbation ({level}) : un appel dont les arguments la satisfont demande d'abord une personne.", // lang: fr-ok
  "admin.connectors.condition.reads": "Elle lit : {names}.", // lang: fr-ok
  "admin.connectors.condition.editOf":
    "Condition d'approbation de {name} (schéma JSON sur ses arguments)", // lang: fr-ok
  "admin.connectors.condition.help":
    "Un appel dont les arguments la satisfont demande une personne. Une propriété que l'appel omet satisfait `properties` : écrivez ce qui est libre sous la forme {\"not\": …} avec `required`, pour qu'un doute demande une personne.", // lang: fr-ok
  "admin.connectors.condition.rulesOf":
    "Quand un appel de {name} demande l'accord d'une personne", // lang: fr-ok
  "admin.connectors.condition.argument": "argument", // lang: fr-ok
  "admin.connectors.condition.argumentOf": "Argument de la règle {n}", // lang: fr-ok
  "admin.connectors.condition.testOf": "Test de la règle {n}", // lang: fr-ok
  "admin.connectors.condition.valueOf": "Valeur de la règle {n}", // lang: fr-ok
  "admin.connectors.condition.removeRule": "Retirer la règle {n}", // lang: fr-ok
  "admin.connectors.condition.addRule": "Ajouter une règle", // lang: fr-ok
  "admin.connectors.condition.mode": "Combien de règles doivent être vraies", // lang: fr-ok
  "admin.connectors.condition.any": "Dès qu'une de ces règles est vraie", // lang: fr-ok
  "admin.connectors.condition.all":
    "Seulement quand toutes ces règles sont vraies", // lang: fr-ok
  "admin.connectors.condition.omitted":
    "Une règle est vraie aussi quand l'appel ne donne pas l'argument, sauf « est fourni » : dans le doute, une personne décide.", // lang: fr-ok
  "admin.connectors.condition.asStored":
    "Telle qu’elle est enregistrée (JSON Schema)", // lang: fr-ok
  "admin.connectors.condition.asSchema": "L'écrire en JSON Schema", // lang: fr-ok
  "admin.connectors.condition.asRules": "Revenir aux règles", // lang: fr-ok
  "admin.connectors.condition.test.at_least": "vaut au moins", // lang: fr-ok
  "admin.connectors.condition.test.above": "dépasse", // lang: fr-ok
  "admin.connectors.condition.test.at_most": "vaut au plus", // lang: fr-ok
  "admin.connectors.condition.test.below": "est inférieur à", // lang: fr-ok
  "admin.connectors.condition.test.one_of": "est parmi", // lang: fr-ok
  "admin.connectors.condition.test.not_one_of": "est autre chose que", // lang: fr-ok
  "admin.connectors.condition.test.starts": "commence par", // lang: fr-ok
  "admin.connectors.condition.test.ends": "finit par", // lang: fr-ok
  "admin.connectors.condition.test.contains": "contient", // lang: fr-ok
  "admin.connectors.condition.test.given": "est fourni", // lang: fr-ok
  "admin.connectors.condition.problem.unknown":
    "Cette opération n'a pas cet argument. Elle prend : {names}.", // lang: fr-ok
  "admin.connectors.condition.problem.number": "Écrivez un nombre.", // lang: fr-ok
  "admin.connectors.condition.clear": "Retirer la condition", // lang: fr-ok
  "admin.connectors.condition.onlyAllowed": "Une condition ne s'écrit que sur une opération qui peut s'exécuter sans approbation : en approbation ou fermée, chaque appel attend déjà ou est refusé.", // lang: fr-ok
  "admin.connectors.condition.level.plugin": "serveur du plugin", // lang: fr-ok
  "admin.connectors.condition.level.organisation": "organisation", // lang: fr-ok
  "admin.connectors.condition.level.project": "projet", // lang: fr-ok
  "admin.connectors.condition.level.agent": "habilitation de l'agent", // lang: fr-ok
  "admin.connectors.drift.badge": "définition modifiée", // lang: fr-ok
  "admin.connectors.drift.title": "Son serveur a modifié cet outil", // lang: fr-ok
  "admin.connectors.drift.changed": "Modifié : {parts}.", // lang: fr-ok
  "admin.connectors.drift.closed":
    "Il reste fermé, et les agents lisent la définition en vigueur, jusqu'à ce qu'une personne accepte la nouvelle.", // lang: fr-ok
  "admin.connectors.drift.part.inputSchema": "schéma d'entrée", // lang: fr-ok
  "admin.connectors.drift.part.description": "description", // lang: fr-ok
  "admin.connectors.drift.part.title": "titre", // lang: fr-ok
  "admin.connectors.drift.part.annotations": "indications", // lang: fr-ok
  "admin.connectors.drift.part.access": "accès", // lang: fr-ok
  "admin.connectors.drift.part.effects": "effets", // lang: fr-ok
  "admin.connectors.drift.inForce": "{part}, en vigueur", // lang: fr-ok
  "admin.connectors.drift.held": "{part}, en attente", // lang: fr-ok
  "admin.connectors.drift.classification":
    "La suggestion du serveur passe de {before} à {after}.", // lang: fr-ok
  "admin.connectors.drift.personKeeps":
    "Une personne a fixé la classification : elle reste.", // lang: fr-ok
  "admin.connectors.drift.orphaned":
    "Sa contrainte d'arguments nomme ce que le nouveau schéma ne déclare plus ({names}) : modifiez la contrainte avant d'accepter.", // lang: fr-ok
  "admin.connectors.drift.accept": "Accepter la nouvelle définition", // lang: fr-ok
  "admin.connectors.drift.acceptKeepsClosed":
    "Accepter laisse l'outil fermé : ouvrez-le ensuite.", // lang: fr-ok
  "admin.connectors.auth.none": "Aucune", // lang: fr-ok
  "admin.connectors.auth.token": "Jeton statique", // lang: fr-ok
  "admin.connectors.auth.basic": "Basic (compte et jeton)", // lang: fr-ok
  "admin.connectors.auth.oauthClientCredentials": "OAuth, en tant que service", // lang: fr-ok
  "admin.connectors.auth.oauthPerPerson": "OAuth, chaque personne se connecte", // lang: fr-ok
  "admin.connectors.auth.identityExchange":
    "L'identité de chaque personne (échange de jeton)", // lang: fr-ok
  "admin.connectors.auth.gateway": "Par la passerelle MCP", // lang: fr-ok
  "admin.connectors.auth.outpost": "Sur un avant-poste", // lang: fr-ok
  "admin.connectors.auth.platform": "Exécuté par la plateforme", // lang: fr-ok
  "admin.connectors.table.name": "Nom", // lang: fr-ok
  "admin.connectors.table.description": "Description", // lang: fr-ok
  "admin.connectors.table.kind": "Nature", // lang: fr-ok
  "admin.connectors.table.version": "Version", // lang: fr-ok
  "admin.connectors.table.tools": "Outils", // lang: fr-ok
  "admin.connectors.table.auth": "Connexion", // lang: fr-ok
  "admin.connectors.table.availability": "Disponible pour", // lang: fr-ok
  "admin.connectors.table.installed": "Installé", // lang: fr-ok
  "admin.connectors.table.discover": "Découvrir les outils", // lang: fr-ok
  "admin.connectors.table.uninstall": "Désinstaller", // lang: fr-ok
  "admin.connectors.hosts.closeOne":
    "Révoquer aussi {hosts} : on ne lui connaît aucun autre usage.", // lang: fr-ok
  "admin.connectors.hosts.closeMany":
    "Révoquer aussi {hosts} : on ne leur connaît aucun autre usage.", // lang: fr-ok
  "admin.connectors.hosts.uninstalled": "Désinstallation faite.", // lang: fr-ok
  "admin.connectors.hosts.notClosed":
    "Des hôtes restent ouverts ; révoquez-les dans Administration → Réseau. {reasons}", // lang: fr-ok
  "admin.connectors.hosts.leftOne":
    "{hosts} a été ouvert pour ce connecteur, qui ne s'en sert plus.", // lang: fr-ok
  "admin.connectors.hosts.leftMany":
    "{hosts} ont été ouverts pour ce connecteur, qui ne s'en sert plus.", // lang: fr-ok
  "admin.connectors.hosts.seeAll": "Voir les hôtes", // lang: fr-ok
  "admin.connectors.table.uninstallOne":
    "Désinstaller {name} ? Ses outils et leurs règles partent avec lui, et plus aucun agent ne l'atteint.", // lang: fr-ok
  "admin.connectors.table.uninstallMany":
    "Désinstaller ces {count} connecteurs : {name} ? Leurs outils et leurs règles partent avec eux, et plus aucun agent ne les atteint.", // lang: fr-ok
  "admin.connectors.table.search":
    "Chercher par nom, type, description ou version", // lang: fr-ok
  "admin.connectors.table.create": "Ajouter un connecteur", // lang: fr-ok
  "admin.connectors.table.empty":
    "Aucun connecteur installé : ajoutez-en un depuis la bibliothèque des serveurs MCP, ou déclarez-le.", // lang: fr-ok
  "admin.connectors.detail.notFound":
    "Aucun connecteur {name} dans cette organisation.", // lang: fr-ok
  "admin.connectors.detail.about": "À propos", // lang: fr-ok
  "admin.connectors.detail.kind": "Nature et type", // lang: fr-ok
  "admin.connectors.detail.noVersion":
    "Pas encore connue : une découverte lit la version que le serveur annonce.", // lang: fr-ok
  "admin.connectors.detail.url": "URL", // lang: fr-ok
  "admin.connectors.detail.noUrl":
    "Aucune : la plateforme l'atteint autrement.", // lang: fr-ok
  "admin.connectors.detail.auth": "Authentification", // lang: fr-ok
  "admin.connectors.access.label": "Accès", // lang: fr-ok
  "admin.connectors.access.managedBy": "Géré par (groupes)", // lang: fr-ok
  "admin.connectors.access.managedByHint":
    "Vide : les administrateurs de l'organisation seulement", // lang: fr-ok
  "admin.connectors.access.usedBy": "Utilisé par (groupes)", // lang: fr-ok
  "admin.connectors.access.usedByHint": "Vide : tous les membres", // lang: fr-ok
  "admin.connectors.access.help":
    "Les membres d'un groupe gestionnaire configurent ce connecteur : ses réglages, ses secrets, sa description et sa découverte. Quand un groupe est nommé sous « Utilisé par », seules les personnes qui en font partie reçoivent les outils, dans leurs exécutions et leurs discussions. Les groupes sont ceux de l'organisation ou ceux du fournisseur d'identité. La disponibilité, ces listes, la suppression et les politiques des opérations restent à l'administrateur de l'organisation.", // lang: fr-ok
  "admin.connectors.access.save": "Enregistrer l'accès", // lang: fr-ok
  "admin.connectors.detail.installed": "Installé", // lang: fr-ok
  "admin.connectors.detail.installedOnBy": "{date} par {who}", // lang: fr-ok
  "admin.connectors.detail.fromCatalogue": "Depuis le catalogue", // lang: fr-ok
  "admin.connectors.detail.state": "État", // lang: fr-ok
  "admin.connectors.detail.lastCheck": "vérifié le {date}", // lang: fr-ok
  "admin.connectors.detail.status.needsPerson":
    "Demande la connexion d'une personne", // lang: fr-ok
  "admin.connectors.detail.status.viaOutpost":
    "Non testé d'ici : joint par un avant-poste", // lang: fr-ok
  "admin.connectors.detail.status.starting": "Démarrage", // lang: fr-ok
  "admin.connectors.detail.starting":
    "Le serveur démarre. Relancez la découverte dans une minute.", // lang: fr-ok
  "admin.connectors.detail.serverFailed":
    "La plateforme n'a pas obtenu de réponse utilisable du serveur {server}. Détails : {detail}", // lang: fr-ok
  "admin.connectors.detail.description": "Description", // lang: fr-ok
  "admin.connectors.detail.descriptionPlaceholder":
    "À quoi il sert, en une phrase", // lang: fr-ok
  "admin.connectors.detail.saveDescription": "Enregistrer la description", // lang: fr-ok
  "admin.connectors.detail.clearDescription": "L'effacer", // lang: fr-ok
  "admin.connectors.detail.noDescription": "Pas encore de description.", // lang: fr-ok
  "admin.connectors.detail.fromPlugin":
    "Celle de son plugin. Écrivez la vôtre pour la remplacer.", // lang: fr-ok
  "admin.connectors.detail.fromServer":
    "Telle que son serveur se décrit. Écrivez la vôtre pour la remplacer.", // lang: fr-ok
  "admin.connectors.detail.editDescription": "Modifier la description", // lang: fr-ok
  "admin.connectors.detail.name": "Nom", // lang: fr-ok
  "admin.connectors.detail.rename": "Renommer ou lier", // lang: fr-ok
  "admin.connectors.detail.displayName": "Nom affiché", // lang: fr-ok
  "admin.connectors.detail.link": "Lien vers l'application", // lang: fr-ok
  "admin.connectors.detail.namingHelp":
    "Laissez un champ vide pour reprendre ce que son serveur annonce. Le nom technique, {name}, ne change pas : les outils et les adresses l'utilisent.", // lang: fr-ok
  "admin.connectors.detail.saveNaming": "Enregistrer le nom et le lien", // lang: fr-ok
  "admin.connectors.detail.uninstallWithPlugin":
    "Se désinstalle avec son plugin", // lang: fr-ok
  "admin.connectors.detail.tools": "Outils ({count})", // lang: fr-ok
  "admin.connectors.detail.operations": "Opérations ({count})", // lang: fr-ok
  "admin.outposts.personalTitle": "Runners personnels", // lang: fr-ok
  "admin.outposts.personalNote":
    "Chacun est enrôlé et approuvé par son propriétaire dans Mon runner, jamais ici : vous pouvez le mettre en pause ou le révoquer, rien de plus.", // lang: fr-ok
  "admin.outpost.personalTitle": "Le runner personnel d'une personne", // lang: fr-ok
  "admin.outpost.personal":
    "Son propriétaire enrôle et approuve ses machines. Un administrateur ne peut ni enrôler, ni approuver, ni lire les appels d'un runner : seulement le mettre en pause, le révoquer ou le supprimer.", // lang: fr-ok
  "admin.notices.intro":
    "Quand quelque chose attend un membre, la plateforme le prévient sur le premier de ses canaux qui peut le joindre. Choisissez ici les canaux proposés à vos membres, et leur ordre. Chaque membre peut ensuite les ranger dans le sien, dans Mon compte.", // lang: fr-ok
  "admin.notices.webPush": "Web Push (appareils des membres)", // lang: fr-ok
  "admin.notices.webPushOn":
    "Envoyé par cette installation : rien à régler ici. Chaque membre l'active sur ses propres appareils.", // lang: fr-ok
  "admin.notices.webPushOff":
    "Non envoyé par cette installation : son opérateur n'a pas posé de clé Web Push.", // lang: fr-ok
  "admin.notices.state.ready": "Proposé", // lang: fr-ok
  "admin.notices.state.missing": "Connecteur supprimé", // lang: fr-ok
  "admin.notices.state.incomplete": "Secret manquant", // lang: fr-ok
  "admin.notices.noneYet":
    "Aucun canal n'est encore proposé : vos membres ne sont prévenus que dans la console.", // lang: fr-ok
  "admin.notices.reaches.email":
    "à l'adresse avec laquelle le membre se connecte", // lang: fr-ok
  "admin.notices.reaches.account": "au membre seul, sur le compte qu'il a lié", // lang: fr-ok
  "admin.notices.withdraw": "Ne plus proposer", // lang: fr-ok
  "admin.notices.add": "Ajouter un canal", // lang: fr-ok
  "admin.notices.offer": "Proposer {name}", // lang: fr-ok
  "admin.notices.choose": "Choisir un fournisseur", // lang: fr-ok
  "admin.notices.testFailed": "Le test n'a pas pu être envoyé.", // lang: fr-ok
  "admin.notices.test.not_reachable":
    "L'outil ne peut pas vous joindre : {reason}", // lang: fr-ok
  "admin.notices.setUp": "Configurer une nouvelle connexion", // lang: fr-ok
  "admin.notices.name": "Nom de la connexion", // lang: fr-ok
  "admin.notices.save": "Enregistrer et proposer", // lang: fr-ok
  "admin.notices.settings": "Modifier ses réglages", // lang: fr-ok
  "admin.notices.test": "M'envoyer un test", // lang: fr-ok
  "admin.notices.package": "Télécharger son application", // lang: fr-ok
  "admin.notices.packageWhy":
    "{label} n'écrit qu'aux personnes chez qui son application est installée : publiez-la là-bas.", // lang: fr-ok
  "admin.notices.packageFailed": "L'application n'a pas pu être téléchargée.", // lang: fr-ok
  "admin.notices.test.sent":
    "Envoyé : vous devriez le recevoir dans un instant.", // lang: fr-ok
  "admin.notices.test.link_account":
    "Vous n'y avez pas encore lié votre propre compte : faites-le dans Mon compte, Comptes liés, puis réessayez.", // lang: fr-ok
  "admin.notices.test.failed": "Non envoyé : {reason}", // lang: fr-ok
  "admin.notices.cannotLink":
    "Vos membres ne peuvent pas encore y lier leur compte : personne n'est joint sur ce canal.", // lang: fr-ok
  "admin.notices.addSignIn": "Ajouter le connecteur de connexion", // lang: fr-ok
  "admin.notices.failed": "Le changement n'a pas pu être enregistré.", // lang: fr-ok
  "admin.notices.read": "les canaux de notification", // lang: fr-ok
  "admin.notices.gesture": "configurer les notifications par {name}", // lang: fr-ok
  "admin.notices.orgTitle": "Les événements de l'organisation", // lang: fr-ok
  "admin.notices.orgLead":
    "Le budget mensuel d'un agent et le rapport sur la mémoire ne relèvent d'aucun projet : choisissez qui les lit.", // lang: fr-ok
  "admin.notices.orgNoConnector":
    "Aucun connecteur de l'organisation ne peut encore écrire dans un canal ou à une liste d'adresses. Ajoutez-en un dans Connecteurs.", // lang: fr-ok
  "admin.askSources.title": "Serveurs MCP que Ask peut utiliser", // lang: fr-ok
  "admin.askSources.intro":
    "Ouvrez un serveur à Ask : la discussion de chaque membre se voit proposer toutes les opérations du serveur, chacun en son nom. Le service qui expose le serveur décide de ce qu'un membre peut y faire, et Ask fait ce qu'il lui permet. Une lecture est appelée ; une écriture est une proposition que le membre confirme. La politique par opération de la page du connecteur ne filtre plus Ask : pour tenir une opération hors d'Ask, fermez le serveur à Ask ou réservez-le à des groupes.", // lang: fr-ok
  "admin.askSources.limit":
    "Au plus {n} outils sont proposés à une discussion, tous serveurs ouverts confondus.", // lang: fr-ok
  "admin.askSources.source": "Serveur", // lang: fr-ok
  "admin.askSources.readsAs": "Lu en tant que", // lang: fr-ok
  "admin.askSources.availability": "Disponibilité", // lang: fr-ok
  "admin.askSources.tools": "Outils proposés", // lang: fr-ok
  "admin.askSources.offered": "Proposé à Ask", // lang: fr-ok
  "admin.askSources.open": "Ouvrir à Ask", // lang: fr-ok
  "admin.askSources.close": "Fermer", // lang: fr-ok
  "admin.askSources.yes": "Ouvert", // lang: fr-ok
  "admin.askSources.no": "Fermé", // lang: fr-ok
  "admin.askSources.toolsOf": "{n} sur {m}", // lang: fr-ok
  "admin.askSources.leftOut": "{n} laissés de côté : {reasons}", // lang: fr-ok
  "admin.askSources.leftOutReason.over_cap": "au-delà de la limite d'outils", // lang: fr-ok
  "admin.askSources.leftOutReason.bad_name": "nom inutilisable par Ask", // lang: fr-ok
  "admin.askSources.leftOutReason.reserved": "nom réservé", // lang: fr-ok
  "admin.askSources.availabilityValue.all_projects": "Tous les projets", // lang: fr-ok
  "admin.askSources.availabilityValue.selected_projects":
    "Projets choisis (levé pour Ask)", // lang: fr-ok
  "admin.askSources.notOfferable.own_identity_only":
    "Ne répond que sous sa propre identité : il ne peut pas être lu en tant que membre.", // lang: fr-ok
  "admin.askSources.notOfferable.outpost":
    "Atteint par un avant-poste : indisponible pour Ask.", // lang: fr-ok
  "admin.askSources.notOfferable.gateway":
    "Atteint par la passerelle MCP : indisponible pour Ask.", // lang: fr-ok
  "admin.askSources.notOfferable.not_mcp": "Ce n'est pas un serveur MCP.", // lang: fr-ok
  "admin.askSources.cannotChange":
    "Seul un administrateur qui peut accorder des outils peut ouvrir ou fermer un serveur.", // lang: fr-ok
  "admin.askSources.noTools":
    "Ce serveur n'a encore aucune opération : découvrez d'abord ses outils sur la page de son connecteur.", // lang: fr-ok
  "admin.askSources.manage": "Gérer les outils", // lang: fr-ok
  "admin.askSources.empty": "Aucun connecteur dans cette organisation.", // lang: fr-ok
  "admin.askSources.search": "Chercher un serveur", // lang: fr-ok
  "admin.askSources.error": "Les serveurs n'ont pas pu être lus.", // lang: fr-ok
  "admin.askSources.notInstalled":
    "Ask n'est pas installé : les serveurs ouverts serviront dès qu'il le sera.", // lang: fr-ok
  "admin.askSources.probeFailed":
    "Impossible de demander au serveur s'il vérifie qui l'appelle (erreur réseau, délai dépassé ou erreur du serveur). Il n'a pas été ouvert : réessayez.", // lang: fr-ok
  "admin.askSources.notEnforced.unauthenticated_listing":
    "Non ouvert : ce serveur liste ses outils à une requête sans connexion. Ask compte sur le serveur pour appliquer les droits de chaque membre.", // lang: fr-ok
  "admin.askSources.notEnforced.forged_token_accepted":
    "Non ouvert : ce serveur a accepté un jeton falsifié qu'aucun fournisseur d'identité n'a émis. Ask compte sur le serveur pour appliquer les droits de chaque membre.", // lang: fr-ok
  "admin.askSources.notEnforced.foreign_audience_accepted":
    "Non ouvert : ce serveur a accepté un jeton émis pour une autre audience. Ask compte sur le serveur pour appliquer les droits de chaque membre.", // lang: fr-ok
  "admin.askSources.overrideIntro":
    "Un serveur qui liste ses outils publiquement mais vérifie les droits de chaque membre à chaque appel peut tout de même être ouvert, si vous dites pourquoi :", // lang: fr-ok
  "admin.askSources.overrideOpen": "Ouvrir {name} malgré tout…", // lang: fr-ok
  "admin.askSources.overrideTitle": "Ouvrir {name} à Ask malgré tout ?", // lang: fr-ok
  "admin.askSources.overrideBody":
    "Son serveur ne refuse pas un appelant qu'il ne peut pas identifier. Ne l'ouvrez que s'il applique les droits de chaque membre quand un outil est appelé. Votre raison est consignée dans l'audit.", // lang: fr-ok
  "admin.askSources.overrideReason": "Pourquoi ce serveur peut être ouvert", // lang: fr-ok
  "admin.askSources.overrideConfirm": "Ouvrir malgré tout", // lang: fr-ok
  "admin.askSources.overrideCancel": "Annuler", // lang: fr-ok
  "admin.askSources.overrideFailed":
    "Le serveur n'a pas été ouvert. Indiquez une raison (elle est obligatoire), puis réessayez.", // lang: fr-ok
  "admin.automationGrants.title": "Lecture sous l’identité propre du connecteur", // lang: fr-ok
  "admin.toolOffers.title": "Outils proposés par les membres", // lang: fr-ok
  "admin.toolOffers.intro": "Un membre propose une révision de son automatisation à des groupes. Lisez son script et les opérations qu'il appelle, puis approuvez-le pour ce script ou refusez-le. Révoquer une approbation arrête la planification de chaque copie prise, et dit pourquoi à chaque membre.", // lang: fr-ok
  "admin.toolOffers.none": "Aucun outil n'a été proposé.", // lang: fr-ok
  "admin.toolOffers.by": "{owner}, révision {n}, proposée le {date}", // lang: fr-ok
  "admin.toolOffers.groups": "Proposée à {names}", // lang: fr-ok
  "admin.toolOffers.script": "Le script ({digest}…)", // lang: fr-ok
  "admin.toolOffers.form": "Son formulaire demande : {names}", // lang: fr-ok
  "admin.toolOffers.reason": "Motif (dit au propriétaire, et aux membres en cas de révocation)", // lang: fr-ok
  "admin.toolOffers.approve": "Approuver ce script", // lang: fr-ok
  "admin.toolOffers.refuse": "Refuser", // lang: fr-ok
  "admin.toolOffers.revoke": "Révoquer l'approbation", // lang: fr-ok
  "admin.toolOffers.review": "Ce qui a changé", // lang: fr-ok
  "admin.toolOffers.sinceApproved": "Depuis la révision {n}, la dernière approuvée :", // lang: fr-ok
  "admin.toolOffers.firstOffer": "Aucune révision de cet outil n'a été approuvée avant : toutes les révisions sont listées, et tout le script est nouveau.", // lang: fr-ok
  "admin.toolOffers.revisionNote": "Révision {n}", // lang: fr-ok
  "admin.toolOffers.asked": "Demandé : {question}", // lang: fr-ok
  "admin.toolOffers.diff": "Modifications du script approuvé", // lang: fr-ok
  "admin.toolOffers.diffTruncated": "Les modifications sont trop longues et ont été coupées : lisez le script entier ci-dessous.", // lang: fr-ok
  "admin.toolOffers.noChange": "Le script est celui qui a été approuvé.", // lang: fr-ok
  "admin.toolOffers.replay": "Son dernier rejeu sur les mêmes données", // lang: fr-ok
  "admin.toolOffers.figure": "Chiffre", // lang: fr-ok
  "admin.toolOffers.before": "Avant", // lang: fr-ok
  "admin.toolOffers.after": "Après", // lang: fr-ok
  "admin.toolOffers.difference": "Écart", // lang: fr-ok
  "admin.toolOffers.noReplay": "Il n'a pas été rejoué sur les données d'une exécution précédente.", // lang: fr-ok
  "admin.askSources.automationsToo": "Ouvrir un connecteur ici permet aussi aux automatisations des membres de le lire, en leur nom.", // lang: fr-ok
  "admin.askSources.automationsLink": "Le tenir hors des planifications dans Automatisations", // lang: fr-ok
  "admin.automationsPage.reachTitle": "Comment une automatisation atteint un connecteur", // lang: fr-ok
  "admin.automationsPage.reachPerson": "Au nom du membre : un administrateur ouvre le connecteur dans Ask, puis chaque propriétaire accepte les lectures avant que sa planification ne tourne.", // lang: fr-ok
  "admin.automationsPage.reachConnector": "Sous l'identité propre du connecteur : un administrateur accorde ses lectures ici, à des membres et des groupes nommés.", // lang: fr-ok
  "admin.automationsPage.off": "Les automatisations sont désactivées dans cette organisation : rien ne s'exécute. Les réglages de cette page sont conservés.", // lang: fr-ok
  "admin.automationsPage.personTitle": "Lecture au nom du membre", // lang: fr-ok
  "admin.automationsPage.personIntro": "Les connecteurs ouverts à Ask. L'automatisation d'un membre les lit avec les droits de ce membre.", // lang: fr-ok
  "admin.automationsPage.personManage": "Ouvrir ou fermer un connecteur dans Ask", // lang: fr-ok
  "admin.automationsPage.personReading": "Lecture des connecteurs…", // lang: fr-ok
  "admin.automationsPage.personError": "Les connecteurs n'ont pas pu être lus. Rechargez la page.", // lang: fr-ok
  "admin.automationsPage.personForbidden": "Seul un administrateur de l'organisation voit ces connecteurs.", // lang: fr-ok
  "admin.automationsPage.personEmpty": "Aucun connecteur n'est ouvert à Ask : aucune automatisation ne lit quoi que ce soit au nom d'un membre.", // lang: fr-ok
  "admin.automationsPage.reads": "{n} lectures", // lang: fr-ok
  "admin.automationsPage.readsOne": "1 lecture", // lang: fr-ok
  "admin.automationsPage.forbidden": "{n} lectures sont interdites par la politique : une planification ne les fait jamais, un membre le peut encore à la main.", // lang: fr-ok
  "admin.automationsPage.forbiddenOne": "1 lecture est interdite par la politique : une planification ne la fait jamais, un membre le peut encore à la main.", // lang: fr-ok
  "admin.automationsPage.groups": "Réservé aux membres de : {names}", // lang: fr-ok
  "admin.automationsPage.everyone": "Tous les membres", // lang: fr-ok
  "admin.automationsPage.scheduledReads": "Les automatisations planifiées peuvent le lire", // lang: fr-ok
  "admin.automationsPage.scheduledReadsOf": "Les automatisations planifiées peuvent lire {name}", // lang: fr-ok
  "admin.automationsPage.cannotChange": "Vous ne pouvez pas changer ces interrupteurs : demandez à un administrateur de l'organisation.", // lang: fr-ok
  "admin.automationsPage.offTitle": "Arrêter les lectures planifiées de {name} ?", // lang: fr-ok
  "admin.automationsPage.offBody": "Les planifications qui le lisent s'arrêtent à leur prochaine exécution, et leurs propriétaires sont prévenus. Ask et les exécutions à la main ne changent pas.", // lang: fr-ok
  "admin.automationsPage.offConfirm": "Arrêter les lectures planifiées", // lang: fr-ok
  "admin.automationsPage.cancel": "Annuler", // lang: fr-ok
  "admin.automationsPage.switchFailed": "Le changement n'a pas abouti. Réessayez dans un instant.", // lang: fr-ok
  "admin.automationsPage.listTitle": "Automatisations planifiées", // lang: fr-ok
  "admin.automationsPage.listIntro": "Les automatisations planifiées de tous les membres. Leur nom n'est pas affiché : il appartient à leur propriétaire.", // lang: fr-ok
  "admin.automationsPage.listReading": "Lecture des automatisations planifiées…", // lang: fr-ok
  "admin.automationsPage.listError": "Les automatisations planifiées n'ont pas pu être lues.", // lang: fr-ok
  "admin.automationsPage.listForbidden": "Seul un administrateur de l'organisation voit les automatisations planifiées.", // lang: fr-ok
  "admin.automationsPage.listEmpty": "Aucune automatisation n'est planifiée.", // lang: fr-ok
  "admin.automationsPage.retry": "Réessayer", // lang: fr-ok
  "admin.automationsPage.more": "Afficher la suite", // lang: fr-ok
  "admin.automationsPage.state.on": "Active", // lang: fr-ok
  "admin.automationsPage.state.off": "Désactivée (par son propriétaire)", // lang: fr-ok
  "admin.automationsPage.state.stopped": "Arrêtée", // lang: fr-ok
  "admin.automationsPage.state.suspended": "Suspendue", // lang: fr-ok
  "admin.automationsPage.when": "Quand", // lang: fr-ok
  "admin.automationsPage.uses": "Lectures et écritures", // lang: fr-ok
  "admin.automationsPage.noTools": "Aucun connecteur", // lang: fr-ok
  "admin.automationsPage.readsBy": "Lectures ({n}), au nom du membre", // lang: fr-ok
  "admin.automationsPage.readsByConnector": "Lectures ({n}), sous l'identité propre du connecteur", // lang: fr-ok
  "admin.automationsPage.writesBy": "Écritures proposées ({n})", // lang: fr-ok
  "admin.automationsPage.agreement": "Accord", // lang: fr-ok
  "admin.automationsPage.agreement.not_needed": "Pas nécessaire", // lang: fr-ok
  "admin.automationsPage.agreement.none": "Pas donné", // lang: fr-ok
  "admin.automationsPage.agreement.active": "Donné", // lang: fr-ok
  "admin.automationsPage.agreement.expired": "Expiré", // lang: fr-ok
  "admin.automationsPage.agreement.suspended": "Ne tient plus", // lang: fr-ok
  "admin.automationsPage.agreementEnds": "{state}, jusqu'au {date}", // lang: fr-ok
  "admin.automationsPage.agreementEnded": "{state}, le {date}", // lang: fr-ok
  "admin.automationsPage.nextRun": "Prochaine exécution", // lang: fr-ok
  "admin.automationsPage.noNextRun": "Aucune", // lang: fr-ok
  "admin.automationsPage.nothingRuns": "Aucune : les automatisations sont désactivées", // lang: fr-ok
  "admin.automationsPage.lastRun": "Dernière exécution", // lang: fr-ok
  "admin.automationsPage.lastRunValue": "{state}, le {date}", // lang: fr-ok
  "admin.automationsPage.outcome.running": "En cours", // lang: fr-ok
  "admin.automationsPage.outcome.succeeded": "Réussie", // lang: fr-ok
  "admin.automationsPage.outcome.failed": "Échouée", // lang: fr-ok
  "admin.automationsPage.neverRun": "Jamais exécutée", // lang: fr-ok
  "admin.automationsPage.refused": "Une exécution planifiée ne peut pas faire ces lectures :", // lang: fr-ok
  "admin.automationsPage.refusedCode.forbidden_by_policy": "interdite par la politique", // lang: fr-ok
  "admin.automationsPage.refusedCode.connector_off_schedule": "les lectures planifiées de son connecteur sont arrêtées", // lang: fr-ok
  "admin.automationsPage.suspendedOn": "Suspendue le {date} : {reason}", // lang: fr-ok
  "admin.automationsPage.suspendedOnBy": "Suspendue le {date} par {by} : {reason}", // lang: fr-ok
  "admin.automationsPage.suspend": "Suspendre", // lang: fr-ok
  "admin.automationsPage.suspendOf": "Suspendre l'automatisation de {owner}", // lang: fr-ok
  "admin.automationsPage.suspendTitle": "Suspendre cette automatisation de {owner} ?", // lang: fr-ok
  "admin.automationsPage.suspendBody": "Aucune exécution planifiée ne démarre tant qu'un administrateur ne l'a pas reprise. Son propriétaire est prévenu, et peut toujours la lancer à la main.", // lang: fr-ok
  "admin.automationsPage.suspendReason": "Motif (obligatoire) : son propriétaire le lit", // lang: fr-ok
  "admin.automationsPage.suspendConfirm": "Suspendre", // lang: fr-ok
  "admin.automationsPage.suspendFailed": "L'automatisation n'a pas été suspendue. Réessayez dans un instant.", // lang: fr-ok
  "admin.automationsPage.resume": "Reprendre", // lang: fr-ok
  "admin.automationsPage.resumeOf": "Reprendre l'automatisation de {owner}", // lang: fr-ok
  "admin.automationsPage.resumeFailed": "L'automatisation n'a pas été reprise. Réessayez dans un instant.", // lang: fr-ok
  "admin.automations.title": "Automatisations", // lang: fr-ok
  "admin.automations.intro":
    "Une automatisation est la recette d'une personne qui appelle ses connecteurs : l'assistant maison écrit son script à partir des lectures qu'il a faites dans la discussion, et chaque écriture qu'elle ferait est proposée en un lot que sa propriétaire confirme.", // lang: fr-ok
  "admin.automations.label": "Les recettes peuvent appeler des connecteurs", // lang: fr-ok
  "admin.automations.option.off": "Non", // lang: fr-ok
  "admin.automations.option.on": "Oui", // lang: fr-ok
  "admin.automations.meaning.off":
    "Une fabrication ne lit que les fichiers de la discussion, comme avant. Une recette qui nomme des connecteurs est refusée quand elle est proposée, relancée ou planifiée, et son calendrier s'arrête.", // lang: fr-ok
  "admin.automations.meaning.on":
    "L'assistant maison peut proposer une recette qui lit les connecteurs que sa propriétaire atteint dans Ask et propose des écritures ; les membres la lancent à la main ou sur un calendrier.", // lang: fr-ok
  "admin.automations.save": "Enregistrer", // lang: fr-ok
  "admin.automations.saved": "Enregistré", // lang: fr-ok
  "admin.codeSessions.title": "Sessions de code", // lang: fr-ok
  "admin.codeSessions.intro":
    "Une session de code ouvre l'outil de programmation d'une personne sur sa propre machine, sur un projet de l'organisation, avec une clé de modèle à elle qui expire avec la session.", // lang: fr-ok
  "admin.codeSessions.guarantee":
    "Une session locale garantit que sa clé et son jeton de projet lui sont propres, plafonnés, révocables sur demande et journalisés, et que ce qu'elle dépense par la clé de l'organisation est compté. Elle ne garantit pas ce qui se passe sur la machine de la personne : l'outil, le clone et ce qui y est tapé lui appartiennent, et une session sur l'abonnement personnel dépense ce que nous ne pouvons pas lire.", // lang: fr-ok
  "admin.codeSessions.setting":
    "Les membres peuvent ouvrir des sessions de code", // lang: fr-ok
  "admin.codeSessions.option.off": "Non", // lang: fr-ok
  "admin.codeSessions.option.on": "Oui", // lang: fr-ok
  "admin.codeSessions.budget": "Budget d'une session (USD)", // lang: fr-ok
  "admin.codeSessions.hours": "Session la plus longue (heures, de 1 à 12)", // lang: fr-ok
  "admin.codeSessions.save": "Enregistrer", // lang: fr-ok
  "admin.codeSessions.saved": "Enregistré", // lang: fr-ok
  "admin.codeSessions.invalid":
    "Le budget est un montant positif et la session la plus longue un nombre entier d'heures de 1 à 12.", // lang: fr-ok
  "admin.codeSessions.open": "Sessions ouvertes", // lang: fr-ok
  "admin.codeSessions.none": "Aucune session de code n'est ouverte.", // lang: fr-ok
  "admin.codeSessions.reading": "les sessions de code", // lang: fr-ok
  "admin.codeSessions.person": "Personne", // lang: fr-ok
  "admin.codeSessions.project": "Projet", // lang: fr-ok
  "admin.codeSessions.item": "Dossier", // lang: fr-ok
  "admin.codeSessions.tool": "Outil", // lang: fr-ok
  "admin.codeSessions.credential": "Identifiant", // lang: fr-ok
  "admin.codeSessions.opened": "Ouverte", // lang: fr-ok
  "admin.codeSessions.spent": "Dépensé", // lang: fr-ok
  "admin.codeSessions.revoke": "Révoquer", // lang: fr-ok
  "admin.codeSessions.revokeOf": "la session de code de", // lang: fr-ok
  "admin.codeSessions.revokeQuestion":
    "maintenant ? Sa clé et son jeton cessent de fonctionner aussitôt et le dossier qu'elle avait mis en pause est libéré.", // lang: fr-ok
  "admin.codeSessions.revokeConfirm": "Révoquer la session", // lang: fr-ok
  "admin.automationGrants.whenOff":
    "Les automatisations sont désactivées dans cette organisation : ces autorisations sont conservées, et ne prennent effet qu'une fois qu'un administrateur active les automatisations ci-dessus.", // lang: fr-ok
  "admin.automationGrants.intro":
    "Un connecteur qui ne répond que sous sa propre identité n'est jamais proposé à Ask. Accordez certaines de ses opérations de lecture à des membres ou des groupes nommés, pour leurs automatisations : chaque appel est vérifié contre l'autorisation avant de partir et fait sous l'identité du connecteur, à la main comme sur un calendrier. Une écriture n'est jamais accordée. Une autorisation expire dans l'année et peut être révoquée ; chaque autorisation et chaque révocation est journalisée.", // lang: fr-ok
  "admin.automationGrants.error": "Les autorisations n'ont pas pu être lues.", // lang: fr-ok
  "admin.automationGrants.empty": "Aucune autorisation pour l'instant.", // lang: fr-ok
  "admin.automationGrants.connector": "Connecteur", // lang: fr-ok
  "admin.automationGrants.operations": "Opérations de lecture", // lang: fr-ok
  "admin.automationGrants.who": "Membres et groupes", // lang: fr-ok
  "admin.automationGrants.expires": "Expire le", // lang: fr-ok
  "admin.automationGrants.state": "État", // lang: fr-ok
  "admin.automationGrants.stateValue.live": "Active", // lang: fr-ok
  "admin.automationGrants.stateValue.expired": "Expirée", // lang: fr-ok
  "admin.automationGrants.stateValue.revoked": "Révoquée", // lang: fr-ok
  "admin.automationGrants.revoke": "Révoquer", // lang: fr-ok
  "admin.automationGrants.noneGrantable":
    "Aucun connecteur ne répond sous sa seule identité : il n'y a rien à accorder.", // lang: fr-ok
  "admin.automationGrants.formTitle": "Accorder des lectures", // lang: fr-ok
  "admin.automationGrants.pickConnector": "Choisir un connecteur", // lang: fr-ok
  "admin.automationGrants.constraintFor": "Contrainte d'arguments de {name}", // lang: fr-ok
  "admin.automationGrants.search": "Rechercher une opération", // lang: fr-ok
  "admin.automationGrants.noMatch": "Aucune opération ne correspond.", // lang: fr-ok
  "admin.automationGrants.noDescription": "Sans description", // lang: fr-ok
  "admin.automationGrants.undescribed": "Cette opération n'a pas de description : demandez à qui gère le connecteur ce qu'elle renvoie", // lang: fr-ok
  "admin.automationGrants.limits.title": "Limiter ce qu'on peut lui demander", // lang: fr-ok
  "admin.automationGrants.limits.leftOut": "Un appel qui omet un argument limité est refusé. Un argument sans limite peut prendre n'importe quelle valeur.", // lang: fr-ok
  "admin.automationGrants.limits.reading": "Lecture des arguments…", // lang: fr-ok
  "admin.automationGrants.limits.unreadable": "Les arguments n'ont pas pu être lus. Limitez-les sous Avancé, ou choisissez de nouveau le connecteur.", // lang: fr-ok
  "admin.automationGrants.limits.noArgument": "Cette opération ne déclare aucun argument.", // lang: fr-ok
  "admin.automationGrants.limits.advancedOnly": "Ne peut être limité que sous Avancé.", // lang: fr-ok
  "admin.automationGrants.limits.modeOf": "Limite de {name} pour {operation}", // lang: fr-ok
  "admin.automationGrants.limits.modeNone": "Aucune limite", // lang: fr-ok
  "admin.automationGrants.limits.modeValues": "Exactement ces valeurs", // lang: fr-ok
  "admin.automationGrants.limits.modeRange": "Entre un minimum et un maximum", // lang: fr-ok
  "admin.automationGrants.limits.modeTrue": "Doit être vrai", // lang: fr-ok
  "admin.automationGrants.limits.modeFalse": "Doit être faux", // lang: fr-ok
  "admin.automationGrants.limits.valuesOf": "Valeurs de {name} pour {operation}", // lang: fr-ok
  "admin.automationGrants.limits.onePerLine": "Une valeur par ligne", // lang: fr-ok
  "admin.automationGrants.limits.min": "Minimum", // lang: fr-ok
  "admin.automationGrants.limits.max": "Maximum", // lang: fr-ok
  "admin.automationGrants.limits.minOf": "Minimum de {name} pour {operation}", // lang: fr-ok
  "admin.automationGrants.limits.maxOf": "Maximum de {name} pour {operation}", // lang: fr-ok
  "admin.automationGrants.limits.advanced": "Avancé : la règle en JSON Schema", // lang: fr-ok
  "admin.automationGrants.limits.handWritten": "La règle sous Avancé a été écrite à la main : les champs ne peuvent pas la montrer. Elle est gardée telle quelle. Videz-la pour utiliser les champs.", // lang: fr-ok
  "admin.automationGrants.limits.badJson": "La règle sous Avancé n'est pas un JSON valide. Corrigez-la ou videz-la.", // lang: fr-ok
  "admin.automationGrants.limits.warning": "Aucune limite : ils peuvent lire tout ce que cette opération renvoie.", // lang: fr-ok
  "admin.automationGrants.limits.noValue": "{name} : donnez une valeur pour {argument}, ou choisissez « Aucune limite ».", // lang: fr-ok
  "admin.automationGrants.limits.notNumber": "{name} : {argument} attend un nombre, avec un point pour les décimales.", // lang: fr-ok
  "admin.automationGrants.limits.notInteger": "{name} : {argument} attend un nombre entier.", // lang: fr-ok
  "admin.automationGrants.limits.emptyRange": "{name} : le minimum de {argument} dépasse son maximum.", // lang: fr-ok
  "admin.automationGrants.limits.none": "aucune limite", // lang: fr-ok
  "admin.automationGrants.limits.custom": "une règle particulière", // lang: fr-ok
  "admin.automationGrants.limits.showRule": "Voir la règle de {name}", // lang: fr-ok
  "admin.automationGrants.limits.only": "uniquement {limits}", // lang: fr-ok
  "admin.automationGrants.limits.and": " et ", // lang: fr-ok
  "admin.automationGrants.limits.or": " ou ", // lang: fr-ok
  "admin.automationGrants.limits.equals": "{name} = {values}", // lang: fr-ok
  "admin.automationGrants.limits.between": "{name} entre {min} et {max}", // lang: fr-ok
  "admin.automationGrants.limits.atLeast": "{name} au moins {min}", // lang: fr-ok
  "admin.automationGrants.limits.atMost": "{name} au plus {max}", // lang: fr-ok
  "admin.automationGrants.limits.true": "vrai", // lang: fr-ok
  "admin.automationGrants.limits.false": "faux", // lang: fr-ok
  "admin.automationGrants.members": "Membres", // lang: fr-ok
  "admin.automationGrants.groups": "Groupes", // lang: fr-ok
  "admin.automationGrants.reason": "Pourquoi", // lang: fr-ok
  "admin.automationGrants.grant": "Accorder", // lang: fr-ok
  "admin.automationGrants.badConstraint":
    "La contrainte de {name} n'est pas un JSON valide.", // lang: fr-ok
  "admin.automationGrants.failed":
    "La modification n'a pas été enregistrée. Réessayez.", // lang: fr-ok
  "admin.capacity.title": "Capacité des exécutions", // lang: fr-ok
  "admin.capacity.introPlatform": "Combien d'exécutions tiennent une place et combien en attendent une, par projet, et avec quels réglages l'exécuteur tourne, tels que son worker les a relevés en dernier. Les réglages viennent des valeurs runner du chart ; l'occupation, des exécutions elles-mêmes.", // lang: fr-ok
  "admin.capacity.introOrganisations": "Combien d'exécutions des projets de vos organisations tiennent une place et combien en attendent une. Les réglages de l'instance sont pour l'administrateur de la plateforme.", // lang: fr-ok
  "admin.capacity.reading": "la capacité", // lang: fr-ok
  "admin.capacity.agentsRunning": "Agents en cours", // lang: fr-ok
  "admin.capacity.jobsRunning": "Étapes job en cours", // lang: fr-ok
  "admin.capacity.queued": "Exécutions en attente", // lang: fr-ok
  "admin.capacity.longestWait": "Attente la plus longue", // lang: fr-ok
  "admin.capacity.idle": "Aucune exécution ne tient de place ni n'en attend.", // lang: fr-ok
  "admin.capacity.project": "Projet", // lang: fr-ok
  "admin.capacity.agents": "Agents actifs", // lang: fr-ok
  "admin.capacity.jobs": "Jobs actifs", // lang: fr-ok
  "admin.capacity.waiting": "En attente", // lang: fr-ok
  "admin.capacity.wait": "Attente", // lang: fr-ok
  "admin.capacity.atShare": "à sa part", // lang: fr-ok
  "admin.capacity.byOrganisationLimit": "{count} à la limite de l'organisation", // lang: fr-ok
  "admin.capacity.noReport": "Aucun exécuteur n'a encore relevé ses réglages : le worker de l'exécuteur les relève à son démarrage puis toutes les cinq minutes.", // lang: fr-ok
  "admin.capacity.reported": "relevé {when}", // lang: fr-ok
  "admin.capacity.stale": "périmé", // lang: fr-ok
  "admin.capacity.noCeiling": "sans plafond", // lang: fr-ok
  "admin.capacity.agentSlots": "Places d'agents", // lang: fr-ok
  "admin.capacity.jobSlots": "Places de jobs", // lang: fr-ok
  "admin.capacity.share": "Places d'agents par projet", // lang: fr-ok
  "admin.capacity.warmPool": "Pool préchauffé", // lang: fr-ok
  "admin.capacity.warmPoolValue": "{ready} prêts sur {desired}", // lang: fr-ok
  "admin.capacity.defaultClass": "la classe par défaut du cluster", // lang: fr-ok
  "admin.capacity.executor.agent_sandbox": "Sandboxes d'agents", // lang: fr-ok
  "admin.capacity.executor.k8s_job": "Jobs Kubernetes", // lang: fr-ok
  "admin.capacity.namespace": "Dans le namespace {namespace}", // lang: fr-ok
  "admin.capacity.isolation": "Isolation de l'agent", // lang: fr-ok
  "admin.capacity.podRequests": "Une exécution réserve", // lang: fr-ok
  "admin.capacity.podLimits": "Une exécution peut utiliser", // lang: fr-ok
  "admin.capacity.workspace": "Espace de travail d'une exécution", // lang: fr-ok
  "admin.capacity.workspaceValue": "{size} sur {storageClass}", // lang: fr-ok
  "admin.capacity.scratch": "Espace temporaire d'une exécution", // lang: fr-ok
  "admin.capacity.scratchLine": "Espace temporaire {name} : {size}", // lang: fr-ok
  "admin.capacity.containers": "Détail par conteneur", // lang: fr-ok
  "admin.capacity.usage": "Utilisé par toutes maintenant", // lang: fr-ok
  "admin.capacity.usagePods": "Pods d'exécution", // lang: fr-ok
  "admin.capacity.container": "Conteneur", // lang: fr-ok
  "admin.capacity.quotaScope": "Chaque barre compte tout le namespace, pas seulement les exécutions.", // lang: fr-ok
  "admin.capacity.resource.cpu": "Processeur", // lang: fr-ok
  "admin.capacity.resource.memory": "Mémoire", // lang: fr-ok
  "admin.capacity.resource.storage": "Stockage", // lang: fr-ok
  "admin.capacity.resource.other": "Autres limites", // lang: fr-ok
  "admin.capacity.classOthers": "Aucune exécution n'écrit ici, seulement les autres services du namespace.", // lang: fr-ok
  "admin.capacity.quota.reserved": "Réservé", // lang: fr-ok
  "admin.capacity.quota.ceiling": "Maximum", // lang: fr-ok
  "admin.capacity.quota.allClasses": "Toutes classes confondues", // lang: fr-ok
  "admin.capacity.quota.size": "Taille", // lang: fr-ok
  "admin.capacity.quota.value": "{used} sur {hard}", // lang: fr-ok
  "admin.capacity.quota.source": "Selon le ResourceQuota {quota}", // lang: fr-ok
  "admin.capacity.quota.requestsCpu": "Processeur réservé", // lang: fr-ok
  "admin.capacity.quota.limitsCpu": "Processeur maximum", // lang: fr-ok
  "admin.capacity.quota.requestsMemory": "Mémoire réservée", // lang: fr-ok
  "admin.capacity.quota.limitsMemory": "Mémoire maximum", // lang: fr-ok
  "admin.capacity.quota.storage": "Stockage", // lang: fr-ok
  "admin.capacity.quota.volumes": "Volumes persistants", // lang: fr-ok
  "admin.capacity.quota.pods": "Nombre de pods", // lang: fr-ok
  "admin.capacity.quota.loadBalancers": "Équilibreurs de charge", // lang: fr-ok
  "admin.capacity.dashboard": "Tableau de bord", // lang: fr-ok
  "admin.capacity.gaps": "Ce que l'exécuteur n'a pas pu lire", // lang: fr-ok
  "admin.home.todo": "À traiter", // lang: fr-ok
  "admin.home.todoNone": "Rien n'attend votre décision.", // lang: fr-ok
  "admin.home.egress": "Demandes d'accès réseau", // lang: fr-ok
  "admin.home.mcp": "Demandes de serveur MCP", // lang: fr-ok
  "admin.home.budgets": "Budgets proches du plafond ou dépassés", // lang: fr-ok
  "admin.home.spend": "Dépenses du mois", // lang: fr-ok
  "admin.home.detail": "Détail", // lang: fr-ok
  "admin.home.ofBudget": "sur {budget} de budget", // lang: fr-ok
  "admin.home.noBudget": "aucun budget défini", // lang: fr-ok
  "admin.home.chart": "Dépenses par jour ce mois-ci ; le jour le plus élevé est à {amount}", // lang: fr-ok
  "admin.home.today": "Aujourd'hui", // lang: fr-ok
  "admin.home.runs": "Exécutions", // lang: fr-ok
  "admin.home.capacity": "Capacité", // lang: fr-ok
  "admin.home.running": "en cours", // lang: fr-ok
  "admin.home.agents": "Agents", // lang: fr-ok
  "admin.home.jobs": "Étapes de calcul", // lang: fr-ok
  "admin.home.queued": "En file d'attente", // lang: fr-ok
  "admin.home.reading": "les chiffres", // lang: fr-ok
  "admin.home.about.settings": "Nom, devise, langue et règles des exécutions", // lang: fr-ok
  "admin.home.about.policyCeiling": "Budgets, tours et tentatives qu'aucun projet ne dépasse", // lang: fr-ok
  "admin.home.about.costs": "Le coût par projet, agent et modèle", // lang: fr-ok
  "admin.home.about.members": "Inviter, donner un rôle, retirer", // lang: fr-ok
  "admin.home.about.groups": "Les équipes auxquelles un workflow s'adresse", // lang: fr-ok
  "admin.home.about.identity": "Connexion et provisionnement", // lang: fr-ok
  "admin.home.about.egress": "Hôtes ouverts, demandes et refus", // lang: fr-ok
  "admin.home.about.outposts": "Exécuteurs installés sur votre réseau", // lang: fr-ok
  "admin.home.about.audit": "Qui a fait quoi, et quand", // lang: fr-ok
  "admin.home.about.models": "Le catalogue et les modèles par défaut", // lang: fr-ok
  "admin.home.about.providers": "Passerelles, clés et comptes", // lang: fr-ok
  "admin.home.about.dataClasses": "Quel modèle peut lire quelles données", // lang: fr-ok
  "admin.home.about.remoteAgents": "Agents hébergés ailleurs", // lang: fr-ok
  "admin.home.about.ask": "Qui peut l'utiliser, et ses sources", // lang: fr-ok
  "admin.home.about.automations": "Ce que les recettes planifiées peuvent faire", // lang: fr-ok
  "admin.home.about.spaces": "Les espaces des membres : ce qu'ils peuvent dépenser et joindre", // lang: fr-ok
  "admin.home.about.apps": "Les clients d'un partenaire et les applications qu'ils ouvrent", // lang: fr-ok
  "admin.home.about.codeSessions": "Coder depuis un poste ou un éditeur", // lang: fr-ok
  "admin.home.about.artifacts": "Partage et pages publiées", // lang: fr-ok
  "admin.home.about.notifications": "Canaux et règles d'envoi", // lang: fr-ok
  "admin.home.about.platform": "Exécuteurs, capacité et clés de passerelle", // lang: fr-ok
  "admin.home.about.dataRetention": "Ce qui est gardé dans la base, et combien de temps", // lang: fr-ok
  "admin.home.about.githubApp": "L'application au nom de laquelle l'instance agit", // lang: fr-ok
  "admin.home.about.edition": "Licence et fonctions incluses", // lang: fr-ok
  "admin.usage.intro":
    "Combien de personnes ont été actives et combien d'agents ont travaillé en même temps, par mois UTC. Une personne est active quand elle écrit à un assistant ou lance un travail ; lire, approuver et se connecter ne comptent pas. Des nombres seulement, jamais un nom.", // lang: fr-ok
  "admin.usage.thisOrg": "Cette organisation", // lang: fr-ok
  "admin.usage.everyOrg": "Toutes les organisations", // lang: fr-ok
  "admin.usage.forbidden": "Seul un administrateur de cette organisation peut lire son usage.", // lang: fr-ok
  "admin.usage.period": "Période", // lang: fr-ok
  "admin.usage.lastMonths": "{n} derniers mois", // lang: fr-ok
  "admin.usage.csv": "Télécharger le CSV", // lang: fr-ok
  "admin.usage.reading": "l'usage", // lang: fr-ok
  "admin.usage.back": "Retour à toutes les organisations", // lang: fr-ok
  "admin.usage.noOrg": "Organisation introuvable.", // lang: fr-ok
  "admin.usage.byMonth": "Mois par mois", // lang: fr-ok
  "admin.usage.month": "Mois", // lang: fr-ok
  "admin.usage.organisation": "Organisation", // lang: fr-ok
  "admin.usage.detail": "Détail d'un mois", // lang: fr-ok
  "admin.usage.state.open": "En cours", // lang: fr-ok
  "admin.usage.state.closing": "Clôture en cours", // lang: fr-ok
  "admin.usage.state.closed": "Définitif", // lang: fr-ok
  "admin.usage.state.unknown": "Non enregistré", // lang: fr-ok
  "admin.usage.partial": "Partiel", // lang: fr-ok
  "admin.usage.unknownNote": "L'activité n'était pas enregistrée ce mois-là : il n'y a pas de chiffre. Cela ne veut pas dire que personne n'était actif.", // lang: fr-ok
  "admin.usage.unborn": "L'organisation n'existait pas encore.", // lang: fr-ok
  "admin.usage.closingNote": "Le mois est terminé ; ses chiffres deviennent définitifs deux jours après sa fin.", // lang: fr-ok
  "admin.usage.since.partial":
    "Les personnes sont enregistrées depuis le {date} : celles qui n'ont été actives qu'avant cette date manquent. Les agents, le travail et les dépenses couvrent tout le mois.", // lang: fr-ok
  "admin.usage.since.born": "L'organisation a été créée le {date}.", // lang: fr-ok
  "admin.usage.boundOne":
    "{n} exécution a attendu la réponse d'une personne. Cette attente n'est pas enregistrée à part : le pic et les heures d'agent sont donc des maximums.", // lang: fr-ok
  "admin.usage.boundMany":
    "{n} exécutions ont attendu la réponse d'une personne. Cette attente n'est pas enregistrée à part : le pic et les heures d'agent sont donc des maximums.", // lang: fr-ok
  "admin.usage.people": "Personnes actives", // lang: fr-ok
  "admin.usage.peakLong": "Agents en même temps, au pic", // lang: fr-ok
  "admin.usage.peak": "Pic d'agents", // lang: fr-ok
  "admin.usage.peakAt": "Pic atteint", // lang: fr-ok
  "admin.usage.reached": "Atteint le {when}", // lang: fr-ok
  "admin.usage.noAgent": "Aucun agent n'a travaillé", // lang: fr-ok
  "admin.usage.hours": "Heures d'agent", // lang: fr-ok
  "admin.usage.spend": "Dépenses de modèles", // lang: fr-ok
  "admin.usage.appPeople": "Personnes des applications", // lang: fr-ok
  "admin.usage.appPeopleHint": "les personnes des clients, à part des personnes actives", // lang: fr-ok
  "admin.usage.doors": "Personnes actives par porte d'entrée", // lang: fr-ok
  "admin.usage.doorsNoteOne":
    "Une personne passée par deux portes compte dans les deux : leur somme ne fait pas le total de {n} personne active. Les messages écrits dans un canal de discussion ne sont pas comptés.", // lang: fr-ok
  "admin.usage.doorsNoteMany":
    "Une personne passée par deux portes compte dans les deux : leur somme ne fait pas le total de {n} personnes actives. Les messages écrits dans un canal de discussion ne sont pas comptés.", // lang: fr-ok
  "admin.usage.door.console": "Console", // lang: fr-ok
  "admin.usage.door.embed": "Assistant intégré à un site", // lang: fr-ok
  "admin.usage.door.cli": "Ligne de commande", // lang: fr-ok
  "admin.usage.door.editor": "Éditeur", // lang: fr-ok
  "admin.usage.door.code_session": "Session de code", // lang: fr-ok
  "admin.usage.door.api": "Jeton d'API", // lang: fr-ok
  "admin.usage.door.mcp": "Son propre assistant IA (MCP)", // lang: fr-ok
  "admin.usage.departments": "Personnes actives par service", // lang: fr-ok
  "admin.usage.noDepartment": "Sans service", // lang: fr-ok
  "admin.usage.otherDepartments": "Services plus petits, ensemble", // lang: fr-ok
  "admin.usage.departmentsNote": "Un service de moins de {n} personnes actives n'est pas nommé.", // lang: fr-ok
  "admin.usage.withheld": "Les personnes des services plus petits sont moins de {n} au total : leur nombre n'est pas donné.", // lang: fr-ok
  "admin.usage.nobody": "Personne n'a été actif.", // lang: fr-ok
  "admin.usage.work": "Tâches terminées, par origine", // lang: fr-ok
  "admin.usage.origin": "Origine", // lang: fr-ok
  "admin.usage.origin.finding": "Un constat", // lang: fr-ok
  "admin.usage.origin.digest": "Une synthèse de constats", // lang: fr-ok
  "admin.usage.origin.person": "Une personne", // lang: fr-ok
  "admin.usage.origin.automation": "Une automatisation", // lang: fr-ok
  "admin.usage.origin.derived": "Une autre tâche", // lang: fr-ok
  "admin.usage.origin.other": "Autre", // lang: fr-ok
  "admin.usage.ending.delivered": "Livrées", // lang: fr-ok
  "admin.usage.ending.declined": "Refusées", // lang: fr-ok
  "admin.usage.ending.cancelled": "Annulées", // lang: fr-ok
  "admin.usage.total": "Total", // lang: fr-ok
  "admin.usage.noTotal":
    "Pas de total : une personne peut être active dans deux organisations, et leurs pics n'ont pas lieu au même instant.", // lang: fr-ok
  "admin.home.about.usage": "Personnes actives et agents au travail, par mois", // lang: fr-ok
  "admin.settings.runRules": "Règles des exécutions", // lang: fr-ok
  "admin.settings.identifier": "Identifiant", // lang: fr-ok
  "admin.settings.save": "Enregistrer les réglages", // lang: fr-ok
  "admin.settings.saved": "Réglages enregistrés", // lang: fr-ok
  "admin.settings.about": "À propos de {title}", // lang: fr-ok
  "admin.retention.title": "Conservation des données", // lang: fr-ok
  "admin.retention.intro": "Ce qui grossit dans la base, et combien de temps chaque sorte est gardée. Les règles sont fixées par le déploiement. Le détail d’un run n’est supprimé qu’une fois son résumé dans le journal d’audit, et ces règles n’élaguent jamais le journal d’audit.", // lang: fr-ok
  "admin.retention.reading": "la conservation des données", // lang: fr-ok
  "admin.retention.what": "Quoi", // lang: fr-ok
  "admin.retention.size": "Taille sur disque", // lang: fr-ok
  "admin.retention.rows": "Lignes (estimation)", // lang: fr-ok
  "admin.retention.oldest": "Plus ancienne", // lang: fr-ok
  "admin.retention.rule": "Gardé", // lang: fr-ok
  "admin.retention.lastPass": "Dernier passage", // lang: fr-ok
  "admin.retention.days": "{days} jours", // lang: fr-ok
  "admin.retention.forEver": "Toujours", // lang: fr-ok
  "admin.retention.never": "Aucun passage", // lang: fr-ok
  "admin.retention.deleted": "{at} : {count} lignes supprimées", // lang: fr-ok
  "admin.retention.failed": "{at} : en échec, {count} lignes supprimées", // lang: fr-ok
  "admin.retention.kind.runDetail": "Détail des runs", // lang: fr-ok
  "admin.retention.kind.events": "Événements de la plateforme", // lang: fr-ok
  "admin.retention.kind.webhookDeliveries": "Livraisons de webhooks", // lang: fr-ok
  "admin.retention.kind.receivedEvents": "Événements reçus", // lang: fr-ok
  "admin.retention.kind.networkDecisions": "Décisions réseau", // lang: fr-ok
  "admin.retention.kind.assistantReads": "Lectures d’outils des assistants", // lang: fr-ok
  "admin.retention.compactionOn": "Le détail des runs terminés est compacté après {hours} h.", // lang: fr-ok
  "admin.retention.compactionOff": "La compaction du détail des runs terminés est désactivée.", // lang: fr-ok
  "admin.spaces.policyTitle": "Règles des espaces des membres", // lang: fr-ok
  "admin.spaces.adminOnly": "Seul un administrateur de l'organisation lit et règle ceci.", // lang: fr-ok
  "admin.spaces.policyReading": "les règles des espaces", // lang: fr-ok
  "admin.spaces.notAnAmount": "Un montant en USD, ou vide pour aucun.", // lang: fr-ok
  "admin.spaces.notDays": "Un nombre entier de jours, au moins 1.", // lang: fr-ok
  "admin.spaces.notSaved": "Les règles n'ont pas été enregistrées.", // lang: fr-ok
  "admin.spaces.audience": "Qui peut dépenser dans son espace", // lang: fr-ok
  "admin.spaces.audienceHint": "Les groupes dont les membres le peuvent ; Tous les membres désigne chacun. Aucun : rien de payant ne démarre dans aucun espace.", // lang: fr-ok
  "admin.spaces.monthCap": "Plafond mensuel par personne (USD)", // lang: fr-ok
  "admin.spaces.monthCapHint": "Sur l'ensemble des assistants, tâches et automatisations de la personne. Vide : aucun plafond.", // lang: fr-ok
  "admin.spaces.runCap": "Plafond d'une exécution (USD)", // lang: fr-ok
  "admin.spaces.runCapHint": "Vide : celui de la tâche ou de l'artefact.", // lang: fr-ok
  "admin.spaces.allow": "Hôtes qu'une exécution peut joindre", // lang: fr-ok
  "admin.spaces.allowHint": "Un par ligne ; example.com inclut ses sous-domaines. Vide : pas d'internet. Le plafond réseau de l'organisation s'applique toujours.", // lang: fr-ok
  "admin.spaces.deny": "Hôtes qu'aucune exécution ne peut joindre", // lang: fr-ok
  "admin.spaces.denyHint": "Un par ligne : un refus l'emporte toujours.", // lang: fr-ok
  "admin.spaces.allowed": "Autorisé dans un espace", // lang: fr-ok
  "admin.spaces.memory": "Les assistants gardent une mémoire", // lang: fr-ok
  "admin.spaces.runner": "Le poste d'un membre peut servir ses exécutions", // lang: fr-ok
  "admin.spaces.lent": "L'abonnement IA prêté par un membre peut servir son espace", // lang: fr-ok
  "admin.spaces.searchReuse": "La recherche web peut passer par un moteur qui peut réutiliser ce que les personnes cherchent", // lang: fr-ok
  "admin.spaces.searchReuseHint":
    "Pour l'espace de chaque membre, discussions avec un assistant comprises. Un tel moteur utilise les requêtes pour entraîner, classer ou indexer, ou ne dit pas s'il le fait. Il n'est interrogé que si le plafond de politique de l'organisation accepte lui aussi la réutilisation des requêtes. Décoché : un tel moteur n'est jamais interrogé depuis un espace.", // lang: fr-ok
  "admin.spaces.runRetention": "Conserver les exécutions terminées (jours)", // lang: fr-ok
  "admin.spaces.discussionRetention": "Conserver les discussions (jours)", // lang: fr-ok
  "admin.spaces.discussionRetentionHint": "Vide : le réglage de l'installation.", // lang: fr-ok
  "admin.spaces.frozenRetention": "Conserver l'espace d'un membre parti (jours)", // lang: fr-ok
  "admin.spaces.frozenRetentionHint": "Ensuite son contenu est effacé ; ses dépenses restent dans les rapports.", // lang: fr-ok
  "admin.spaces.saved": "Enregistré : l'espace de chaque membre s'y conforme.", // lang: fr-ok
  "admin.spaces.save": "Enregistrer", // lang: fr-ok
  "admin.spaces.tableTitle": "Espaces des membres", // lang: fr-ok
  "admin.spaces.tableLead": "Montants et nombres seulement : ce qu'il y a dans l'espace d'un membre reste à lui.", // lang: fr-ok
  "admin.spaces.search": "Rechercher par nom ou e-mail", // lang: fr-ok
  "admin.spaces.stateFilter": "État", // lang: fr-ok
  "admin.spaces.stateAny": "Tous les états", // lang: fr-ok
  "admin.spaces.state.active": "Actif", // lang: fr-ok
  "admin.spaces.state.frozen": "Gelé", // lang: fr-ok
  "admin.spaces.tableReading": "les espaces des membres", // lang: fr-ok
  "admin.spaces.noMatch": "Aucun espace ne correspond à cette recherche.", // lang: fr-ok
  "admin.spaces.none": "Aucun membre n'a encore d'espace.", // lang: fr-ok
  "admin.spaces.member": "Membre", // lang: fr-ok
  "admin.spaces.stateColumn": "État", // lang: fr-ok
  "admin.spaces.monthColumn": "Ce mois-ci", // lang: fr-ok
  "admin.spaces.automationsColumn": "Automatisations actives", // lang: fr-ok
  "admin.spaces.lastActivity": "Dernière activité", // lang: fr-ok
  "admin.spaces.spentOfCap": "{spent} / {cap}", // lang: fr-ok
  "admin.spaces.never": "Jamais", // lang: fr-ok
  "admin.spaces.more": "Afficher plus", // lang: fr-ok
  "admin.confidential.title": "Projets confidentiels sur lesquels vous n'avez pas de rôle", // lang: fr-ok
  "admin.confidential.lead": "Ces projets sont réservés à leurs membres : ils ne sont donc pas dans votre liste de projets. En tant qu'administrateur de l'organisation, vous pouvez vous donner un rôle sur l'un d'eux ; le journal d'audit l'enregistre. Un projet sans aucun membre n'apparaît pas ici.", // lang: fr-ok
  "admin.confidential.take": "Me donner un rôle sur {project}", // lang: fr-ok
  "admin.confidential.question": "Vous aurez le rôle Lecteur sur {project} et pourrez lire ce qu'il contient. Le journal d'audit l'enregistre.", // lang: fr-ok
  "admin.confidential.confirm": "Prendre le rôle sur {project}", // lang: fr-ok
  "admin.confidential.done": "Vous avez maintenant un rôle sur {project}. Il est dans votre liste de projets.", // lang: fr-ok
};
