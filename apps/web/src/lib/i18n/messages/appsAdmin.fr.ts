// SPDX-License-Identifier: Apache-2.0
// The French sentences of the partner's page of customers (S112-34) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsAdmin as english } from "./appsAdmin.en";

export const appsAdmin: Record<keyof typeof english, string> = {
  "appsAdmin.addCustomer": "Ajouter un client", // lang: fr-ok
  "appsAdmin.adminOnly": "Seul un administrateur de l'organisation gère les applications et leurs clients.", // lang: fr-ok
  "appsAdmin.customers": "Clients", // lang: fr-ok
  "appsAdmin.reading": "les clients", // lang: fr-ok
  "appsAdmin.emptyTitle": "Aucun client pour l'instant", // lang: fr-ok
  "appsAdmin.empty": "Une application, ce sont quelques écrans qu'un partenaire livre à ses clients, qui les ouvrent sur leur téléphone sans jamais voir cette console. Les applications viennent des plugins : installez-en un, puis ajoutez votre premier client.", // lang: fr-ok
  "appsAdmin.getPlugins": "Voir les plugins", // lang: fr-ok
  "appsAdmin.noMatch": "Aucun client ne correspond.", // lang: fr-ok
  "appsAdmin.versions": "Versions utilisées", // lang: fr-ok
  "appsAdmin.versionCount": "{n} en {version}", // lang: fr-ok
  "appsAdmin.update": "Mettre à jour les clients", // lang: fr-ok
  "appsAdmin.search": "Chercher un client", // lang: fr-ok
  "appsAdmin.appFilter": "Application", // lang: fr-ok
  "appsAdmin.anyApp": "Toutes les applications", // lang: fr-ok
  "appsAdmin.statusFilter": "État", // lang: fr-ok
  "appsAdmin.anyStatus": "Tous les états", // lang: fr-ok
  "appsAdmin.status.incomplete": "Incomplet", // lang: fr-ok
  "appsAdmin.status.ready": "Prêt", // lang: fr-ok
  "appsAdmin.status.suspended": "Suspendu", // lang: fr-ok
  "appsAdmin.col.customer": "Client", // lang: fr-ok
  "appsAdmin.col.app": "Application", // lang: fr-ok
  "appsAdmin.col.version": "Version", // lang: fr-ok
  "appsAdmin.col.people": "Personnes", // lang: fr-ok
  "appsAdmin.col.status": "État", // lang: fr-ok
  "appsAdmin.col.waiting": "En attente depuis", // lang: fr-ok
  "appsAdmin.col.held": "À approuver", // lang: fr-ok
  "appsAdmin.col.activity": "Dernière activité", // lang: fr-ok
  "appsAdmin.col.project": "Projet", // lang: fr-ok
  "appsAdmin.never": "Jamais", // lang: fr-ok
  "appsAdmin.none": "Rien", // lang: fr-ok
  "appsAdmin.heldCount": "{n} à approuver", // lang: fr-ok
  "appsAdmin.heldHelp": "Des actions qui attendent votre approbation dans la console. Chacune est un message que quelqu'un croit peut-être parti.", // lang: fr-ok
  "appsAdmin.openProject": "Ouvrir le projet", // lang: fr-ok
  "appsAdmin.askAccess": "Demander l'accès", // lang: fr-ok
  "appsAdmin.askAccessFrom": "Vous n'avez aucun rôle sur le projet de ce client. Demandez à l'un de ses responsables : {names}.", // lang: fr-ok
  "appsAdmin.askAccessNobody": "Vous n'avez aucun rôle sur le projet de ce client, et aucun responsable n'est nommé. Demandez à un administrateur de la plateforme.", // lang: fr-ok
  "appsAdmin.settings.title": "Réglages des applications", // lang: fr-ok
  "appsAdmin.settings.transcription": "Modèle qui transcrit une note dictée", // lang: fr-ok
  "appsAdmin.settings.noTranscription": "Aucun : les applications ne proposent pas la dictée", // lang: fr-ok
  "appsAdmin.settings.noAudio": "Aucun modèle activé de l'organisation n'accepte le son.", // lang: fr-ok
  "appsAdmin.settings.pages": "Les pages écrites par des partenaires sont servies dans les applications", // lang: fr-ok
  "appsAdmin.settings.pagesHelp": "Désactivé : la plateforme dessine elle-même chaque écran, et tous les écrans fonctionnent.", // lang: fr-ok
  "appsAdmin.save": "Enregistrer", // lang: fr-ok
  "appsAdmin.saved": "Enregistré.", // lang: fr-ok
  "appsAdmin.refused": "La plateforme a refusé.", // lang: fr-ok
  "appsAdmin.add.noApps": "Aucun plugin installé n'apporte d'application. Installez-en un d'abord.", // lang: fr-ok
  "appsAdmin.add.apps": "les applications", // lang: fr-ok
  "appsAdmin.add.app": "Application", // lang: fr-ok
  "appsAdmin.add.name": "Nom du client", // lang: fr-ok
  "appsAdmin.add.slug": "Nom court, dans l'adresse", // lang: fr-ok
  "appsAdmin.add.slugHelp": "Minuscules, chiffres et traits d'union. Il nomme le projet et ne se change plus ensuite.", // lang: fr-ok
  "appsAdmin.add.reference": "Votre référence (facultative)", // lang: fr-ok
  "appsAdmin.add.language": "Langue", // lang: fr-ok
  "appsAdmin.add.timeZone": "Fuseau horaire", // lang: fr-ok
  "appsAdmin.add.settings": "Réglages de l'application", // lang: fr-ok
  "appsAdmin.add.team": "Qui de votre équipe peut lire ce client", // lang: fr-ok
  "appsAdmin.add.teamHelp": "Ces personnes voient le travail de ce client. L'une au moins est responsable du projet, pour approuver ce qui attend. Le client voit leurs noms.", // lang: fr-ok
  "appsAdmin.add.teammate": "Personne de l'équipe", // lang: fr-ok
  "appsAdmin.add.teamRole": "Rôle sur le projet", // lang: fr-ok
  "appsAdmin.add.addTeammate": "Ajouter quelqu'un de l'équipe", // lang: fr-ok
  "appsAdmin.add.needOwner": "Nommez au moins un responsable du projet.", // lang: fr-ok
  "appsAdmin.add.first": "La première personne à inviter (facultatif)", // lang: fr-ok
  "appsAdmin.add.create": "Créer le client", // lang: fr-ok
  "appsAdmin.add.creating": "Création…", // lang: fr-ok
  "appsAdmin.add.done": "{name} est ajouté.", // lang: fr-ok
  "appsAdmin.add.linkGone": "Le lien d'invitation n'est donné qu'une fois et n'est pas revenu cette fois. Invitez à nouveau la personne depuis la page du client.", // lang: fr-ok
  "appsAdmin.add.see": "Voir ce client", // lang: fr-ok
  "appsAdmin.role.project_owner": "Responsable", // lang: fr-ok
  "appsAdmin.role.contributor": "Contributeur", // lang: fr-ok
  "appsAdmin.role.approver": "Approbateur", // lang: fr-ok
  "appsAdmin.role.viewer": "Lecteur", // lang: fr-ok
  "appsAdmin.remove": "Retirer", // lang: fr-ok
  "appsAdmin.look.title": "Apparence", // lang: fr-ok
  "appsAdmin.look.colour": "Couleur", // lang: fr-ok
  "appsAdmin.look.useColour": "Donner à ce client sa propre couleur", // lang: fr-ok
  "appsAdmin.look.logo": "Logo (PNG ou SVG, 64 Ko au plus)", // lang: fr-ok
  "appsAdmin.look.logoRefused": "Le logo doit être un PNG ou un SVG de 64 Ko au plus.", // lang: fr-ok
  "appsAdmin.look.noLogo": "Enlever le logo", // lang: fr-ok
  "appsAdmin.look.example": "Exemple", // lang: fr-ok
  "appsAdmin.look.button": "Envoyer", // lang: fr-ok
  "appsAdmin.invite.email": "Adresse e-mail", // lang: fr-ok
  "appsAdmin.invite.name": "Nom (facultatif)", // lang: fr-ok
  "appsAdmin.invite.role": "Rôle dans l'application", // lang: fr-ok
  "appsAdmin.invite.mail": "Envoyer aussi le lien par e-mail", // lang: fr-ok
  "appsAdmin.invite.invite": "Inviter", // lang: fr-ok
  "appsAdmin.invite.link": "Lien d'invitation pour {email}", // lang: fr-ok
  "appsAdmin.invite.once": "Copiez-le maintenant : il n'est montré qu'une fois, ne sert qu'une fois et expire.", // lang: fr-ok
  "appsAdmin.invite.mailed": "Il a aussi été envoyé par e-mail.", // lang: fr-ok
  "appsAdmin.invite.notMailed": "Il n'a pas été envoyé par e-mail : envoyez-le vous-même.", // lang: fr-ok
  "appsAdmin.invite.copy": "Copier le lien", // lang: fr-ok
  "appsAdmin.invite.copied": "Copié.", // lang: fr-ok
  "appsAdmin.invite.qr": "Code QR du lien d'invitation", // lang: fr-ok
  "appsAdmin.customer.reading": "ce client", // lang: fr-ok
  "appsAdmin.customer.all": "Tous les clients", // lang: fr-ok
  "appsAdmin.customer.missing": "Ce qui manque", // lang: fr-ok
  "appsAdmin.customer.nothingMissing": "Rien ne manque.", // lang: fr-ok
  "appsAdmin.customer.version": "Version {version}", // lang: fr-ok
  "appsAdmin.customer.newVersion": "La version {version} est installée", // lang: fr-ok
  "appsAdmin.customer.address": "Adresse de l'application", // lang: fr-ok
  "appsAdmin.missing.setting": "Le réglage « {name} » est vide.", // lang: fr-ok
  "appsAdmin.missing.connector": "Le connecteur « {name} » est absent ou non connecté.", // lang: fr-ok
  "appsAdmin.missing.connector_shared": "Le connecteur « {name} » n'est pas réservé au projet de ce client.", // lang: fr-ok
  "appsAdmin.missing.operation_waits": "« {operation} » de « {name} » attend une approbation, même après la décision de la personne.", // lang: fr-ok
  "appsAdmin.missing.sends_alone": "« {operation} » de « {name} » s'exécute sans que personne décide.", // lang: fr-ok
  "appsAdmin.missing.workflow": "Le workflow « {name} » est absent ou désactivé.", // lang: fr-ok
  "appsAdmin.missing.group": "Personne ne répond pour le rôle « {name} ».", // lang: fr-ok
  "appsAdmin.missing.transcription": "Aucun modèle n'est choisi pour transcrire les notes dictées.", // lang: fr-ok
  "appsAdmin.missing.mail_sender": "Aucun moyen d'envoyer les codes de connexion par e-mail.", // lang: fr-ok
  "appsAdmin.missing.person": "Personne n'est invité.", // lang: fr-ok
  "appsAdmin.missing.account_not_connected": "La personne n'a pas connecté son compte « {name} ».", // lang: fr-ok
  "appsAdmin.customer.personal":
    "L'application personnelle d'un membre, utilisée avec son propre compte. Seule cette personne lit son travail : personne n'y est invité, et ni copie ni réglage n'est montré à quelqu'un d'autre.", // lang: fr-ok
  "appsAdmin.fix.setting": "Remplir les réglages", // lang: fr-ok
  "appsAdmin.fix.create": "Créer le connecteur « {name} »", // lang: fr-ok
  "appsAdmin.fix.server": "Serveur à partir duquel le créer", // lang: fr-ok
  "appsAdmin.fix.noServer": "Aucun serveur installé ne peut le créer. Installez un plugin qui le permet.", // lang: fr-ok
  "appsAdmin.fix.secrets": "Saisir ses réglages et secrets dans la page des connecteurs", // lang: fr-ok
  "appsAdmin.fix.shared": "Il a été créé pour davantage que ce client. Supprimez-le dans la page des connecteurs, puis créez-le ici.", // lang: fr-ok
  "appsAdmin.fix.openConnector": "Ouvrir le connecteur", // lang: fr-ok
  "appsAdmin.fix.afterPerson": "La laisser s'exécuter après la décision de la personne", // lang: fr-ok
  "appsAdmin.fix.afterPersonAsk": "« {operation} » de « {name} » s'exécutera dès qu'une personne de l'application décide à l'étape précédente, sans autre approbation. Par tout autre chemin, elle attend toujours votre approbation.", // lang: fr-ok
  "appsAdmin.fix.workflow": "Ouvrir le workflow pour l'activer", // lang: fr-ok
  "appsAdmin.fix.group": "Inviter quelqu'un avec ce rôle", // lang: fr-ok
  "appsAdmin.fix.transcription": "Choisir le modèle", // lang: fr-ok
  "appsAdmin.fix.mail": "Configurer un canal e-mail", // lang: fr-ok
  "appsAdmin.fix.person": "Inviter une personne", // lang: fr-ok
  "appsAdmin.own.title": "La voir comme le client", // lang: fr-ok
  "appsAdmin.own.open": "Ouvrir l'application", // lang: fr-ok
  "appsAdmin.own.noGrant": "Vous n'avez pas accès à cette application. Invitez-vous pour voir ce que voit le client : votre nom apparaît alors parmi ses personnes.", // lang: fr-ok
  "appsAdmin.own.invite": "M'inviter", // lang: fr-ok
  "appsAdmin.people.title": "Personnes de l'application", // lang: fr-ok
  "appsAdmin.people.reading": "les personnes", // lang: fr-ok
  "appsAdmin.people.empty": "Personne n'a encore accès.", // lang: fr-ok
  "appsAdmin.people.seen": "Vu {when}", // lang: fr-ok
  "appsAdmin.people.phone": "Un téléphone transmet pour cette personne", // lang: fr-ok
  "appsAdmin.people.removeAsk": "Retirer {email} met fin à son accès immédiatement : ses sessions sur tous les appareils, ses téléphones et ses notifications.", // lang: fr-ok
  "appsAdmin.people.invitations": "Invitations en attente", // lang: fr-ok
  "appsAdmin.people.expires": "Expire {when}", // lang: fr-ok
  "appsAdmin.people.revoke": "Annuler", // lang: fr-ok
  "appsAdmin.people.revokeAsk": "Le lien envoyé à {email} cesse de fonctionner.", // lang: fr-ok
  "appsAdmin.edit.title": "Nom, réglages et apparence", // lang: fr-ok
  "appsAdmin.edit.open": "Les modifier", // lang: fr-ok
  "appsAdmin.project.title": "Projet et accès", // lang: fr-ok
  "appsAdmin.suspend": "Suspendre", // lang: fr-ok
  "appsAdmin.suspendAsk": "L'application se ferme immédiatement à ses personnes et leurs téléphones ne transmettent plus. Le travail en cours continue.", // lang: fr-ok
  "appsAdmin.resume": "Rouvrir", // lang: fr-ok
  "appsAdmin.export.title": "Export", // lang: fr-ok
  "appsAdmin.export.ask": "Exporter les données de ce client", // lang: fr-ok
  "appsAdmin.export.preparing": "L'export est en préparation.", // lang: fr-ok
  "appsAdmin.export.ready": "Prêt, demandé {when}.", // lang: fr-ok
  "appsAdmin.export.failed": "L'export a échoué. Demandez-le à nouveau.", // lang: fr-ok
  "appsAdmin.export.expired": "L'export a expiré. Demandez-le à nouveau.", // lang: fr-ok
  "appsAdmin.export.download": "Télécharger", // lang: fr-ok
  "appsAdmin.removeCustomer": "Retirer ce client", // lang: fr-ok
  "appsAdmin.removeAsk": "Retirés : l'application pour ce client, les accès de ses personnes, invitations, sessions, téléphones et notifications. Conservés : le projet « {project} » avec tout son travail et ses documents, et les connecteurs qui lui sont réservés.", // lang: fr-ok
  "appsAdmin.removePersonalAsk":
    "Retirés pour de bon : l’application de ce membre, ses sessions et son téléphone, et son projet avec tout ce qu’il contient.", // lang: fr-ok
  "appsAdmin.removeErase": "Pour effacer les données, effacez le projet depuis ses réglages, dans la Zone de danger. Une fois effacé, le nom court « {slug} » ne pourra plus jamais être utilisé.", // lang: fr-ok
  "appsAdmin.removeConfirm": "Retirer le client", // lang: fr-ok
  "appsAdmin.usage.quiet": "Pas ouverte depuis 14 jours", // lang: fr-ok
  "appsAdmin.usage.thisMonth": "Ce mois-ci", // lang: fr-ok
  "appsAdmin.usage.people": "{n} venu(s)", // lang: fr-ok
  "appsAdmin.usage.title": "Usage et coût", // lang: fr-ok
  "appsAdmin.usage.soFar": "{month}, à ce jour. Compté {when} : un coût peut arriver plus tard.", // lang: fr-ok
  "appsAdmin.usage.came": "Personnes venues", // lang: fr-ok
  "appsAdmin.usage.decisions": "Décisions prises", // lang: fr-ok
  "appsAdmin.usage.workItems": "Tickets ouverts", // lang: fr-ok
  "appsAdmin.usage.cost": "Coût des modèles", // lang: fr-ok
  "appsAdmin.usage.minutes": "Minutes d'exécution des agents", // lang: fr-ok
  "appsAdmin.usage.messages": "Messages envoyés par téléphone", // lang: fr-ok
  "appsAdmin.usage.openedBy": "Ouverts par :", // lang: fr-ok
  "appsAdmin.usage.by.person": "une personne", // lang: fr-ok
  "appsAdmin.usage.by.phone": "un téléphone", // lang: fr-ok
  "appsAdmin.usage.by.mail": "un e-mail", // lang: fr-ok
  "appsAdmin.usage.by.schedule": "une planification", // lang: fr-ok
  "appsAdmin.usage.by.other": "autre chose", // lang: fr-ok
  "appsAdmin.usage.byMonth": "Mois par mois", // lang: fr-ok
  "appsAdmin.usage.month": "Mois", // lang: fr-ok
  "appsAdmin.usage.monthOfCsv": "Mois du CSV", // lang: fr-ok
  "appsAdmin.usage.download": "Télécharger le mois (CSV)", // lang: fr-ok
};
