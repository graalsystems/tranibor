// SPDX-License-Identifier: Apache-2.0
// The French messages of the shared components whose file names start with m to z (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { partsB as english } from "./partsB.en";

export const partsB: Record<keyof typeof english, string> = {
  "partsB.members.role.member": "Membre sans projet", // lang: fr-ok
  "partsB.members.role.viewer": "Lecteur", // lang: fr-ok
  "partsB.members.role.contributor": "Contributeur", // lang: fr-ok
  "partsB.members.role.approver": "Approbateur", // lang: fr-ok
  "partsB.members.role.projectOwner": "Responsable de projet", // lang: fr-ok
  "partsB.members.role.orgAdmin": "Administrateur de l'organisation", // lang: fr-ok
  "partsB.members.additiveRoles":
    "Un rôle de projet s'ajoute au rôle de la personne dans l'organisation pour ce projet ; il ne peut rien lui retirer. Une personne contributrice de l'organisation reste au moins contributrice sur chaque projet, sauf un projet confidentiel.", // lang: fr-ok
  "partsB.members.memberRoleHint":
    "Membre sans projet : son espace et ses discussions, et les bases de connaissances ouvertes à toute l'organisation. Aucun projet d'équipe tant que vous ne lui donnez pas de rôle dessus.", // lang: fr-ok
  "partsB.memberProfile.origin.identityProvider":
    "Connexion par le fournisseur d'identité", // lang: fr-ok
  "partsB.memberProfile.origin.provisioned":
    "Provisionné par le fournisseur d'identité", // lang: fr-ok
  "partsB.memberProfile.origin.manual": "Ajouté par un administrateur", // lang: fr-ok
  "partsB.memberProfile.noSuchMember": "Membre introuvable", // lang: fr-ok
  "partsB.memberProfile.notAMember":
    "Cette personne n'est pas membre de {org}.", // lang: fr-ok
  "partsB.memberProfile.forbidden":
    "Lire le profil d'un membre nécessite d'être membre de {org}.", // lang: fr-ok
  "partsB.memberProfile.readWhat": "le profil", // lang: fr-ok
  "partsB.memberProfile.linkedAccounts": "Comptes liés", // lang: fr-ok
  "partsB.memberProfile.linkFromBefore": "Vous liez vos comptes depuis", // lang: fr-ok
  "partsB.memberProfile.linkFromLink": "Mon compte", // lang: fr-ok
  "partsB.memberProfile.active": "Actif", // lang: fr-ok
  "partsB.memberProfile.gone": "N'est plus dans l'organisation", // lang: fr-ok
  "partsB.memberProfile.displayName": "Nom affiché", // lang: fr-ok
  "partsB.memberProfile.account": "Compte", // lang: fr-ok
  "partsB.memberProfile.lastSignInWhen": "Dernière connexion {when}", // lang: fr-ok
  "partsB.memberProfile.neverSignedIn": "Jamais connecté", // lang: fr-ok
  "partsB.memberProfile.openSessionsCount": "Sessions ouvertes : {n}", // lang: fr-ok
  "partsB.memberProfile.apiTokensGo":
    "Jetons d'API : {n}, sauf ceux qui servent encore dans une autre organisation", // lang: fr-ok
  "partsB.memberProfile.lastActivity": "dernière activité {when}", // lang: fr-ok
  "partsB.memberProfile.moreActions": "Autres actions pour {name}", // lang: fr-ok
  "partsB.memberProfile.access": "Accès", // lang: fr-ok
  "partsB.memberProfile.orgRole": "Rôle dans l'organisation", // lang: fr-ok
  "partsB.memberProfile.none": "Aucun", // lang: fr-ok
  "partsB.memberProfile.projects": "Projets", // lang: fr-ok
  "partsB.memberProfile.projectRoles": "Rôles de projet", // lang: fr-ok
  "partsB.memberProfile.groups": "Groupes", // lang: fr-ok
  "partsB.memberProfile.signInGroups": "Reçus à la connexion : {n}", // lang: fr-ok
  "partsB.memberProfile.activity": "Activité", // lang: fr-ok
  "partsB.memberProfile.noActivity":
    "Rien en attente, aucune décision, aucune exécution.", // lang: fr-ok
  "partsB.memberProfile.waitingOnThem": "En attente de cette personne", // lang: fr-ok
  "partsB.memberProfile.spendThisMonth": "Dépense d'assistant ce mois-ci", // lang: fr-ok
  "partsB.memberProfile.spendInTeams": "Dépense dans les projets d'équipe ce mois-ci", // lang: fr-ok
  "partsB.memberProfile.nothingWaits": "Rien n'attend cette personne.", // lang: fr-ok
  "partsB.memberProfile.requestsWaiting":
    "Demandes en attente de cette personne", // lang: fr-ok
  "partsB.memberProfile.due": "Échéance {when}", // lang: fr-ok
  "partsB.memberProfile.late": "En retard, échéance {when}", // lang: fr-ok
  "partsB.memberProfile.showAllWaiting": "Tout afficher ({n})", // lang: fr-ok
  "partsB.memberProfile.toThem": "À cette personne", // lang: fr-ok
  "partsB.memberProfile.via": "Via le groupe", // lang: fr-ok
  "partsB.memberProfile.recentDecisions": "Décisions récentes", // lang: fr-ok
  "partsB.memberProfile.noDecision": "Aucune décision pour l'instant.", // lang: fr-ok
  "partsB.memberProfile.approved": "Approuvé", // lang: fr-ok
  "partsB.memberProfile.rejected": "Rejeté", // lang: fr-ok
  "partsB.memberProfile.answered": "Répondu", // lang: fr-ok
  "partsB.memberProfile.runsStarted": "Exécutions lancées par cette personne", // lang: fr-ok
  "partsB.memberProfile.noRun":
    "Aucune exécution de dossier lancée par cette personne.", // lang: fr-ok
  "partsB.memberProfile.col.run": "Exécution", // lang: fr-ok
  "partsB.memberProfile.auditLog": "Journal d'audit", // lang: fr-ok
  "partsB.memberProfile.auditCount": "Événements récents : {n}", // lang: fr-ok
  "partsB.memberProfile.apiTokensCount": "Jetons d'API : {n}", // lang: fr-ok
  "partsB.memberProfile.noAudit":
    "Aucun événement d'audit ne mentionne cette personne.", // lang: fr-ok
  "partsB.memberProfile.recentAudit": "Événements d'audit récents", // lang: fr-ok
  "partsB.memberProfile.col.action": "Action", // lang: fr-ok
  "partsB.memberProfile.col.part": "Son rôle", // lang: fr-ok
  "partsB.memberProfile.col.when": "Quand", // lang: fr-ok
  "partsB.memberProfile.actor": "Auteur", // lang: fr-ok
  "partsB.memberProfile.target": "Cible", // lang: fr-ok
  "partsB.membersTable.refused": "Refusé", // lang: fr-ok
  "partsB.membersTable.titleProject": "Membres de ce projet", // lang: fr-ok
  "partsB.membersTable.titleOrg": "Membres de {org}", // lang: fr-ok
  "partsB.membersTable.inviteForm": "Inviter un membre", // lang: fr-ok
  "partsB.membersTable.invited": "{email} invité avec le rôle {role}", // lang: fr-ok
  "partsB.membersTable.invitedOn":
    "{email} invité avec le rôle {role} sur {project}", // lang: fr-ok
  "partsB.membersTable.email": "E-mail du membre", // lang: fr-ok
  "partsB.membersTable.scope": "Périmètre", // lang: fr-ok
  "partsB.membersTable.wholeOrg": "Toute l'organisation", // lang: fr-ok
  "partsB.membersTable.role": "Rôle", // lang: fr-ok
  "partsB.membersTable.invite": "Inviter", // lang: fr-ok
  "partsB.membersTable.readWhat": "les membres", // lang: fr-ok
  "partsB.membersTable.empty": "Aucun membre", // lang: fr-ok
  "partsB.membersTable.col.projectRole": "Rôle dans le projet", // lang: fr-ok
  "partsB.membersTable.col.orgRole": "Rôle dans l'organisation", // lang: fr-ok
  "partsB.membersTable.roleOf": "Rôle de {email}", // lang: fr-ok
  "partsB.membersTable.projectRolesOnly": "Rôles de projet uniquement", // lang: fr-ok
  "partsB.membersTable.lowerSelf":
    "C'est vous : avec le rôle {role}, vous perdez ce que le rôle {current} vous permet, et ne pourrez pas vous le redonner.", // lang: fr-ok
  "partsB.membersTable.make": "Donner à {email} le rôle {role} ?", // lang: fr-ok
  "partsB.membersTable.confirmMe": "Prendre le rôle {role}", // lang: fr-ok
  "partsB.membersTable.confirm": "Donner à {email} le rôle {role}", // lang: fr-ok
  "partsB.membersTable.isNow": "{email} a maintenant le rôle {role}", // lang: fr-ok
  "partsB.membersTable.newRole": "Rôle de projet à donner", // lang: fr-ok
  "partsB.membersTable.giveRole": "Donner ce rôle", // lang: fr-ok
  "partsB.membersTable.giveRoleQuestion":
    "Donner le rôle {role} sur {project} à ces {n} membre(s) : {emails} ?", // lang: fr-ok
  "partsB.membersTable.lowersYou":
    "Vous en faites partie : avec le rôle {role}, vous perdez ce que votre rôle actuel vous permet sur ce projet, sans pouvoir vous le rendre.", // lang: fr-ok
  "partsB.membersTable.removeFromProject": "Retirer du projet", // lang: fr-ok
  "partsB.membersTable.removeQuestion":
    "Retirer ces {n} membre(s) de {project} : {emails} ? Leur rôle dans l'organisation reste.", // lang: fr-ok
  "partsB.membersList.col.id": "ID", // lang: fr-ok
  "partsB.membersList.col.familyName": "Nom", // lang: fr-ok
  "partsB.membersList.col.givenName": "Prénom", // lang: fr-ok
  "partsB.membersList.col.email": "E-mail", // lang: fr-ok
  "partsB.membersList.col.role": "Rôle", // lang: fr-ok
  "partsB.membersList.col.lastLogin": "Dernière connexion", // lang: fr-ok
  "partsB.membersList.col.active": "Statut", // lang: fr-ok
  "partsB.membersList.active": "Actif", // lang: fr-ok
  "partsB.membersList.invited": "Invité", // lang: fr-ok
  "partsB.membersList.invitedTitle":
    "Ne s'est jamais connecté : l'invitation n'a pas encore servi", // lang: fr-ok
  "partsB.membersList.never": "Jamais", // lang: fr-ok
  "partsB.membersList.projectsOnly": "Projets seulement ({n})", // lang: fr-ok
  "partsB.membersList.search": "Rechercher par nom, e-mail ou ID", // lang: fr-ok
  "partsB.membersList.invite": "Inviter un membre", // lang: fr-ok
  "partsB.memberInvite.title": "Inviter un membre", // lang: fr-ok
  "partsB.memberInvite.intro":
    "Donnez à une personne un rôle sur toute l'organisation ou sur l'un de ses projets. Elle rejoint l'organisation en se connectant avec cette adresse e-mail ; jusqu'à sa première connexion, la liste des membres l'affiche comme Invitée.", // lang: fr-ok
  "partsB.memberInvite.forbidden":
    "Inviter des membres de {org} est réservé à ses administrateurs.", // lang: fr-ok
  "partsB.memberInvite.back": "Retour aux membres", // lang: fr-ok
  "partsB.memberInvite.titleProject": "Inviter un membre au projet", // lang: fr-ok
  "partsB.memberInvite.introProject":
    "Donnez à une personne un rôle sur {project}. Elle rejoint en se connectant avec cette adresse ; jusqu'à sa première connexion, la liste des membres l'affiche comme Invitée.", // lang: fr-ok
  "partsB.memberInvite.forbiddenProject":
    "Inviter des membres de {project} revient à ses responsables de projet et aux administrateurs de l'organisation.", // lang: fr-ok
  "partsB.memberProfile.remove": "Retirer de l'organisation", // lang: fr-ok
  "partsB.memberProfile.removeQuestion":
    "Retirer {email} de {org} ? Cette personne perd immédiatement :", // lang: fr-ok
  "partsB.memberProfile.removeAlso":
    "Ses agents passent à un autre responsable s'il y en a un, ses partages sont retirés et les dossiers qu'elle tient sont libérés.", // lang: fr-ok
  "partsB.memberProfile.endSessions": "Fermer toutes ses sessions", // lang: fr-ok
  "partsB.memberProfile.endSessionsQuestion":
    "Fermer les sessions ouvertes de {email} ({n}) ? Cette personne est déconnectée de tous ses appareils et peut se reconnecter.", // lang: fr-ok
  "partsB.memberProfile.endSessionsReason": "Motif, conservé dans le journal d'audit", // lang: fr-ok
  "partsB.memberProfile.sessionsEnded": "Sessions fermées : {n}", // lang: fr-ok
  "partsB.memberProfile.fullAudit": "Ouvrir son journal d'audit complet", // lang: fr-ok
  "partsB.memberProfile.removeSelfQuestion":
    "Vous retirer de {org} ? Vous perdez immédiatement :", // lang: fr-ok
  "partsB.memberProfile.providerRole":
    "Fixé par le fournisseur d'identité à chaque connexion : {role}", // lang: fr-ok
  "partsB.memberProfile.providerSetsRole":
    "Son fournisseur d'identité lui donne le rôle {role} à chaque connexion, et ce rôle remplacera celui-ci à la prochaine : changez-le chez le fournisseur.", // lang: fr-ok
  "partsB.memberProfile.providerBringsBack":
    "Son fournisseur d'identité lui donne le rôle {role} dans {org} à chaque connexion : cette personne redeviendra membre à la prochaine. Retirez-lui d'abord ce groupe chez le fournisseur.", // lang: fr-ok
  "partsB.markdownView.source": "Source {n}", // lang: fr-ok
  "partsB.markdownView.copyCode": "Copier le code", // lang: fr-ok
  "partsB.markdownView.codeCopied": "Copié", // lang: fr-ok
  "partsB.modelCatalogue.noHardBudget":
    "Les budgets ne sont appliqués que par Tranibor : cette passerelle ne peut pas plafonner une clé.", // lang: fr-ok
  "partsB.modelCatalogue.never": "jamais", // lang: fr-ok
  "partsB.modelCatalogue.noPrice": "aucun prix", // lang: fr-ok
  "partsB.modelCatalogue.tokens": "{n} jetons", // lang: fr-ok
  "partsB.modelCatalogue.refused": "Refusé", // lang: fr-ok
  "partsB.modelCatalogue.readWhat": "le catalogue des modèles", // lang: fr-ok
  "partsB.modelCatalogue.modeSetOpen": "Mode ouvert activé", // lang: fr-ok
  "partsB.modelCatalogue.modeSetCurated": "Mode sélectionné activé", // lang: fr-ok
  "partsB.modelCatalogue.gateway": "Passerelle", // lang: fr-ok
  "partsB.modelCatalogue.ownGatewayBefore":
    "Les modèles sont routés par la passerelle de votre organisation", // lang: fr-ok
  "partsB.modelCatalogue.ownGatewayAfter":
    " : ce catalogue et les exécutions de vos agents l'utilisent.", // lang: fr-ok
  "partsB.modelCatalogue.manageIt": "La gérer dans Connecteurs installés", // lang: fr-ok
  "partsB.modelCatalogue.sharedGatewayBefore":
    "Les modèles sont routés par la passerelle", // lang: fr-ok
  "partsB.modelCatalogue.sharedGatewayAfter":
    " du déploiement, partagée par les organisations de cette instance.", // lang: fr-ok
  "partsB.modelCatalogue.address": "Adresse", // lang: fr-ok
  "partsB.modelCatalogue.addressHidden":
    "Connue des administrateurs de la plateforme", // lang: fr-ok
  "partsB.modelCatalogue.setIn": "Définie dans", // lang: fr-ok
  "partsB.modelCatalogue.setInOrg": "Le connecteur de votre organisation, dans", // lang: fr-ok
  "partsB.modelCatalogue.installedConnectors": "Connecteurs installés", // lang: fr-ok
  "partsB.modelCatalogue.setInEnv": "L'environnement du déploiement", // lang: fr-ok
  "partsB.modelCatalogue.setInEnvAfter":
    ", par son opérateur : aucun écran ne la modifie", // lang: fr-ok
  "partsB.modelCatalogue.connectOwn":
    "Connecter la passerelle de votre organisation", // lang: fr-ok
  "partsB.modelCatalogue.connectOwnDetail":
    "— LiteLLM, ou toute passerelle compatible OpenAI (un proxy d'entreprise, vLLM, Azure AI Foundry). Ses modèles remplissent alors ce catalogue et les exécutions de vos agents l'appellent ; son hôte doit être ouvert sur la page", // lang: fr-ok
  "partsB.modelCatalogue.network": "Réseau", // lang: fr-ok
  "partsB.modelCatalogue.connectOwnAfter": ".", // lang: fr-ok
  "partsB.modelCatalogue.noCapability":
    "Cette passerelle ne déclare aucune capacité.", // lang: fr-ok
  "partsB.modelCatalogue.factsAsOf":
    "Informations (modèle amont, fenêtre de contexte, prix) à la dernière synchronisation ({when}). Synchronisez depuis la passerelle pour les actualiser.", // lang: fr-ok
  "partsB.modelCatalogue.factsNone":
    "Les informations (modèle amont, fenêtre de contexte, prix) arrivent avec une synchronisation. Synchronisez depuis la passerelle pour les lire.", // lang: fr-ok
  "partsB.modelCatalogue.mode": "Mode de sélection", // lang: fr-ok
  "partsB.modelCatalogue.open": "Ouvert", // lang: fr-ok
  "partsB.modelCatalogue.curated": "Sélectionné", // lang: fr-ok
  "partsB.modelCatalogue.openDetail":
    "Tout modèle listé par la passerelle est utilisable, sauf ceux désactivés ci-dessous.", // lang: fr-ok
  "partsB.modelCatalogue.curatedDetail":
    "Seuls les modèles activés ci-dessous sont utilisables ; un modèle découvert plus tard arrive désactivé.", // lang: fr-ok
  "partsB.modelCatalogue.previewTitle":
    "Montre ce qui serait refusé avant tout changement", // lang: fr-ok
  "partsB.modelCatalogue.switchToCuratedEllipsis":
    "Passer en mode sélectionné…", // lang: fr-ok
  "partsB.modelCatalogue.switchToCurated": "Passer en mode sélectionné", // lang: fr-ok
  "partsB.modelCatalogue.wouldRefuseOne":
    "Passer en mode sélectionné refuserait {count} utilisation d'un modèle non activé : {uses}.", // lang: fr-ok
  "partsB.modelCatalogue.wouldRefuseMany":
    "Passer en mode sélectionné refuserait {count} utilisations d'un modèle non activé : {uses}.", // lang: fr-ok
  "partsB.modelCatalogue.refusedAgent": "agent {ref} ({model})", // lang: fr-ok
  "partsB.modelCatalogue.refusedProfile": "profil de projet {ref} ({model})", // lang: fr-ok
  "partsB.modelCatalogue.nothingRefused":
    "Rien de ce qui est utilisé ne serait refusé.", // lang: fr-ok
  "partsB.modelCatalogue.switchBack": "Revenir au mode ouvert", // lang: fr-ok
  "partsB.modelCatalogue.tiers": "Niveaux", // lang: fr-ok
  "partsB.modelCatalogue.tiersDetail":
    "Le modèle derrière chaque niveau pour cette organisation. La correspondance propre à un projet l'emporte ; vide conserve l'alias de la plateforme.", // lang: fr-ok
  "partsB.modelCatalogue.tierModel": "Modèle du niveau {tier}", // lang: fr-ok
  "partsB.modelCatalogue.tierSaved": "Niveau {tier} enregistré", // lang: fr-ok
  "partsB.modelCatalogue.platformAlias": "L'alias de la plateforme", // lang: fr-ok
  "partsB.modelCatalogue.aliasRuns": "{alias} exécute", // lang: fr-ok
  "partsB.modelCatalogue.aliasNotSynced":
    "{alias} exécute : pas encore synchronisé", // lang: fr-ok
  "partsB.modelCatalogue.models": "Modèles", // lang: fr-ok
  "partsB.modelCatalogue.synced":
    "Synchronisé : {added} ajoutés, {missing} plus listés, {seen} vus", // lang: fr-ok
  "partsB.modelCatalogue.sync": "Synchroniser depuis la passerelle", // lang: fr-ok
  "partsB.modelCatalogue.syncSource": "Synchroniser depuis", // lang: fr-ok
  "partsB.modelCatalogue.syncGateway": "La passerelle de la plateforme", // lang: fr-ok
  "partsB.modelCatalogue.syncFrom": "Synchroniser depuis {provider}", // lang: fr-ok
  "partsB.modelCatalogue.syncedProvider": "{provider} synchronisé : {added} ajoutés, désactivés tant que vous ne les activez pas, {missing} disparus, {seen} vus", // lang: fr-ok
  "partsB.modelCatalogue.openProvider": "Ouvrir {provider}", // lang: fr-ok
  "partsB.modelCatalogue.grant.column": "Activé pour", // lang: fr-ok
  "partsB.modelCatalogue.grant.filterAll": "Toute portée", // lang: fr-ok
  "partsB.modelCatalogue.grant.everyone": "Tout le monde", // lang: fr-ok
  "partsB.modelCatalogue.grant.some": "Certains projets", // lang: fr-ok
  "partsB.modelCatalogue.grant.nobody": "Personne", // lang: fr-ok
  "partsB.modelCatalogue.grant.countOne": "{n} projet", // lang: fr-ok
  "partsB.modelCatalogue.grant.countMany": "{n} projets", // lang: fr-ok
  "partsB.modelCatalogue.grant.onlyThese": "Seuls ces projets peuvent l’utiliser :", // lang: fr-ok
  "partsB.modelCatalogue.grant.noProject": "Aucun projet ne peut l’utiliser. Cochez ceux qui le peuvent :", // lang: fr-ok
  "partsB.modelCatalogue.grant.to": "Accorder {model} à {project}", // lang: fr-ok
  "partsB.modelCatalogue.grant.saved": "Projets de {model} enregistrés", // lang: fr-ok
  "partsB.modelCatalogue.noMatch": "Aucun modèle ne correspond à ces filtres.", // lang: fr-ok
  "partsB.modelCatalogue.filter.provider": "Servi par", // lang: fr-ok
  "partsB.modelCatalogue.filter.providerAll": "Tous les fournisseurs", // lang: fr-ok
  "partsB.modelCatalogue.filter.price": "Prix", // lang: fr-ok
  "partsB.modelCatalogue.filter.class": "Utilisable pour", // lang: fr-ok
  "partsB.modelCatalogue.filter.tag": "Étiquette", // lang: fr-ok
  "partsB.modelCatalogue.filter.tagAll": "Toutes les étiquettes", // lang: fr-ok
  "partsB.modelCatalogue.noModels":
    "Aucun modèle dans le catalogue pour l'instant.", // lang: fr-ok
  "partsB.modelCatalogue.noModelsAdmin":
    "Synchronisez depuis la passerelle, ou ajoutez-en un à la main.", // lang: fr-ok
  "partsB.modelCatalogue.noModelsMember":
    "Un administrateur le synchronise depuis la passerelle.", // lang: fr-ok
  "partsB.modelCatalogue.col.model": "Modèle", // lang: fr-ok
  "partsB.modelCatalogue.col.price": "Prix pour 1k (entrée / sortie)", // lang: fr-ok
  "partsB.modelCatalogue.col.roles": "Rôles", // lang: fr-ok
  "partsB.modelCatalogue.col.usages": "Usages autorisés", // lang: fr-ok
  "partsB.modelCatalogue.col.seen": "Vu", // lang: fr-ok
  "partsB.modelCatalogue.col.vendor": "Fournisseur", // lang: fr-ok
  "partsB.modelCatalogue.col.servedBy": "Servi par", // lang: fr-ok
  "partsB.modelCatalogue.calledUpstream": "nom en amont :", // lang: fr-ok
  "partsB.modelCatalogue.col.actions": "Gestes", // lang: fr-ok
  "partsB.modelCatalogue.listed": "Listés par la passerelle", // lang: fr-ok
  "partsB.modelCatalogue.readListed": "les modèles de la passerelle", // lang: fr-ok
  "partsB.modelCatalogue.listsNothing":
    "La passerelle ne liste aucun modèle, ou n'a pas pu être jointe.", // lang: fr-ok
  "partsB.modelCatalogue.listsNothingAdmin":
    "« Synchroniser depuis la passerelle » en donne la raison.", // lang: fr-ok
  "partsB.modelCatalogue.listsNothingMember":
    "Un administrateur peut la synchroniser pour en voir la raison.", // lang: fr-ok
  "partsB.modelCatalogue.usableNow":
    "Utilisables dès maintenant (le catalogue est ouvert), pas encore dans le catalogue.", // lang: fr-ok
  "partsB.modelCatalogue.usableNowAdmin":
    "Synchronisez depuis la passerelle pour définir leurs rôles, usages et prix.", // lang: fr-ok
  "partsB.modelCatalogue.via": "via {provider}", // lang: fr-ok
  "partsB.modelCatalogue.per1k": "{input} / {output} pour 1k", // lang: fr-ok
  "partsB.modelCatalogue.enable": "Activer {model}", // lang: fr-ok
  "partsB.modelCatalogue.enabled": "{model} activé", // lang: fr-ok
  "partsB.modelCatalogue.disabled": "{model} désactivé", // lang: fr-ok
  "partsB.modelCatalogue.tools": "Outils", // lang: fr-ok
  "partsB.modelCatalogue.vision": "Vision", // lang: fr-ok
  "partsB.modelCatalogue.byHand": "ajouté à la main", // lang: fr-ok
  "partsB.modelCatalogue.providerOf": "Passerelle qui sert {model}", // lang: fr-ok
  "partsB.modelCatalogue.orgGateway": "passerelle de l'organisation", // lang: fr-ok
  "partsB.modelCatalogue.nowRunsThrough":
    "{model} passe désormais par {provider}", // lang: fr-ok
  "partsB.modelCatalogue.backOnGateway":
    "{model} de retour sur la passerelle de l'organisation", // lang: fr-ok
  "partsB.modelCatalogue.inputPrice": "Prix d'entrée de {model}", // lang: fr-ok
  "partsB.modelCatalogue.outputPrice": "Prix de sortie de {model}", // lang: fr-ok
  "partsB.modelCatalogue.in": "entrée", // lang: fr-ok
  "partsB.modelCatalogue.out": "sortie", // lang: fr-ok
  "partsB.modelCatalogue.priceSaved": "Prix enregistré", // lang: fr-ok
  "partsB.modelCatalogue.override": "Remplacer", // lang: fr-ok
  "partsB.modelCatalogue.overrideRemoved": "Remplacement retiré", // lang: fr-ok
  "partsB.modelCatalogue.clear": "Effacer", // lang: fr-ok
  "partsB.modelCatalogue.allRoles": "tous les rôles", // lang: fr-ok
  "partsB.modelCatalogue.roleFor": "{role} pour {model}", // lang: fr-ok
  "partsB.modelCatalogue.rolesSaved": "Rôles enregistrés", // lang: fr-ok
  "partsB.modelCatalogue.usageOf": "Usage {usage} de {model}", // lang: fr-ok
  "partsB.modelCatalogue.usagesSaved": "Usages enregistrés", // lang: fr-ok
  "partsB.modelCatalogue.goneTitle":
    "La passerelle ne le liste plus ; ses réglages sont conservés", // lang: fr-ok
  "partsB.modelCatalogue.goneSince": "absent depuis {when}", // lang: fr-ok
  "partsB.modelCatalogue.removed": "{model} retiré", // lang: fr-ok
  "partsB.modelCatalogue.remove": "Retirer", // lang: fr-ok
  "partsB.modelCatalogue.addManually": "Ajouter un modèle à la main", // lang: fr-ok
  "partsB.modelCatalogue.added": "{model} ajouté", // lang: fr-ok
  "partsB.modelCatalogue.addLabel":
    "Un modèle que la passerelle route sans le lister", // lang: fr-ok
  "partsB.modelCatalogue.search": "Rechercher un modèle", // lang: fr-ok
  "partsB.modelCatalogue.addModel": "Ajouter un modèle", // lang: fr-ok
  "partsB.modelCatalogue.bulkEnable": "Activer", // lang: fr-ok
  "partsB.modelCatalogue.bulkDisable": "Désactiver", // lang: fr-ok
  "partsB.modelCatalogue.bulkEnabled": "Activés : {models}", // lang: fr-ok
  "partsB.modelCatalogue.bulkDisabled": "Désactivés : {models}", // lang: fr-ok
  "partsB.modelCatalogue.removeQuestion": "Retirer {models} du catalogue ? Les agents et les paliers qui les nomment ne peuvent plus s'en servir ; ajoutez-les de nouveau à la main pour les retrouver.", // lang: fr-ok
  "partsB.modelCatalogue.providersBefore": "La passerelle qui sert un modèle se choisit dans", // lang: fr-ok
  "partsB.modelCatalogue.providersLink": "Modèles › Fournisseurs", // lang: fr-ok
  "partsB.adminModelRequests.tabs": "Sections des modèles", // lang: fr-ok
  "partsB.adminModelRequests.tab": "Demandes", // lang: fr-ok
  "partsB.adminModelRequests.intro": "Les membres demandent un modèle pour un de leurs projets. Approuvez-le pour ce projet ou pour toute l’organisation, ou refusez-le avec un motif.", // lang: fr-ok
  "partsB.adminModelRequests.adminOnly": "Seul un administrateur de l’organisation lit les demandes et y répond.", // lang: fr-ok
  "partsB.adminModelRequests.readWhat": "les demandes", // lang: fr-ok
  "partsB.adminModelRequests.empty": "Aucune demande ici.", // lang: fr-ok
  "partsB.adminModelRequests.statusFilter": "Statut", // lang: fr-ok
  "partsB.adminModelRequests.status.pending": "En attente", // lang: fr-ok
  "partsB.adminModelRequests.status.approved": "Approuvée", // lang: fr-ok
  "partsB.adminModelRequests.status.refused": "Refusée", // lang: fr-ok
  "partsB.adminModelRequests.status.withdrawn": "Retirée", // lang: fr-ok
  "partsB.adminModelRequests.status.all": "Tous les statuts", // lang: fr-ok
  "partsB.adminModelRequests.project": "Projet", // lang: fr-ok
  "partsB.adminModelRequests.askedBy": "Demandé par", // lang: fr-ok
  "partsB.adminModelRequests.reason": "Motif", // lang: fr-ok
  "partsB.adminModelRequests.dataWarning": "Alerte sur les données", // lang: fr-ok
  "partsB.adminModelRequests.decision": "Décision", // lang: fr-ok
  "partsB.adminModelRequests.forProject": "pour le projet", // lang: fr-ok
  "partsB.adminModelRequests.forEveryone": "pour tout le monde", // lang: fr-ok
  "partsB.adminModelRequests.approveProject": "Approuver pour le projet", // lang: fr-ok
  "partsB.adminModelRequests.approveEveryone": "Approuver pour tout le monde", // lang: fr-ok
  "partsB.adminModelRequests.everyoneQuestion": "Activer {models} pour toute l’organisation ? Tous les projets pourront l’utiliser.", // lang: fr-ok
  "partsB.adminModelRequests.refuse": "Refuser", // lang: fr-ok
  "partsB.adminModelRequests.refuseQuestion": "Refuser les demandes pour {models} ? Chaque personne qui a demandé lira votre motif.", // lang: fr-ok
  "partsB.adminModelRequests.refuseReason": "Motif du refus", // lang: fr-ok
  "partsB.adminModelRequests.approved": "Demandes approuvées : {n}", // lang: fr-ok
  "partsB.adminModelRequests.refused": "Demandes refusées : {n}", // lang: fr-ok
  "partsB.modelEntry.notFoundTitle": "Modèle introuvable", // lang: fr-ok
  "partsB.modelEntry.notFound": "Ce catalogue ne contient pas ce modèle : il a peut-être été retiré.", // lang: fr-ok
  "partsB.modelEntry.back": "Retour aux modèles", // lang: fr-ok
  "partsB.modelEntry.newForbidden": "Seul un administrateur de l'organisation ajoute un modèle au catalogue.", // lang: fr-ok
  "partsB.modelEntry.newTitle": "Ajouter un modèle à la main", // lang: fr-ok
  "partsB.modelEntry.newIntro": "Pour un modèle que la passerelle route sans le lister. Une fois ajouté, sa page s'ouvre : choisissez-y son fournisseur, son prix, et les rôles et usages qu'il sert.", // lang: fr-ok
  "partsB.modelEntry.whatItIs": "Ce que c'est", // lang: fr-ok
  "partsB.modelEntry.description": "Description", // lang: fr-ok
  "partsB.modelEntry.modalities": "Lit / écrit", // lang: fr-ok
  "partsB.modelEntry.maxOutput": "Sortie maximale", // lang: fr-ok
  "partsB.modelEntry.withdrawn": "Retiré par son fournisseur le {date}", // lang: fr-ok
  "partsB.modelEntry.dataSecurity": "Données et sécurité", // lang: fr-ok
  "partsB.modelEntry.attest.title": "Attester ce que ce modèle fait des données", // lang: fr-ok
  "partsB.modelEntry.attest.intro": "Attester remplace ce que déclare le fournisseur, sous votre responsabilité ; laissez un champ vide pour garder sa déclaration.", // lang: fr-ok
  "partsB.modelEntry.attest.retention": "Conservation (jours)", // lang: fr-ok
  "partsB.modelEntry.attest.retentionHint": "0 signifie que rien n'est conservé après l'appel.", // lang: fr-ok
  "partsB.modelEntry.attest.retentionInvalid": "Saisissez un nombre entier de jours.", // lang: fr-ok
  "partsB.modelEntry.attest.training": "Utilisation pour l'entraînement", // lang: fr-ok
  "partsB.modelEntry.attest.trainingYes": "Il peut s'entraîner sur ce qu'il reçoit", // lang: fr-ok
  "partsB.modelEntry.attest.trainingNo": "Il ne s'entraîne pas sur ce qu'il reçoit", // lang: fr-ok
  "partsB.modelEntry.attest.hosting": "Hébergement", // lang: fr-ok
  "partsB.modelEntry.attest.hostingOnPremise": "L'infrastructure propre de l'organisation", // lang: fr-ok
  "partsB.modelEntry.attest.hostingVendor": "Chez l'éditeur", // lang: fr-ok
  "partsB.modelEntry.attest.hostingAggregator": "Par un intermédiaire", // lang: fr-ok
  "partsB.modelEntry.attest.assurance": "Qui s'en porte garant", // lang: fr-ok
  "partsB.modelEntry.attest.assuranceContract": "Un contrat détenu par l'opérateur", // lang: fr-ok
  "partsB.modelEntry.attest.assuranceDeclared": "La déclaration du fournisseur", // lang: fr-ok
  "partsB.modelEntry.attest.region": "Région", // lang: fr-ok
  "partsB.modelEntry.attest.terms": "Référence des conditions", // lang: fr-ok
  "partsB.modelEntry.attest.notAttested": "Non attesté", // lang: fr-ok
  "partsB.modelEntry.attest.save": "Attester", // lang: fr-ok
  "partsB.modelEntry.attest.saved": "Attestation enregistrée", // lang: fr-ok
  "partsB.modelEntry.attest.remove": "Retirer mon attestation", // lang: fr-ok
  "partsB.modelEntry.attest.removeQuestion": "Retirer votre attestation pour {model} ? Ce que déclare le fournisseur s'applique de nouveau.", // lang: fr-ok
  "partsB.modelEntry.attest.removed": "Attestation retirée", // lang: fr-ok
  "partsB.modelEntry.tags": "Étiquettes", // lang: fr-ok
  "partsB.modelEntry.tagsHint": "Lettres minuscules, chiffres et tirets. Une politique de données peut nommer une étiquette.", // lang: fr-ok
  "partsB.modelEntry.noTags": "Aucune étiquette", // lang: fr-ok
  "partsB.modelEntry.addTag": "Nouvelle étiquette", // lang: fr-ok
  "partsB.modelEntry.addTagButton": "Ajouter l'étiquette", // lang: fr-ok
  "partsB.modelEntry.removeTag": "Retirer l'étiquette {tag}", // lang: fr-ok
  "partsB.modelEntry.inLibrary": "Voir ce modèle dans la bibliothèque", // lang: fr-ok
  "partsB.modelEntry.source.provider": "Déclaré par le fournisseur", // lang: fr-ok
  "partsB.modelEntry.source.administrator": "Attesté par un administrateur", // lang: fr-ok
  "partsB.modelProviders.kind.litellm": "Passerelle LiteLLM", // lang: fr-ok
  "partsB.modelProviders.kind.litellmNote": "Un proxy LiteLLM : une clé par exécution, un budget ferme, la dépense relue.", // lang: fr-ok
  "partsB.modelProviders.kind.openai": "Passerelle compatible OpenAI", // lang: fr-ok
  "partsB.modelProviders.kind.openaiNote": "Toute passerelle qui liste /v1/models. Les budgets ne sont tenus que par Tranibor.", // lang: fr-ok
  "partsB.modelProviders.kind.openrouter": "OpenRouter", // lang: fr-ok
  "partsB.modelProviders.kind.openrouterNote": "Saisissez une clé de gestion : Tranibor crée une clé par exécution avec une limite de crédit. L'hôte est fixé.", // lang: fr-ok
  "partsB.modelProviders.kind.direct": "API directe d'un fournisseur", // lang: fr-ok
  "partsB.modelProviders.kind.directNote": "Sans intermédiaire. Refusée en préproduction et en production.", // lang: fr-ok
  "partsB.modelProviders.status.ok": "Fonctionne", // lang: fr-ok
  "partsB.modelProviders.status.error": "Dernier test en échec", // lang: fr-ok
  "partsB.modelProviders.status.noKey": "Pas de clé", // lang: fr-ok
  "partsB.modelProviders.status.disabled": "Désactivé", // lang: fr-ok
  "partsB.modelProviders.status.untested": "Non testé", // lang: fr-ok
  "partsB.modelProviders.addressHidden": "connue des administrateurs de la plateforme", // lang: fr-ok
  "partsB.modelProviders.titleOrg": "Fournisseurs de {org}", // lang: fr-ok
  "partsB.modelProviders.titlePlatform": "Fournisseurs de la plateforme", // lang: fr-ok
  "partsB.modelProviders.readWhat": "les fournisseurs de modèles", // lang: fr-ok
  "partsB.modelProviders.refused": "Refusé", // lang: fr-ok
  "partsB.modelProviders.col.name": "Nom", // lang: fr-ok
  "partsB.modelProviders.col.status": "État", // lang: fr-ok
  "partsB.modelProviders.kind": "Type", // lang: fr-ok
  "partsB.modelProviders.platform": "Plateforme", // lang: fr-ok
  "partsB.modelProviders.address": "Adresse", // lang: fr-ok
  "partsB.modelProviders.key": "Clé", // lang: fr-ok
  "partsB.modelProviders.keySetShort": "saisie", // lang: fr-ok
  "partsB.modelProviders.keyNotSet": "non saisie", // lang: fr-ok
  "partsB.modelProviders.keySet": "saisie le {when}", // lang: fr-ok
  "partsB.modelProviders.keySetBy": "saisie le {when} par {who}", // lang: fr-ok
  "partsB.modelProviders.never": "jamais", // lang: fr-ok
  "partsB.modelProviders.models": "Modèles", // lang: fr-ok
  "partsB.modelProviders.inCatalogue": "{count} dans le catalogue", // lang: fr-ok
  "partsB.modelProviders.can": "Sait faire", // lang: fr-ok
  "partsB.modelProviders.lastError": "Dernière erreur", // lang: fr-ok
  "partsB.modelProviders.intro": "Plusieurs fournisseurs peuvent servir la même organisation. Un modèle passe par le fournisseur que nomme son entrée du catalogue, et ne bascule jamais sur un autre. Les clés sont saisies une fois, scellées, et plus jamais montrées.", // lang: fr-ok
  "partsB.modelProviders.search": "Rechercher un fournisseur", // lang: fr-ok
  "partsB.modelProviders.add": "Ajouter un fournisseur", // lang: fr-ok
  "partsB.modelProviders.enable": "Activer", // lang: fr-ok
  "partsB.modelProviders.disable": "Désactiver", // lang: fr-ok
  "partsB.modelProviders.remove": "Retirer", // lang: fr-ok
  "partsB.modelProviders.removeQuestion": "Retirer {names} et sa clé scellée ? Un fournisseur que des entrées du catalogue nomment encore ne peut pas être retiré.", // lang: fr-ok
  "partsB.modelProviders.removeConfirm": "Retirer le fournisseur", // lang: fr-ok
  "partsB.modelProviders.none": "Aucun fournisseur pour l'instant.", // lang: fr-ok
  "partsB.modelProviders.servedThrough": "Comment il est servi", // lang: fr-ok
  "partsB.modelProviders.servedGatewayShort": "Par la passerelle", // lang: fr-ok
  "partsB.modelProviders.servedDirectShort": "En direct", // lang: fr-ok
  "partsB.modelProviders.servedGateway": "Par la passerelle de la plateforme : ses modèles s'exécutent avec les mêmes garde-fous et la même comptabilité que ceux de la plateforme", // lang: fr-ok
  "partsB.modelProviders.servedDirect": "En direct : ses modèles ne peuvent pas encore être exécutés", // lang: fr-ok
  "partsB.modelProviders.account.title": "Compte", // lang: fr-ok
  "partsB.modelProviders.account.freeTier": "Palier gratuit", // lang: fr-ok
  "partsB.modelProviders.account.freePerDay": "Requêtes gratuites par jour", // lang: fr-ok
  "partsB.modelProviders.account.trainFree": "Entraînement sur les modèles gratuits", // lang: fr-ok
  "partsB.modelProviders.account.trainPaid": "Entraînement sur les modèles payants", // lang: fr-ok
  "partsB.modelProviders.account.yes": "Oui", // lang: fr-ok
  "partsB.modelProviders.account.no": "Non", // lang: fr-ok
  "partsB.modelProviders.account.warnFree": "Le fournisseur peut entraîner ses modèles sur ce qui est envoyé à ses modèles gratuits", // lang: fr-ok
  "partsB.modelProviders.account.warnPaid": "Le fournisseur peut entraîner ses modèles sur ce qui est envoyé à ses modèles payants", // lang: fr-ok
  "partsB.modelProviders.notFoundTitle": "Fournisseur introuvable", // lang: fr-ok
  "partsB.modelProviders.notFound": "Aucun fournisseur visible ne porte ce nom : il a peut-être été retiré.", // lang: fr-ok
  "partsB.modelProviders.back": "Retour aux fournisseurs", // lang: fr-ok
  "partsB.modelProviders.testOk": "ok : {count} modèles, {ms} ms", // lang: fr-ok
  "partsB.modelProviders.testFailed": "échec : {reason}", // lang: fr-ok
  "partsB.modelProviders.noReason": "aucune raison donnée", // lang: fr-ok
  "partsB.modelProviders.noHardBudget": "Les budgets ne sont tenus que par Tranibor : ce fournisseur ne sait pas plafonner une clé.", // lang: fr-ok
  "partsB.modelProviders.replaceKey": "Remplacer la clé", // lang: fr-ok
  "partsB.modelProviders.keyHint": "Saisie une fois, scellée, plus jamais montrée.", // lang: fr-ok
  "partsB.modelProviders.saveKey": "Enregistrer la clé", // lang: fr-ok
  "partsB.modelProviders.test": "Tester", // lang: fr-ok
  "partsB.modelProviders.removeKey": "Retirer la clé", // lang: fr-ok
  "partsB.modelProviders.removeKeyQuestion": "Retirer la clé de ce fournisseur ? Ses modèles deviennent inutilisables jusqu'à ce qu'une clé soit de nouveau saisie.", // lang: fr-ok
  "partsB.modelProviders.removeKeyConfirm": "Retirer la clé", // lang: fr-ok
  "partsB.modelProviders.newForbidden": "Seul un administrateur de l'organisation, ou de la plateforme, ajoute un fournisseur de modèles.", // lang: fr-ok
  "partsB.modelProviders.newTitle": "Ajouter un fournisseur de modèles", // lang: fr-ok
  "partsB.modelProviders.level": "Niveau", // lang: fr-ok
  "partsB.modelProviders.levelOrg": "L'organisation {org}", // lang: fr-ok
  "partsB.modelProviders.levelPlatform": "Plateforme : toutes les organisations le voient", // lang: fr-ok
  "partsB.modelProviders.nameHint": "Minuscules, chiffres et tirets. Unique parmi les niveaux que vous voyez.", // lang: fr-ok
  "partsB.modelProviders.displayName": "Nom affiché", // lang: fr-ok
  "partsB.modelProviders.baseUrl": "URL de base", // lang: fr-ok
  "partsB.modelProviders.baseUrlHint": "http ou https, sans identifiants. La clé se saisit ensuite, à part.", // lang: fr-ok
  "partsB.modelProviders.addIt": "Ajouter le fournisseur", // lang: fr-ok
  "partsB.modelProviders.egressBefore": "L'hôte de ce fournisseur n'est pas encore ouvert.", // lang: fr-ok
  "partsB.modelProviders.egressLink": "Ouvrez-le dans Réseau", // lang: fr-ok
  "partsB.modelProviders.egressAfter": ", puis ajoutez de nouveau le fournisseur.", // lang: fr-ok
  "partsB.memoryAb.title": "La mémoire aide-t-elle ?", // lang: fr-ok
  "partsB.memoryAb.period": "Période", // lang: fr-ok
  "partsB.memoryAb.weeks": "{n} semaines", // lang: fr-ok
  "partsB.memoryAb.refused": "Refusé", // lang: fr-ok
  "partsB.memoryAb.reading": "Lecture du rapport…", // lang: fr-ok
  "partsB.memoryAb.with": "Avec une mémoire", // lang: fr-ok
  "partsB.memoryAb.without": "Sans mémoire", // lang: fr-ok
  "partsB.memoryAb.tickets": "Dossiers", // lang: fr-ok
  "partsB.memoryAb.firstPass": "Acceptés du premier coup", // lang: fr-ok
  "partsB.memoryAb.costPerTicket": "Coût par dossier", // lang: fr-ok
  "partsB.memoryAb.projects": "Projets", // lang: fr-ok
  "partsB.memoryAb.noData": "Aucune donnée", // lang: fr-ok
  "partsB.memoryExport.refused": "Refusé", // lang: fr-ok
  "partsB.memoryExport.title":
    "Les faits actifs de la mémoire en lot Open Knowledge Format : un fichier markdown par fait", // lang: fr-ok
  "partsB.memoryExport.download": "Télécharger (OKF)", // lang: fr-ok
  "partsB.memoryReimport.question":
    "Réimporter la mémoire du projet ? Son ingestion relit les sources du projet maintenant plutôt qu'à son prochain cycle ; ce qu'elle apprend arrive dans la mémoire au fil de l'exécution.", // lang: fr-ok
  "partsB.memoryReimport.confirm": "Réimporter", // lang: fr-ok
  "partsB.memoryReimport.gesture": "Réimporter la mémoire du projet", // lang: fr-ok
  "partsB.memoryReimport.scheduled":
    "Réimport planifié {when}. Les nouveaux faits apparaissent dans la recherche à mesure que l'ingestion les lit.", // lang: fr-ok
  "partsB.memoryStore.storedIn": "Stockée dans", // lang: fr-ok
  "partsB.memoryStore.projectBefore": "le", // lang: fr-ok
  "partsB.memoryStore.projectLink": "connecteur de mémoire du projet", // lang: fr-ok
  "partsB.memoryStore.defaultProject":
    "le stockage de mémoire par défaut du déploiement (aucun connecteur de mémoire dans ce projet)", // lang: fr-ok
  "partsB.memoryStore.orgConnector":
    "le connecteur de mémoire de l'organisation", // lang: fr-ok
  "partsB.memoryStore.defaultOrg":
    "le stockage de mémoire par défaut du déploiement (aucun connecteur de mémoire d'organisation)", // lang: fr-ok
  "partsB.officeView.chart":
    "Graphique ou diagramme : ouvrez le fichier pour le voir", // lang: fr-ok
  "partsB.officeView.slide": "Diapositive {n} sur {total}", // lang: fr-ok
  "partsB.officeView.documentTable": "tableau du document", // lang: fr-ok
  "partsB.officeView.sheets": "feuilles", // lang: fr-ok
  "partsB.officeView.sheet": "feuille {name}", // lang: fr-ok
  "partsB.officeView.emptySheet": "Cette feuille est vide.", // lang: fr-ok
  "partsB.officeView.truncated":
    "Seules les {n} premières lignes sont affichées : téléchargez le fichier pour la suite.", // lang: fr-ok
  "partsB.officeView.reading": "Lecture du fichier…", // lang: fr-ok
  "partsB.officeView.unreadable": "ce fichier ne peut pas être lu", // lang: fr-ok
  "partsB.officeView.refused":
    "Ce fichier ne peut pas être affiché dans la page : {reason}.", // lang: fr-ok
  "partsB.officeView.note":
    "Un aperçu : polices, graphiques et effets peuvent différer. Téléchargez le fichier pour le résultat exact.", // lang: fr-ok
  "partsB.officeView.player": "Présentation", // lang: fr-ok
  "partsB.officeView.previous": "Diapositive précédente", // lang: fr-ok
  "partsB.officeView.next": "Diapositive suivante", // lang: fr-ok
  "partsB.officeView.thumbnails": "Diapositives", // lang: fr-ok
  "partsB.officeView.present": "Présenter", // lang: fr-ok
  "partsB.officeView.presentLabel":
    "Présenter en plein écran à partir de cette diapositive", // lang: fr-ok
  "partsB.officeView.show": "Diaporama", // lang: fr-ok
  "partsB.officeView.leaveShow": "Quitter le diaporama (Échap)", // lang: fr-ok
  "partsB.officeView.presenterView": "Mode présentateur", // lang: fr-ok
  "partsB.officeView.leavePresenter": "Quitter le mode présentateur (Échap)", // lang: fr-ok
  "partsB.officeView.currentSlide": "Diapositive en cours", // lang: fr-ok
  "partsB.officeView.upNext": "Suivante", // lang: fr-ok
  "partsB.officeView.end": "Fin de la présentation", // lang: fr-ok
  "partsB.officeView.notes": "Notes du présentateur", // lang: fr-ok
  "partsB.officeView.noNotes": "Aucune note pour cette diapositive", // lang: fr-ok
  "partsB.officeView.elapsed": "Temps écoulé", // lang: fr-ok
  "partsB.officeView.resetTimer": "Remettre le chronomètre à zéro", // lang: fr-ok
  "partsB.officeView.audience": "Ouvrir la fenêtre du public", // lang: fr-ok
  "partsB.officeView.audienceTitle": "Diaporama : public", // lang: fr-ok
  "partsB.officeView.audienceOpen":
    "Fenêtre du public ouverte : placez-la sur le projecteur, appuyez sur F pour le plein écran.", // lang: fr-ok
  "partsB.officeView.popupBlocked":
    "Le navigateur a bloqué la fenêtre : autorisez les fenêtres surgissantes pour ce site.", // lang: fr-ok
  "partsB.officeView.noSlide":
    "Cette présentation ne contient aucune diapositive.", // lang: fr-ok
  "partsB.orgConnectors.noAccess": "Aucun accès", // lang: fr-ok
  "partsB.orgConnectors.couldNotRead": "Lecture impossible", // lang: fr-ok
  "partsB.orgConnectors.title":
    "Outils de livraison des projets — configurés dans chaque projet", // lang: fr-ok
  "partsB.orgConnectors.lead":
    "Le suivi, le dépôt, la CI et le déploiement de chaque projet — définis dans les réglages du projet, jamais ici. Un type qu'un projet ne configure pas revient au réglage par défaut de la plateforme.", // lang: fr-ok
  "partsB.orgConnectors.readingProjects": "Lecture des projets…", // lang: fr-ok
  "partsB.orgConnectors.noProject": "Aucun projet pour l'instant.", // lang: fr-ok
  "partsB.orgConnectors.col.project": "Projet", // lang: fr-ok
  "partsB.orgConnectors.col.tools": "Outils configurés", // lang: fr-ok
  "partsB.orgConnectors.col.actions": "Gestes", // lang: fr-ok
  "partsB.orgConnectors.reading": "Lecture…", // lang: fr-ok
  "partsB.orgConnectors.defaultsOnly":
    "Réglages par défaut de la plateforme uniquement", // lang: fr-ok
  "partsB.orgConnectors.status": "Statut : {status}", // lang: fr-ok
  "partsB.orgConnectors.settings": "Réglages", // lang: fr-ok
  "partsB.orgConnectors.more":
    "Et d'autres projets : voir la page des projets.", // lang: fr-ok
  "partsB.orgSwitcher.organisation": "Organisation", // lang: fr-ok
  "partsB.orgSwitcher.current": "Organisation actuelle", // lang: fr-ok
  "partsB.orgSwitcher.find": "Trouver une organisation", // lang: fr-ok
  "partsB.orgSwitcher.more": "Plus", // lang: fr-ok
  "partsB.passages.name.spec": "Spécification", // lang: fr-ok
  "partsB.passages.name.plan": "Plan d'action", // lang: fr-ok
  "partsB.passages.name.review": "Revue", // lang: fr-ok
  "partsB.passages.name.releaseNotes": "Notes de version", // lang: fr-ok
  "partsB.passages.reading.same": "La révision produite", // lang: fr-ok
  "partsB.passages.reading.other": "Une autre révision", // lang: fr-ok
  "partsB.passages.reading.unknown":
    "Une révision qu'aucune étape n'a produite", // lang: fr-ok
  "partsB.passages.label": "Passations", // lang: fr-ok
  "partsB.passages.modified": "Modifiée après sa production", // lang: fr-ok
  "partsB.passages.removed": "Supprimée après sa production", // lang: fr-ok
  "partsB.passages.attempt": "tentative {n}", // lang: fr-ok
  "partsB.passages.producedBy": "Produite par", // lang: fr-ok
  "partsB.passages.readBy": "Lue par", // lang: fr-ok
  "partsB.podLogs.loading": "chargement…", // lang: fr-ok
  "partsB.podLogs.none":
    "aucun journal de pod capturé pour l'instant — la fin du journal apparaît dès que le pod tourne, et est archivée à la fin de l'exécution", // lang: fr-ok
  "partsB.podLogs.archived": "archivé", // lang: fr-ok
  "partsB.podLogs.live": "en direct", // lang: fr-ok
  "partsB.podLogs.state": "état {state}", // lang: fr-ok
  "partsB.podLogs.exit": "code de sortie {code}", // lang: fr-ok
  "partsB.podLogs.archivedAt": "archivé {when}", // lang: fr-ok
  "partsB.podLogs.capturedAt": "capturé {when}", // lang: fr-ok
  "partsB.podLogs.nothing": "le pod n'a rien écrit", // lang: fr-ok
  "partsB.podLogs.lastLines": "{n} dernières lignes", // lang: fr-ok
  "partsB.podLogs.line": "{n} ligne", // lang: fr-ok
  "partsB.podLogs.lines": "{n} lignes", // lang: fr-ok
  "partsB.podLogs.masked": "secrets masqués", // lang: fr-ok
  "partsB.objectFields.kind.text": "Texte", // lang: fr-ok
  "partsB.objectFields.kind.number": "Nombre", // lang: fr-ok
  "partsB.objectFields.kind.boolean": "Oui ou non", // lang: fr-ok
  "partsB.objectFields.kind.list": "Liste", // lang: fr-ok
  "partsB.objectFields.kind.json": "Imbriqué (JSON)", // lang: fr-ok
  "partsB.objectFields.problem.name": "Donnez-lui un nom.", // lang: fr-ok
  "partsB.objectFields.problem.twice": "Ce nom est déjà pris plus haut.", // lang: fr-ok
  "partsB.objectFields.problem.number": "Écrivez un nombre.", // lang: fr-ok
  "partsB.objectFields.problem.json": "Ce n'est pas du JSON valide.", // lang: fr-ok
  "partsB.objectFields.name": "nom", // lang: fr-ok
  "partsB.objectFields.nameOf": "Nom de la ligne {n}", // lang: fr-ok
  "partsB.objectFields.kindOf": "Type de {name}", // lang: fr-ok
  "partsB.objectFields.valueOf": "Valeur de {name}", // lang: fr-ok
  "partsB.objectFields.removeNamed": "Retirer {name}", // lang: fr-ok
  "partsB.objectFields.remove": "Retirer", // lang: fr-ok
  "partsB.objectFields.add": "Ajouter une ligne", // lang: fr-ok
  "partsB.objectFields.onePerLine": "un par ligne", // lang: fr-ok
  "partsB.objectFields.yes": "Oui", // lang: fr-ok
  "partsB.objectFields.no": "Non", // lang: fr-ok
  "partsB.objectFields.empty": "Rien dedans.", // lang: fr-ok
  "partsB.projectOperations.title":
    "Opérations des connecteurs de l'organisation", // lang: fr-ok
  "partsB.projectOperations.addCondition": "ajouter une condition d'approbation", // lang: fr-ok
  "partsB.projectOperations.col.connector": "Connecteur", // lang: fr-ok
  "partsB.projectOperations.col.operation": "Opération", // lang: fr-ok
  "partsB.projectOperations.col.organisation": "Côté organisation", // lang: fr-ok
  "partsB.projectOperations.col.project": "Ce projet", // lang: fr-ok
  "partsB.projectOperations.col.effective": "Appliquée", // lang: fr-ok
  "partsB.projectOperations.more": "Plus", // lang: fr-ok
  "partsB.projectOperations.refused": "refusé", // lang: fr-ok
  "partsB.projectOperations.policyFor":
    "Politique de ce projet pour {operation}", // lang: fr-ok
  "partsB.projectOperations.asOrg": "Comme l'organisation", // lang: fr-ok
  "partsB.projectOperations.reset": "Réinitialiser", // lang: fr-ok
  "partsB.provenance.meaning.declared":
    "dit par l'agent, non vérifié par la plateforme", // lang: fr-ok
  "partsB.provenance.meaning.observed":
    "mesuré ou vu par la plateforme elle-même", // lang: fr-ok
  "partsB.provenance.meaning.inferred": "calculé à partir d'autres signaux", // lang: fr-ok
  "partsB.provenance.meaning.unknown": "la source n'est pas connue", // lang: fr-ok
  "partsB.provenance.word.declared": "Déclaré", // lang: fr-ok
  "partsB.provenance.word.observed": "Observé", // lang: fr-ok
  "partsB.provenance.word.inferred": "Déduit", // lang: fr-ok
  "partsB.provenance.word.unknown": "Inconnu", // lang: fr-ok
  "partsB.runActivity.status.pending": "En attente", // lang: fr-ok
  "partsB.runActivity.status.running": "En cours", // lang: fr-ok
  "partsB.runActivity.status.done": "Terminé", // lang: fr-ok
  "partsB.runActivity.status.failed": "Échoué", // lang: fr-ok
  "partsB.runActivity.callsOne": "{n} appel d'outil", // lang: fr-ok
  "partsB.runActivity.callsMany": "{n} appels d'outils", // lang: fr-ok
  "partsB.runActivity.finished": "{n} terminés", // lang: fr-ok
  "partsB.runActivity.refused": "{n} refusés", // lang: fr-ok
  "partsB.runActivity.subAgentsOne": "{n} sous-agent", // lang: fr-ok
  "partsB.runActivity.subAgentsMany": "{n} sous-agents", // lang: fr-ok
  "partsB.runActivity.toolCalls": "Appels d'outils", // lang: fr-ok
  "partsB.runActivity.col.started": "Début", // lang: fr-ok
  "partsB.runActivity.col.tool": "Outil", // lang: fr-ok
  "partsB.runActivity.col.status": "Statut", // lang: fr-ok
  "partsB.runActivity.col.duration": "Durée", // lang: fr-ok
  "partsB.runActivity.orphans": "Refus hors d'un appel d'outil", // lang: fr-ok
  "partsB.runActivity.denied": "Refusé", // lang: fr-ok
  "partsB.runActivity.subAgentLower": "sous-agent", // lang: fr-ok
  "partsB.runActivity.subAgent": "Sous-agent", // lang: fr-ok
  "partsB.runScripts.label.done": "Fait", // lang: fr-ok
  "partsB.runScripts.label.proposed": "Proposé — non exécuté", // lang: fr-ok
  "partsB.runScripts.label.cap": "Plafond atteint", // lang: fr-ok
  "partsB.runScripts.label.withheld": "Retenu", // lang: fr-ok
  "partsB.runScripts.label.timeout": "Délai dépassé", // lang: fr-ok
  "partsB.runScripts.label.unreachable": "API injoignable", // lang: fr-ok
  "partsB.runScripts.label.failed": "Échoué", // lang: fr-ok
  "partsB.runScripts.label.unknown": "Inconnu", // lang: fr-ok
  "partsB.runScripts.meaning.done":
    "la plateforme a répondu avec le résultat de l'outil", // lang: fr-ok
  "partsB.runScripts.meaning.proposed":
    "la plateforme a répondu 202 : l'écriture est devenue une action gouvernée, qu'une personne décide ou qui était encore en cours — rien n'était fait quand le script a reçu sa réponse", // lang: fr-ok
  "partsB.runScripts.meaning.cap":
    "le plafond d'appels d'outils de l'exécution était atteint : la plateforme a refusé l'appel", // lang: fr-ok
  "partsB.runScripts.meaning.withheld":
    "le résultat a été retenu comme injection suspectée", // lang: fr-ok
  "partsB.runScripts.meaning.timeout":
    "le pont a cessé d'attendre la plateforme ; l'appel a pu aboutir malgré tout", // lang: fr-ok
  "partsB.runScripts.meaning.unreachable":
    "le pont n'a pas pu joindre la plateforme", // lang: fr-ok
  "partsB.runScripts.meaning.failed":
    "la plateforme ou l'outil a refusé l'appel", // lang: fr-ok
  "partsB.runScripts.meaning.unknown": "la ligne du journal n'a pas de statut", // lang: fr-ok
  "partsB.runScripts.title": "Scripts d'outils", // lang: fr-ok
  "partsB.runScripts.scriptsOne": "{n} script", // lang: fr-ok
  "partsB.runScripts.scriptsMany": "{n} scripts", // lang: fr-ok
  "partsB.runScripts.bridgeCallsOne": "{n} appel par le pont d'outils", // lang: fr-ok
  "partsB.runScripts.bridgeCallsMany": "{n} appels par le pont d'outils", // lang: fr-ok
  "partsB.runScripts.proposed": "{n} proposés, non exécutés", // lang: fr-ok
  "partsB.runScripts.refusedOrFailed": "{n} refusés ou échoués", // lang: fr-ok
  "partsB.runScripts.notLinkedBefore":
    "Le journal de l'exécution n'indique pas quelle action la proposition d'un script a créée. Retrouvez-la parmi les", // lang: fr-ok
  "partsB.runScripts.notLinkedLink": "actions du projet", // lang: fr-ok
  "partsB.runScripts.notLinkedAfter":
    ", où une personne l'approuve ou la rejette.", // lang: fr-ok
  "partsB.runScripts.clientNotWritten": "Client non écrit", // lang: fr-ok
  "partsB.runScripts.clientNotWrittenDetail":
    "L'exécution s'est vu proposer des scripts d'outils, mais son client d'outils n'a pas pu être écrit", // lang: fr-ok
  "partsB.runScripts.clientToolsOne":
    "L'exécution s'est vu proposer des scripts d'outils : son client liste {n} outil", // lang: fr-ok
  "partsB.runScripts.clientToolsMany":
    "L'exécution s'est vu proposer des scripts d'outils : son client liste {n} outils", // lang: fr-ok
  "partsB.runScripts.inModulesOne": "dans {n} module", // lang: fr-ok
  "partsB.runScripts.inModulesMany": "dans {n} modules", // lang: fr-ok
  "partsB.runScripts.noScript": "L'agent n'a exécuté aucun script.", // lang: fr-ok
  "partsB.runScripts.script": "Script {digest}", // lang: fr-ok
  "partsB.runScripts.piped": "Scripts transmis sur l'entrée standard", // lang: fr-ok
  "partsB.runScripts.scriptWord": "Script", // lang: fr-ok
  "partsB.runScripts.callsOne": "{n} appel", // lang: fr-ok
  "partsB.runScripts.callsMany": "{n} appels", // lang: fr-ok
  "partsB.runScripts.textNotRecorded": "Texte non enregistré :", // lang: fr-ok
  "partsB.runScripts.textNotRecordedDigest":
    "le texte du script n'a jamais atteint le pont, seule son empreinte l'a fait.", // lang: fr-ok
  "partsB.runScripts.textNotRecordedPiped":
    "un script transmis sur l'entrée standard n'a pas de fichier : ses appels ne portent pas d'empreinte et son texte n'est pas envoyé. Les appels de plusieurs de ces scripts ne peuvent pas être distingués.", // lang: fr-ok
  "partsB.runScripts.scriptText": "Texte du script", // lang: fr-ok
  "partsB.runScripts.linesOne": "{n} ligne", // lang: fr-ok
  "partsB.runScripts.linesMany": "{n} lignes", // lang: fr-ok
  "partsB.runScripts.copied": "Copié", // lang: fr-ok
  "partsB.runScripts.copyLabel": "Copier le texte du script", // lang: fr-ok
  "partsB.runScripts.copyLabelDigest": "Copier le texte du script {digest}", // lang: fr-ok
  "partsB.runScripts.copy": "Copier", // lang: fr-ok
  "partsB.runScripts.callsOf": "Appels de {label}", // lang: fr-ok
  "partsB.runScripts.col.started": "Début", // lang: fr-ok
  "partsB.runScripts.col.tool": "Outil", // lang: fr-ok
  "partsB.runScripts.col.status": "Statut", // lang: fr-ok
  "partsB.runScripts.col.duration": "Durée", // lang: fr-ok
  "partsB.runScripts.col.answer": "Réponse", // lang: fr-ok
  "partsB.runScripts.openProposal": "Ouvrir la proposition", // lang: fr-ok
  "partsB.schemaForm.required": "(obligatoire)", // lang: fr-ok
  "partsB.schemaForm.byDefault": "Par défaut : {value}", // lang: fr-ok
  "partsB.schemaForm.removeItem": "Retirer l'élément {n}", // lang: fr-ok
  "partsB.schemaForm.addItem": "Ajouter un élément", // lang: fr-ok
  "partsB.schemaForm.commaSeparated": "Séparés par des virgules", // lang: fr-ok
  "partsB.schemaForm.keyValue": "clé = valeur", // lang: fr-ok
  "partsB.schemaForm.unreadableOne": "Ligne {lines} : clé = valeur attendu", // lang: fr-ok
  "partsB.schemaForm.unreadableMany": "Lignes {lines} : clé = valeur attendu", // lang: fr-ok
  "partsB.schemaForm.typeRefused":
    "Ce type de fichier n'est pas accepté ({types})", // lang: fr-ok
  "partsB.schemaForm.tooLarge": "Ce fichier dépasse {size}", // lang: fr-ok
  "partsB.schemaForm.kib": "{n} Kio", // lang: fr-ok
  "partsB.schemaForm.bytes": "{n} octets", // lang: fr-ok
  "partsB.schemaForm.uploadRefused": "envoi refusé", // lang: fr-ok
  "partsB.schemaForm.currentFile": "Fichier actuel", // lang: fr-ok
  "partsB.schemaForm.remove": "Retirer", // lang: fr-ok
  "partsB.schemaForm.uploading": "Envoi en cours…", // lang: fr-ok
  "partsB.schemaForm.chooseFile": "Choisir un fichier", // lang: fr-ok
  "partsB.schemaForm.replaceFile": "Remplacer le fichier", // lang: fr-ok
  "partsB.schemaForm.fileInPlace": "Un fichier {kind} est en place", // lang: fr-ok
  "partsB.schemaForm.mib": "{n} Mio", // lang: fr-ok
  "partsB.schemaForm.uploadedOn": "Envoyé le {date}", // lang: fr-ok
  "partsB.schemaForm.uploadedBy": "Envoyé le {date} par {who}", // lang: fr-ok
  "partsB.schemaForm.download": "Télécharger", // lang: fr-ok
  "partsB.schemaForm.downloadRefused": "téléchargement refusé", // lang: fr-ok
  "partsB.secretField.referenceExpected":
    "Une référence est attendue (env:NAME), pas une valeur", // lang: fr-ok
  "partsB.secretField.referenceLine": "référence {reference}", // lang: fr-ok
  "partsB.secretField.missing":
    "valeur stockée absente : saisissez-la à nouveau", // lang: fr-ok
  "partsB.secretField.rotated": "défini · renouvelé {when}", // lang: fr-ok
  "partsB.secretField.rotatedBy": "défini · renouvelé {when} par {who}", // lang: fr-ok
  "partsB.secretField.valueLabel": "Valeur de {field}", // lang: fr-ok
  "partsB.secretField.referenceLabel": "Référence de {field}", // lang: fr-ok
  "partsB.secretField.valuePlaceholder": "saisissez la valeur une fois", // lang: fr-ok
  "partsB.secretField.valueHint":
    "Stockée chiffrée ; elle n'est plus jamais affichée.", // lang: fr-ok
  "partsB.secretField.referenceHint":
    "La plateforme la lit quand le connecteur est utilisé.", // lang: fr-ok
  "partsB.secretField.useReference": "Utiliser plutôt une référence", // lang: fr-ok
  "partsB.secretField.useValue": "Saisir plutôt la valeur", // lang: fr-ok
  "partsB.secretField.refused": "refusé", // lang: fr-ok
  "partsB.secretField.notSet": "non défini", // lang: fr-ok
  "partsB.secretField.replace": "Remplacer", // lang: fr-ok
  "partsB.secretField.set": "Définir", // lang: fr-ok
  "partsB.secretField.clear": "Effacer", // lang: fr-ok
  "partsB.secretField.save": "Enregistrer", // lang: fr-ok
  "partsB.secretField.cancel": "Annuler", // lang: fr-ok
  "partsB.secretField.full": "{field} : dix clés, le maximum pour un champ", // lang: fr-ok
  "partsB.secretField.addKeyTo": "Ajouter une clé à {field}", // lang: fr-ok
  "partsB.secretField.addKey": "Ajouter une clé", // lang: fr-ok
  "partsB.themePicker.dark": "Sombre", // lang: fr-ok
  "partsB.themePicker.light": "Clair", // lang: fr-ok
  "partsB.themePicker.system": "Système", // lang: fr-ok
  "partsB.themePicker.legend": "Thème", // lang: fr-ok
  "partsB.typedViewers.invalidJson":
    "Cette sortie clé/valeur n'est pas un JSON valide.", // lang: fr-ok
  "partsB.typedViewers.emptyFile": "Ce fichier est vide.", // lang: fr-ok
  "partsB.typedViewers.csvRows": "lignes du csv", // lang: fr-ok
  "partsB.typedViewers.truncated":
    "Les {n} premières lignes sur {total} : téléchargez le fichier pour la suite.", // lang: fr-ok
  "partsB.whoWrites.writesAs": "Tranibor écrit en tant que", // lang: fr-ok
  "partsB.whoWrites.tracker": "Outil de suivi", // lang: fr-ok
  "partsB.whoWrites.openIn": "Ouvrir dans {tracker}", // lang: fr-ok
  "partsB.whoWrites.openInTracker": "Ouvrir dans l'outil de suivi", // lang: fr-ok
  "partsB.whoWrites.filedBy": "Déposé par", // lang: fr-ok
  "partsB.whoWrites.startedBy": "Démarré par", // lang: fr-ok
  "partsB.whoWrites.createdBy": "Créé dans l'outil de suivi par", // lang: fr-ok
  "partsB.whoWrites.writesToBefore":
    "Tranibor écrit dans {tracker} en tant que", // lang: fr-ok
  "partsB.whoWrites.writesToMiddle": ", par le", // lang: fr-ok
  "partsB.whoWrites.trackerConnector": "connecteur de suivi du projet", // lang: fr-ok
  "partsB.whoWrites.writesToAfter":
    " : l'état, le commentaire de statut, les champs Coût, Taille, Risque et Exécution, les questions. Les actions propres d'un agent passent par ses outils MCP, sous le compte de chaque outil : voir ses exécutions.", // lang: fr-ok
  "partsB.whoWrites.internal":
    "Ce dossier vit dans le suivi interne : Tranibor n'écrit dans aucun outil de suivi externe.", // lang: fr-ok
  "partsB.whoWrites.identity": "Identité et outils", // lang: fr-ok
  "partsB.whoWrites.agent": "Agent IA", // lang: fr-ok
  "partsB.whoWrites.noAgent": "aucun du registre", // lang: fr-ok
  "partsB.whoWrites.notRecorded": "non enregistré", // lang: fr-ok
  "partsB.whoWrites.chain": "Chaîne", // lang: fr-ok
  "partsB.whoWrites.tools": "Outils que cet agent peut appeler", // lang: fr-ok
  "partsB.whoWrites.noTools":
    "Aucun : sa version ne nomme aucun connecteur d'organisation que la politique ouvre.", // lang: fr-ok
  "partsB.whoWrites.as": "en tant que", // lang: fr-ok
  "partsB.whoWrites.broker":
    "Le courtier les appelle avec l'identifiant de chaque connecteur ; le pod de l'agent ne le détient jamais.", // lang: fr-ok
  "partsB.ui.tokensInOut": "{in} jetons en entrée / {out} en sortie", // lang: fr-ok
  "partsB.ui.actor.agent": "Agent IA", // lang: fr-ok
  "partsB.ui.actor.human": "Humain", // lang: fr-ok
  "partsB.ui.actor.system": "Système", // lang: fr-ok
  "partsB.ui.actor.job": "Traitement", // lang: fr-ok
  "partsB.ui.actor.train": "Train de livraison", // lang: fr-ok
  "partsB.ui.actor.decision": "Décision", // lang: fr-ok
  "partsB.ui.breadcrumb": "Fil d'Ariane", // lang: fr-ok
  "partsB.ui.couldNotRead": "Impossible de lire {what} : {message}.", // lang: fr-ok
  "partsB.ui.couldNotRefresh": "Impossible d'actualiser {what} : {message}.", // lang: fr-ok
  "partsB.ui.retrying": "Nouvelle tentative…", // lang: fr-ok
  "partsB.ui.retry": "Réessayer", // lang: fr-ok
  "partsB.ui.reading": "Lecture en cours : {what}…", // lang: fr-ok
  "partsB.libraryModels.title": "Modèles", // lang: fr-ok
  "partsB.libraryModels.eyebrow": "Bibliothèque", // lang: fr-ok
  "partsB.libraryModels.intro": "Les modèles que vous pouvez donner à un agent dans cette organisation, avec leur prix et les données pour lesquelles ils sont utilisables. Ouvrez-en un pour lire ses caractéristiques.", // lang: fr-ok
  "partsB.libraryModels.search": "Rechercher par nom, éditeur ou description", // lang: fr-ok
  "partsB.libraryModels.reading": "Lecture des modèles…", // lang: fr-ok
  "partsB.libraryModels.col.model": "Modèle", // lang: fr-ok
  "partsB.libraryModels.col.vendor": "Éditeur", // lang: fr-ok
  "partsB.libraryModels.col.servedBy": "Servi par", // lang: fr-ok
  "partsB.libraryModels.col.price": "Prix (par million de jetons)", // lang: fr-ok
  "partsB.libraryModels.col.reads": "Lit / écrit", // lang: fr-ok
  "partsB.libraryModels.col.context": "Contexte", // lang: fr-ok
  "partsB.libraryModels.col.usableFor": "Utilisable pour", // lang: fr-ok
  "partsB.libraryModels.col.usedFor": "Utilisé pour", // lang: fr-ok
  "partsB.libraryModels.usage.agent": "Agents", // lang: fr-ok
  "partsB.libraryModels.usage.embed": "Vectorisation", // lang: fr-ok
  "partsB.libraryModels.usage.distill": "Distillation", // lang: fr-ok
  "partsB.libraryModels.usage.eval": "Évaluation", // lang: fr-ok
  "partsB.libraryModels.usage.decide": "Décisions", // lang: fr-ok
  "partsB.libraryModels.usage.ocr": "Lecture des pages scannées (OCR)", // lang: fr-ok
  "partsB.libraryModels.usage.rerank": "Classement des résultats de recherche", // lang: fr-ok
  "partsB.libraryModels.notStated": "Non précisé", // lang: fr-ok
  "partsB.libraryModels.priceIn": "Entrée {price}", // lang: fr-ok
  "partsB.libraryModels.priceOut": "Sortie {price}", // lang: fr-ok
  "partsB.libraryModels.free": "Gratuit", // lang: fr-ok
  "partsB.libraryModels.noPrice": "Pas de prix", // lang: fr-ok
  "partsB.libraryModels.reads": "Lit", // lang: fr-ok
  "partsB.libraryModels.writes": "Écrit", // lang: fr-ok
  "partsB.libraryModels.modality.text": "Texte", // lang: fr-ok
  "partsB.libraryModels.modality.image": "Images", // lang: fr-ok
  "partsB.libraryModels.modality.audio": "Audio", // lang: fr-ok
  "partsB.libraryModels.modality.video": "Vidéo", // lang: fr-ok
  "partsB.libraryModels.modality.file": "Fichiers", // lang: fr-ok
  "partsB.libraryModels.class.public": "Données publiques", // lang: fr-ok
  "partsB.libraryModels.class.internal": "Données internes", // lang: fr-ok
  "partsB.libraryModels.class.secret": "Données secrètes", // lang: fr-ok
  "partsB.libraryModels.notAssessed": "Pas encore évalué", // lang: fr-ok
  "partsB.libraryModels.noClass": "Aucune classe de données", // lang: fr-ok
  "partsB.libraryModels.filter.vendor": "Éditeur", // lang: fr-ok
  "partsB.libraryModels.filter.vendorAll": "Tous les éditeurs", // lang: fr-ok
  "partsB.libraryModels.filter.reads": "Lit", // lang: fr-ok
  "partsB.libraryModels.filter.readsAll": "Lit tout", // lang: fr-ok
  "partsB.libraryModels.filter.price": "Prix", // lang: fr-ok
  "partsB.libraryModels.filter.priceAll": "Gratuit ou payant", // lang: fr-ok
  "partsB.libraryModels.filter.free": "Gratuit", // lang: fr-ok
  "partsB.libraryModels.filter.paid": "Payant", // lang: fr-ok
  "partsB.libraryModels.filter.class": "Utilisable pour", // lang: fr-ok
  "partsB.libraryModels.filter.classAll": "Toutes données", // lang: fr-ok
  "partsB.libraryModels.emptyTitle": "Aucun modèle à utiliser pour l'instant", // lang: fr-ok
  "partsB.libraryModels.empty": "Un administrateur n'a activé aucun modèle pour cette organisation.", // lang: fr-ok
  "partsB.libraryModels.noMatch": "Aucun modèle ne correspond à ces filtres.", // lang: fr-ok
  "partsB.libraryModels.detail.back": "Retour aux modèles", // lang: fr-ok
  "partsB.libraryModels.detail.reading": "Lecture du modèle…", // lang: fr-ok
  "partsB.libraryModels.detail.notFoundTitle": "Ce modèle n'est pas disponible", // lang: fr-ok
  "partsB.libraryModels.detail.notFound": "Ce modèle n'est pas disponible pour cette organisation. Un administrateur l'a peut-être désactivé.", // lang: fr-ok
  "partsB.libraryModels.detail.section.price": "Prix détaillé", // lang: fr-ok
  "partsB.libraryModels.detail.section.provider": "D'où il vient", // lang: fr-ok
  "partsB.libraryModels.detail.section.can": "Ce qu'il sait faire", // lang: fr-ok
  "partsB.libraryModels.detail.section.data": "Données et sécurité", // lang: fr-ok
  "partsB.libraryModels.detail.section.use": "Où l'utiliser", // lang: fr-ok
  "partsB.libraryModels.detail.notStatedByProvider": "Non précisé par le fournisseur", // lang: fr-ok
  "partsB.libraryModels.detail.price.input": "Entrée, par million de jetons", // lang: fr-ok
  "partsB.libraryModels.detail.price.output": "Sortie, par million de jetons", // lang: fr-ok
  "partsB.libraryModels.detail.price.freeNote": "Un modèle gratuit partage un quota quotidien entre toute l'organisation, et sa disponibilité n'est pas garantie.", // lang: fr-ok
  "partsB.libraryModels.detail.price.noneNote": "Un administrateur doit fixer le prix de ce modèle avant qu'on puisse l'utiliser.", // lang: fr-ok
  "partsB.libraryModels.detail.provider.vendor": "Conçu par", // lang: fr-ok
  "partsB.libraryModels.detail.provider.servedBy": "Servi par", // lang: fr-ok
  "partsB.libraryModels.detail.provider.intermediary": "Ce modèle est appelé par un intermédiaire, pas chez son éditeur.", // lang: fr-ok
  "partsB.libraryModels.detail.can.context": "Fenêtre de contexte", // lang: fr-ok
  "partsB.libraryModels.detail.can.maxOutput": "Sortie maximale", // lang: fr-ok
  "partsB.libraryModels.detail.can.tools": "Outils", // lang: fr-ok
  "partsB.libraryModels.detail.can.vision": "Vision", // lang: fr-ok
  "partsB.libraryModels.detail.can.reasoning": "Raisonnement", // lang: fr-ok
  "partsB.libraryModels.detail.yes": "Oui", // lang: fr-ok
  "partsB.libraryModels.detail.no": "Non", // lang: fr-ok
  "partsB.libraryModels.detail.data.noneKnown": "On ne sait rien de la manière dont ce modèle traite les données.", // lang: fr-ok
  "partsB.libraryModels.detail.data.retention": "Conservation", // lang: fr-ok
  "partsB.libraryModels.detail.data.retentionNone": "Ne conserve rien après l'appel", // lang: fr-ok
  "partsB.libraryModels.detail.data.retentionOne": "Conserve les prompts jusqu'à 1 jour", // lang: fr-ok
  "partsB.libraryModels.detail.data.retentionDays": "Conserve les prompts jusqu'à {n} jours", // lang: fr-ok
  "partsB.libraryModels.detail.data.training": "Entraînement", // lang: fr-ok
  "partsB.libraryModels.detail.data.trainingNo": "N'entraîne pas ses modèles sur ce que vous envoyez", // lang: fr-ok
  "partsB.libraryModels.detail.data.trainingYes": "Peut entraîner ses modèles sur ce que vous envoyez", // lang: fr-ok
  "partsB.libraryModels.detail.data.hosting": "Hébergement", // lang: fr-ok
  "partsB.libraryModels.detail.data.hostingOnPremise": "Hébergé sur l'infrastructure de l'organisation", // lang: fr-ok
  "partsB.libraryModels.detail.data.hostingVendor": "Appelé chez son éditeur", // lang: fr-ok
  "partsB.libraryModels.detail.data.hostingAggregator": "Appelé par un intermédiaire", // lang: fr-ok
  "partsB.libraryModels.detail.data.region": "Région", // lang: fr-ok
  "partsB.libraryModels.detail.data.regionIn": "Traité en {region}", // lang: fr-ok
  "partsB.libraryModels.detail.data.assurance": "Qui l'affirme", // lang: fr-ok
  "partsB.libraryModels.detail.data.assuranceContract": "Sous contrat détenu par l'opérateur de la plateforme", // lang: fr-ok
  "partsB.libraryModels.detail.data.assuranceDeclared": "Déclaré par le fournisseur, non vérifié", // lang: fr-ok
  "partsB.libraryModels.detail.data.assuranceNone": "Personne ne garantit ces informations", // lang: fr-ok
  "partsB.libraryModels.detail.data.terms": "Conditions", // lang: fr-ok
  "partsB.libraryModels.detail.use.explain": "Les classes de données disent le degré de sensibilité : publique, interne ou secrète. Un modèle ne reçoit que des données d'une classe pour laquelle il est habilité.", // lang: fr-ok
  "partsB.libraryModels.detail.use.yes": "Autorisé par la politique de données de l'organisation", // lang: fr-ok
  "partsB.libraryModels.detail.use.no": "La politique de données de l'organisation n'autorise pas ce modèle pour les {class}", // lang: fr-ok
  "partsB.libraryModels.detail.use.unassessed": "On ne sait pas encore ce qu'on peut confier à ce modèle", // lang: fr-ok
  "partsB.libraryModels.detail.use.others": "Modèles pour les {class}", // lang: fr-ok
  "partsB.libraryModels.detail.use.unrestricted": "Cette organisation ne restreint pas les modèles selon la classe des données.", // lang: fr-ok
  "partsB.libraryModels.detail.tags": "Étiquettes", // lang: fr-ok
  "partsB.libraryModels.detail.useName": "Nom à utiliser dans un agent", // lang: fr-ok
  "partsB.libraryModels.detail.copyName": "Copier le nom de modèle {name}", // lang: fr-ok
  "partsB.libraryModels.detail.isAlias": "Alias de {name}", // lang: fr-ok
  "partsB.libraryModels.detail.verdict.all": "Utilisable pour toutes vos données", // lang: fr-ok
  "partsB.libraryModels.detail.verdict.publicOnly": "Données publiques uniquement", // lang: fr-ok
  "partsB.libraryModels.detail.verdict.some": "Utilisable pour : {classes}", // lang: fr-ok
  "partsB.libraryModels.detail.verdict.none": "Utilisable pour aucune classe de données", // lang: fr-ok
  "partsB.libraryModels.detail.price.cached": "Entrée en cache, par million de jetons", // lang: fr-ok
  "partsB.libraryModels.detail.provider.model": "Modèle chez son éditeur", // lang: fr-ok
  "partsB.libraryModels.detail.provider.upstream": "Appelé en amont", // lang: fr-ok
  "partsB.libraryModelRequests.col.state": "État", // lang: fr-ok
  "partsB.libraryModelRequests.col.project": "Projet", // lang: fr-ok
  "partsB.libraryModelRequests.col.asked": "Demandé le, et pourquoi", // lang: fr-ok
  "partsB.libraryModelRequests.col.status": "Statut", // lang: fr-ok
  "partsB.libraryModelRequests.col.answer": "Réponse", // lang: fr-ok
  "partsB.libraryModelRequests.filter.state": "État", // lang: fr-ok
  "partsB.libraryModelRequests.filter.stateAll": "Tous les états", // lang: fr-ok
  "partsB.libraryModelRequests.noneUsable": "Aucun modèle n'est utilisable ici. Affichez tous les états pour en trouver un à demander.", // lang: fr-ok
  "partsB.libraryModelRequests.project.context": "Projet", // lang: fr-ok
  "partsB.libraryModelRequests.project.none": "Aucun projet", // lang: fr-ok
  "partsB.libraryModelRequests.state.usable": "Utilisable", // lang: fr-ok
  "partsB.libraryModelRequests.state.on_request": "Sur demande", // lang: fr-ok
  "partsB.libraryModelRequests.state.refused_by_data": "Refusé par la politique de données", // lang: fr-ok
  "partsB.libraryModelRequests.state.unavailable": "Indisponible", // lang: fr-ok
  "partsB.libraryModelRequests.granted": "Accordé à ce projet", // lang: fr-ok
  "partsB.libraryModelRequests.asked": "Une demande est en attente", // lang: fr-ok
  "partsB.libraryModelRequests.band.usable": "Vous pouvez donner ce modèle à un agent.", // lang: fr-ok
  "partsB.libraryModelRequests.band.on_request": "Ce modèle n'est pas activé ici. Il se demande, un projet à la fois.", // lang: fr-ok
  "partsB.libraryModelRequests.band.refused_by_data": "La politique de données n'autorise pas ce modèle pour les données que ce projet atteint.", // lang: fr-ok
  "partsB.libraryModelRequests.band.unavailable": "Ce modèle ne peut pas fonctionner pour le moment.", // lang: fr-ok
  "partsB.libraryModelRequests.band.granted": "Il est accordé à ce projet, pas à toute l'organisation.", // lang: fr-ok
  "partsB.libraryModelRequests.notRequestable": "Il ne peut pas être demandé.", // lang: fr-ok
  "partsB.libraryModelRequests.ask": "Demander ce modèle", // lang: fr-ok
  "partsB.libraryModelRequests.withdraw": "Retirer", // lang: fr-ok
  "partsB.libraryModelRequests.pending.yours": "Votre demande attend un administrateur. Projet :", // lang: fr-ok
  "partsB.libraryModelRequests.pending.others": "Une demande pour ce modèle dans ce projet attend déjà un administrateur.", // lang: fr-ok
  "partsB.libraryModelRequests.refused.on": "Votre demande a été refusée le {date}.", // lang: fr-ok
  "partsB.libraryModelRequests.dialog.project": "Pour quel projet", // lang: fr-ok
  "partsB.libraryModelRequests.dialog.choose": "Choisissez un projet", // lang: fr-ok
  "partsB.libraryModelRequests.dialog.reason": "Pourquoi vous en avez besoin", // lang: fr-ok
  "partsB.libraryModelRequests.dialog.reasonHint": "L'administrateur le lit. 500 caractères au plus.", // lang: fr-ok
  "partsB.libraryModelRequests.dialog.cancel": "Annuler", // lang: fr-ok
  "partsB.libraryModelRequests.dialog.send": "Envoyer la demande", // lang: fr-ok
  "partsB.libraryModelRequests.error.tooMany": "Vous avez déjà trop de demandes en attente (20 au plus). Retirez-en une, ou attendez une réponse.", // lang: fr-ok
  "partsB.libraryModelRequests.error.forbidden": "Vous ne pouvez pas faire cela dans ce projet : il faut en être membre.", // lang: fr-ok
  "partsB.libraryModelRequests.error.conflict": "Ce modèle ne peut pas être demandé dans ce projet.", // lang: fr-ok
  "partsB.libraryModelRequests.error.notPending": "Cette demande n'est plus en attente.", // lang: fr-ok
  "partsB.libraryModelRequests.error.send": "La demande n'a pas pu être envoyée.", // lang: fr-ok
  "partsB.libraryModelRequests.error.withdraw": "La demande n'a pas pu être retirée.", // lang: fr-ok
  "partsB.libraryModelRequests.mine.title": "Mes demandes", // lang: fr-ok
  "partsB.libraryModelRequests.mine.reading": "Lecture de vos demandes…", // lang: fr-ok
  "partsB.libraryModelRequests.mine.empty": "Vous n'avez demandé aucun modèle.", // lang: fr-ok
  "partsB.libraryModelRequests.mine.error": "Vos demandes n'ont pas pu être lues.", // lang: fr-ok
  "partsB.libraryModelRequests.mine.search": "Rechercher dans vos demandes", // lang: fr-ok
  "partsB.libraryModelRequests.status.pending": "En attente", // lang: fr-ok
  "partsB.libraryModelRequests.status.approved": "Approuvée", // lang: fr-ok
  "partsB.libraryModelRequests.status.refused": "Refusée", // lang: fr-ok
  "partsB.libraryModelRequests.status.withdrawn": "Retirée", // lang: fr-ok
  "partsB.libraryModelRequests.scope.project": "Pour le projet", // lang: fr-ok
  "partsB.libraryModelRequests.scope.organisation": "Pour toute l'organisation", // lang: fr-ok
  "partsB.dataClasses.sentence.any": "Tout modèle", // lang: fr-ok
  "partsB.dataClasses.sentence.model": "Un modèle", // lang: fr-ok
  "partsB.dataClasses.sentence.tag": "étiqueté {tag}", // lang: fr-ok
  "partsB.dataClasses.sentence.vendor": "de l'éditeur {vendor}", // lang: fr-ok
  "partsB.dataClasses.sentence.provider": "servi par le fournisseur {provider}", // lang: fr-ok
  "partsB.dataClasses.sentence.anyName": "de n'importe quel nom", // lang: fr-ok
  "partsB.dataClasses.sentence.name": "dont le nom {glob}", // lang: fr-ok
  "partsB.dataClasses.sentence.hosting.onPremise": "hébergé sur l'infrastructure de l'organisation", // lang: fr-ok
  "partsB.dataClasses.sentence.hosting.vendor": "appelé chez son concepteur", // lang: fr-ok
  "partsB.dataClasses.sentence.hosting.aggregator": "appelé via un intermédiaire", // lang: fr-ok
  "partsB.dataClasses.sentence.region": "traité en {regions}", // lang: fr-ok
  "partsB.dataClasses.sentence.retentionNone": "qui ne conserve rien après l'appel", // lang: fr-ok
  "partsB.dataClasses.sentence.retentionOne": "qui conserve ce qu'il reçoit 1 jour au plus", // lang: fr-ok
  "partsB.dataClasses.sentence.retentionDays": "qui conserve ce qu'il reçoit {n} jours au plus", // lang: fr-ok
  "partsB.dataClasses.sentence.noTraining": "qui n'apprend pas de ce qu'il reçoit", // lang: fr-ok
  "partsB.dataClasses.sentence.assurance.contract": "sous un contrat détenu par l'opérateur de la plateforme", // lang: fr-ok
  "partsB.dataClasses.sentence.assurance.declared": "déclaré par le fournisseur", // lang: fr-ok
  "partsB.dataClasses.or": "ou", // lang: fr-ok
  "partsB.dataClasses.orElse": "Ou", // lang: fr-ok
  "partsB.dataClasses.name.public": "publiques", // lang: fr-ok
  "partsB.dataClasses.name.internal": "internes", // lang: fr-ok
  "partsB.dataClasses.name.secret": "secrètes", // lang: fr-ok
  "partsB.dataClasses.fault.empty": "Renseignez ce champ, ou laissez-le de côté.", // lang: fr-ok
  "partsB.dataClasses.fault.version": "Les règles portent sur des faits, pas sur des versions", // lang: fr-ok
  "partsB.dataClasses.fault.days": "Un nombre entier de jours, zéro ou plus.", // lang: fr-ok
  "partsB.dataClasses.fault.emptyList": "Choisissez-en au moins un, ou laissez ce champ de côté.", // lang: fr-ok
  "partsB.dataClasses.fault.noAlternative": "Au moins une alternative : sans elle, aucun modèle ne peut voir ces données", // lang: fr-ok
  "partsB.dataClasses.title": "Classes de données", // lang: fr-ok
  "partsB.dataClasses.intro.what": "Une classe de données dit la sensibilité d'une source : publique, interne ou secrète. La politique ci-dessous dit quels modèles peuvent voir chaque classe.", // lang: fr-ok
  "partsB.dataClasses.intro.run": "La classe d'un run est la plus haute classe de ce que son agent peut atteindre, et non de ce qu'il lit.", // lang: fr-ok
  "partsB.dataClasses.reading": "la politique de données", // lang: fr-ok
  "partsB.dataClasses.mode.title": "Mode", // lang: fr-ok
  "partsB.dataClasses.mode.off": "Désactivé", // lang: fr-ok
  "partsB.dataClasses.mode.offNote": "Rien n'est vérifié.", // lang: fr-ok
  "partsB.dataClasses.mode.report": "Rapport", // lang: fr-ok
  "partsB.dataClasses.mode.reportNote": "Rien n'est refusé ; le rapport ci-dessous montre ce qui le serait.", // lang: fr-ok
  "partsB.dataClasses.mode.enforce": "Appliqué", // lang: fr-ok
  "partsB.dataClasses.mode.enforceNote": "Un run dont le modèle n'est pas autorisé pour ses données est refusé avant de démarrer.", // lang: fr-ok
  "partsB.dataClasses.default.title": "Classe par défaut", // lang: fr-ok
  "partsB.dataClasses.default.note": "La classe de tout ce qui n'en déclare aucune, et de chaque discussion.", // lang: fr-ok
  "partsB.dataClasses.rules.title": "Règles", // lang: fr-ok
  "partsB.dataClasses.rules.lead": "Un modèle peut servir pour cette classe dès qu'au moins une alternative est satisfaite.", // lang: fr-ok
  "partsB.dataClasses.rules.add": "Ajouter une alternative", // lang: fr-ok
  "partsB.dataClasses.rules.edit": "Modifier", // lang: fr-ok
  "partsB.dataClasses.rules.editNamed": "Modifier l'alternative {n} de {class}", // lang: fr-ok
  "partsB.dataClasses.rules.remove": "Retirer", // lang: fr-ok
  "partsB.dataClasses.rules.removeNamed": "Retirer l'alternative {n} de {class}", // lang: fr-ok
  "partsB.dataClasses.rules.reset": "Revenir aux valeurs par défaut de la plateforme", // lang: fr-ok
  "partsB.dataClasses.form.tag": "Étiquette", // lang: fr-ok
  "partsB.dataClasses.form.vendor": "Éditeur", // lang: fr-ok
  "partsB.dataClasses.form.provider": "Fournisseur", // lang: fr-ok
  "partsB.dataClasses.form.model": "Motif du nom du modèle", // lang: fr-ok
  "partsB.dataClasses.form.modelHint": "* remplace n'importe quoi.", // lang: fr-ok
  "partsB.dataClasses.form.retention": "Conservation maximale, en jours", // lang: fr-ok
  "partsB.dataClasses.form.keepsNothing": "Ne conserve rien", // lang: fr-ok
  "partsB.dataClasses.form.training": "N'apprend pas de ce qui est envoyé", // lang: fr-ok
  "partsB.dataClasses.form.assurance": "Qui s'en porte garant", // lang: fr-ok
  "partsB.dataClasses.form.assurance.contract": "Un contrat", // lang: fr-ok
  "partsB.dataClasses.form.assurance.declared": "La déclaration du fournisseur", // lang: fr-ok
  "partsB.dataClasses.form.hosting": "Hébergement", // lang: fr-ok
  "partsB.dataClasses.form.region": "Région", // lang: fr-ok
  "partsB.dataClasses.form.hosting.onPremise": "Hébergé sur l'infrastructure de l'organisation", // lang: fr-ok
  "partsB.dataClasses.form.hosting.vendor": "Appelé chez son concepteur", // lang: fr-ok
  "partsB.dataClasses.form.hosting.aggregator": "Appelé via un intermédiaire", // lang: fr-ok
  "partsB.dataClasses.form.regionAdd": "Ajouter une région", // lang: fr-ok
  "partsB.dataClasses.form.regionRemove": "Retirer la région {region}", // lang: fr-ok
  "partsB.dataClasses.form.preview": "Aperçu", // lang: fr-ok
  "partsB.dataClasses.form.apply": "Garder cette alternative", // lang: fr-ok
  "partsB.dataClasses.form.cancel": "Annuler", // lang: fr-ok
  "partsB.dataClasses.save": "Enregistrer la politique", // lang: fr-ok
  "partsB.dataClasses.saved": "La politique de données est enregistrée.", // lang: fr-ok
  "partsB.dataClasses.readOnly": "Seul un administrateur de l'organisation peut modifier la politique de données.", // lang: fr-ok
  "partsB.dataClasses.refused": "La politique de données a été refusée.", // lang: fr-ok
  "partsB.dataClasses.confirm.title": "Appliquer la politique de données ?", // lang: fr-ok
  "partsB.dataClasses.confirm.body": "Désormais, un run dont le modèle n'est pas autorisé pour ses données est refusé avant de démarrer.", // lang: fr-ok
  "partsB.dataClasses.confirm.count.one": "1 ligne du rapport actuel serait refusée.", // lang: fr-ok
  "partsB.dataClasses.confirm.count.many": "{n} lignes du rapport actuel seraient refusées.", // lang: fr-ok
  "partsB.dataClasses.confirm.verb": "Appliquer", // lang: fr-ok
  "partsB.dataClasses.confirm.cancel": "Annuler", // lang: fr-ok
  "partsB.dataClasses.report.title": "Rapport", // lang: fr-ok
  "partsB.dataClasses.report.cut": "Coupé : des projets manquent.", // lang: fr-ok
  "partsB.dataClasses.report.reading": "le rapport", // lang: fr-ok
  "partsB.dataClasses.report.col.subject": "Sujet", // lang: fr-ok
  "partsB.dataClasses.report.col.class": "Classe", // lang: fr-ok
  "partsB.dataClasses.report.col.raisedBy": "Ce qui l'élève", // lang: fr-ok
  "partsB.dataClasses.report.col.model": "Modèle", // lang: fr-ok
  "partsB.dataClasses.report.col.verdict": "Verdict", // lang: fr-ok
  "partsB.dataClasses.report.col.message": "Message", // lang: fr-ok
  "partsB.dataClasses.report.kind.project": "Projet", // lang: fr-ok
  "partsB.dataClasses.report.kind.agent": "Agent", // lang: fr-ok
  "partsB.dataClasses.report.kind.usage": "Usage de la plateforme", // lang: fr-ok
  "partsB.dataClasses.report.raisedBy": "Élevée par {source}", // lang: fr-ok
  "partsB.dataClasses.report.raisedByDefault": "La classe par défaut", // lang: fr-ok
  "partsB.dataClasses.report.verdict.allowed": "Autorisé", // lang: fr-ok
  "partsB.dataClasses.report.verdict.wouldRefuse": "Serait refusé", // lang: fr-ok
  "partsB.dataClasses.report.verdict.refused": "Refusé", // lang: fr-ok
  "partsB.dataClasses.report.verdict.unassessed": "Non évalué", // lang: fr-ok
  "partsB.dataClasses.report.filter.verdict": "Verdict", // lang: fr-ok
  "partsB.dataClasses.report.filter.verdictAll": "Tous les verdicts", // lang: fr-ok
  "partsB.dataClasses.report.filter.class": "Classe de données", // lang: fr-ok
  "partsB.dataClasses.report.filter.classAll": "Toutes les classes", // lang: fr-ok
  "partsB.dataClasses.report.empty": "Rien à signaler : aucun projet n'utilise encore de modèle", // lang: fr-ok
  "partsB.dataClasses.report.search": "Chercher dans le rapport", // lang: fr-ok
  "partsB.connectorProfiles.label": "Profils", // lang: fr-ok
  "partsB.connectorProfiles.noneDeclared": "Aucun profil déclaré", // lang: fr-ok
  "partsB.connectorProfiles.offer": "Déclarer un profil ({count} disponibles)", // lang: fr-ok
  "partsB.connectorProfiles.none": "Aucun plugin installé ne déclare de profil", // lang: fr-ok
  "partsB.connectorProfiles.kept": "Implémenté", // lang: fr-ok
  "partsB.connectorProfiles.broken": "N'est plus implémenté", // lang: fr-ok
  "partsB.connectorProfiles.add": "Déclarer", // lang: fr-ok
  "partsB.connectorProfiles.remove": "Retirer", // lang: fr-ok
  "partsB.connectorProfiles.addNamed": "Déclarer que ce serveur implémente {profile}", // lang: fr-ok
  "partsB.connectorProfiles.removeNamed": "Retirer {profile}", // lang: fr-ok
  "partsB.connectorProfiles.refused": "Ce serveur ne respecte pas le profil :", // lang: fr-ok
  "partsB.dataClassField.label": "Classe de données", // lang: fr-ok
  "partsB.dataClassField.unset": "Non définie — reprend la classe par défaut de l'organisation ({class})", // lang: fr-ok
  "partsB.dataClassField.declared": "Déclarée par le serveur : {class}", // lang: fr-ok
  "partsB.dataClassField.warning": "Le serveur dit servir des données {declared}. La classer plus bas laisse lire ces données à des modèles qui ne devraient pas voir des données {declared}.", // lang: fr-ok
  "partsB.dataClassField.sameAsConnector": "Identique au connecteur", // lang: fr-ok
  "partsB.dataClassField.adminOnly": "Seul un administrateur de l'organisation peut le classer.", // lang: fr-ok
  "partsB.dataClassField.restricted": "Une base restreinte est toujours secrète", // lang: fr-ok
  "partsB.dataClassField.projectLabel": "Classe de données minimale de ce projet", // lang: fr-ok
  "partsB.dataClassField.projectNone": "Aucune — ce que déclarent ses sources s'applique", // lang: fr-ok
  "partsB.dataClassField.projectHint": "Rien dans ce projet ne tourne en dessous. Le propriétaire peut la relever ; la baisser revient à un administrateur.", // lang: fr-ok
  "partsB.dataClassField.operationLabel": "Classe de données de {name}", // lang: fr-ok
  "partsB.dataClassField.save": "Enregistrer la classe", // lang: fr-ok
  "partsB.dataClassField.saved": "La classe de données est enregistrée.", // lang: fr-ok
  "partsB.dataClassField.refused": "La classe de données a été refusée.", // lang: fr-ok
};
