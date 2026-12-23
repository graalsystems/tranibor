// SPDX-License-Identifier: Apache-2.0
// The French messages of the shared components whose file names start with a to l (ADR 0241). The whole-file marker below covers the ratchet; the added-lines
// check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { partsA as english } from "./partsA.en";

export const partsA: Record<keyof typeof english, string> = {
  "partsA.access.kind.read": "lecture", // lang: fr-ok
  "partsA.access.kind.write": "écriture", // lang: fr-ok
  "partsA.access.kind.execute": "exécution", // lang: fr-ok
  "partsA.access.kind.network": "réseau", // lang: fr-ok
  "partsA.access.kind.tool": "outil", // lang: fr-ok
  "partsA.access.kind.other": "autre", // lang: fr-ok
  "partsA.access.title": "Accès", // lang: fr-ok
  "partsA.access.summary": "{events} événements · {refusals} refus", // lang: fr-ok
  "partsA.access.inferred": "{count} types déduits", // lang: fr-ok
  "partsA.access.empty": "Aucun accès enregistré pour cette exécution.", // lang: fr-ok
  "partsA.access.refused": "Refusés", // lang: fr-ok
  "partsA.access.noReason": "sans motif", // lang: fr-ok
  "partsA.access.kind": "Type", // lang: fr-ok
  "partsA.access.target": "Cible", // lang: fr-ok
  "partsA.access.requests": "Demandes", // lang: fr-ok
  "partsA.access.refusedCount": "{count} refusés", // lang: fr-ok
  "partsA.access.toolCost": "Outils du catalogue : {cost} €", // lang: fr-ok
  "partsA.agentPlan.status.pending": "à faire", // lang: fr-ok
  "partsA.agentPlan.status.inProgress": "en cours", // lang: fr-ok
  "partsA.agentPlan.status.completed": "fait", // lang: fr-ok
  "partsA.agentPlan.progress": "{done} sur {total}", // lang: fr-ok
  "partsA.agentPlan.progressDone": "faites", // lang: fr-ok
  "partsA.agentPlan.revision": "Révision {number}", // lang: fr-ok
  "partsA.agentPlan.tasksDone": "Tâches faites", // lang: fr-ok
  "partsA.agentPlan.plan": "Plan de l'agent", // lang: fr-ok
  "partsA.agentPlan.removedIn": "retirée à la révision {revision}", // lang: fr-ok
  "partsA.agentPlan.afterDone": ", après avoir été marquée faite", // lang: fr-ok
  "partsA.agentPlan.high": "Haute", // lang: fr-ok
  "partsA.common.attempt": "tentative {attempt}", // lang: fr-ok
  "partsA.common.agent": "agent {agent}", // lang: fr-ok
  "partsA.agentProposal.proposedBy": "Proposé par", // lang: fr-ok
  "partsA.agentProposal.outcome": "résultat : {outcome}", // lang: fr-ok
  "partsA.agentProposal.confidence": "confiance {confidence}", // lang: fr-ok
  "partsA.agentProposal.noRepositoryChange":
    "Aucun changement dans le dépôt : c'est une proposition à appliquer. L'agent n'a rien commité et n'a ouvert aucune pull request.", // lang: fr-ok
  "partsA.common.files.one": "{count} fichier", // lang: fr-ok
  "partsA.common.files.many": "{count} fichiers", // lang: fr-ok
  "partsA.artifactValue.patchWithheld": "patch retenu", // lang: fr-ok
  "partsA.artifacts.none":
    "aucun artefact pour l'instant : les étapes n'ont produit aucune sortie.", // lang: fr-ok
  "partsA.artifacts.tabs": "artefacts", // lang: fr-ok
  "partsA.artifacts.revision": "révision", // lang: fr-ok
  "partsA.artifacts.download": "télécharger {filename}", // lang: fr-ok
  "partsA.artifacts.export": "Exporter {name} vers {format}", // lang: fr-ok
  "partsA.artifacts.exportFormat.docx": "Word",
  "partsA.artifacts.exportFormat.pptx": "PowerPoint",
  "partsA.artifacts.exportFormat.xlsx": "Excel",
  "partsA.artifacts.producedBy": "Produit par", // lang: fr-ok
  "partsA.artifacts.aStep": "une étape", // lang: fr-ok
  "partsA.artifacts.readBy": "lu par", // lang: fr-ok
  "partsA.artifacts.refused": "cette révision n'est pas affichée : {reason}", // lang: fr-ok
  "partsA.artifacts.loading": "chargement du contenu…", // lang: fr-ok
  "partsA.artifacts.readingFile": "Lecture du fichier…", // lang: fr-ok
  "partsA.artifacts.cannotPlay":
    "Votre navigateur ne peut pas lire {mediaType} : téléchargez le fichier.", // lang: fr-ok
  "partsA.artifacts.downloadOnly":
    "La console n'ouvre pas ce fichier ; téléchargez-le pour le lire.", // lang: fr-ok
  "partsA.artifacts.reading": "lecture…", // lang: fr-ok
  "partsA.artifacts.sarifInvalid": "ce rapport SARIF n'est pas un JSON valide.", // lang: fr-ok
  "partsA.artifacts.sarifEmpty": "le rapport ne contient aucun résultat.", // lang: fr-ok
  "partsA.artifacts.sarifResults": "résultats sarif", // lang: fr-ok
  "partsA.artifacts.sarif.level": "niveau", // lang: fr-ok
  "partsA.artifacts.sarif.rule": "règle", // lang: fr-ok
  "partsA.artifacts.sarif.message": "message", // lang: fr-ok
  "partsA.artifacts.sarif.location": "emplacement", // lang: fr-ok
  "partsA.artifacts.sarif.tool": "outil", // lang: fr-ok
  "partsA.common.refused": "refusé", // lang: fr-ok
  "partsA.common.Refused": "Refusé", // lang: fr-ok
  "partsA.common.cancel": "Annuler", // lang: fr-ok
  "partsA.confirmation.required": "obligatoire", // lang: fr-ok
  "partsA.connectors.savedConnected": "Connecteur {kind} enregistré : connecté", // lang: fr-ok
  "partsA.connectors.savedFailing":
    "Connecteur {kind} enregistré : en échec, {error}", // lang: fr-ok
  "partsA.connectors.testFailed": "le test a échoué", // lang: fr-ok
  "partsA.connectors.savedUntested":
    "Connecteur {kind} enregistré : pas encore testé", // lang: fr-ok
  "partsA.connectors.secretSaved": "{kind} : {field} enregistré", // lang: fr-ok
  "partsA.connectors.secretCleared": "{kind} : {field} effacé", // lang: fr-ok
  "partsA.connectors.connectionOk": "{kind} : connexion OK", // lang: fr-ok
  "partsA.connectors.addConnector": "Ajouter un connecteur", // lang: fr-ok
  "partsA.common.add": "Ajouter", // lang: fr-ok
  "partsA.contextBreakdown.title": "Contexte", // lang: fr-ok
  "partsA.contextBreakdown.notMeasurable":
    "Non mesurable pour ce backend : la plateforme ne voit pas ses appels au modèle.", // lang: fr-ok
  "partsA.contextBreakdown.notMeasurableNamed":
    "Non mesurable pour ce backend ({backend}) : la plateforme ne voit pas ses appels au modèle.", // lang: fr-ok
  "partsA.contextBreakdown.noCall":
    "Aucun appel au modèle mesuré pour l'instant.", // lang: fr-ok
  "partsA.contextBreakdown.tokens": "jetons", // lang: fr-ok
  "partsA.contextBreakdown.ofWindow": "sur {window}", // lang: fr-ok
  "partsA.contextBreakdown.call": "appel {call}", // lang: fr-ok
  "partsA.contextBreakdown.freeUnknownLong":
    "Espace libre inconnu : le catalogue ne connaît pas la fenêtre de ce modèle", // lang: fr-ok
  "partsA.contextBreakdown.free": "{free} libres", // lang: fr-ok
  "partsA.contextBreakdown.bar": "Contexte : {sections}", // lang: fr-ok
  "partsA.contextBreakdown.freeUnknown": "espace libre inconnu", // lang: fr-ok
  "partsA.contextBreakdown.freeShare": "libre {share}", // lang: fr-ok
  "partsA.contextBreakdown.section": "Partie", // lang: fr-ok
  "partsA.contextBreakdown.tokensHeader": "Jetons", // lang: fr-ok
  "partsA.contextBreakdown.ofTheWindow": "De la fenêtre", // lang: fr-ok
  "partsA.contextBreakdown.ofTheTotal": "Du total", // lang: fr-ok
  "partsA.contextBreakdown.freeSpace": "Espace libre", // lang: fr-ok
  "partsA.contextBreakdown.unknown": "inconnu", // lang: fr-ok
  "partsA.contextBreakdown.note":
    "Répartition estimée, total exact : le modèle a compté {count} jetons d'entrée ; la plateforme estime chaque partie et les ramène à ce total.", // lang: fr-ok
  "partsA.contextBreakdown.callsKept":
    "{count} appels conservés pour cette exécution.", // lang: fr-ok
  "partsA.contextReduction.title": "réduction du contexte", // lang: fr-ok
  "partsA.contextReduction.onShellOutput": "sur la sortie du shell", // lang: fr-ok
  "partsA.contextReduction.appliedBy": "appliqué par {backend}", // lang: fr-ok
  "partsA.contextReduction.notApplied":
    "non appliqué : {backend} n'a pas de hook pour cela", // lang: fr-ok
  "partsA.contextReduction.endedBeforeAgent":
    "l'exécution s'est terminée avant le démarrage de son agent", // lang: fr-ok
  "partsA.contextReduction.compression": "compression", // lang: fr-ok
  "partsA.contextReduction.ran": "exécutée", // lang: fr-ok
  "partsA.contextReduction.profile": "profil {profile}", // lang: fr-ok
  "partsA.contextReduction.unavailableFailed": "indisponible, étape en échec", // lang: fr-ok
  "partsA.contextReduction.unavailableDirect":
    "indisponible, passage direct par la passerelle", // lang: fr-ok
  "partsA.contextReduction.endedBefore":
    "l'exécution s'est terminée avant son démarrage", // lang: fr-ok
  "partsA.contextReduction.removed": "{removed} jetons retirés sur {before}", // lang: fr-ok
  "partsA.contextReduction.savings":
    "{compressed} requêtes au modèle compressées sur {requests} · {retrievals} original(aux) redemandé(s) · décompte propre de headroom, avant la passerelle : le coût est celui de la passerelle", // lang: fr-ok
  "partsA.costGraph.chart": "Coût par jour, {count} jours", // lang: fr-ok
  "partsA.costGraph.chartPeak":
    "Coût par jour, {count} jours : maximum {amount} le {day}", // lang: fr-ok
  "partsA.costGraph.bar": "{day} — {amount} ({runs} exécutions)", // lang: fr-ok
  "partsA.costGraph.asTable": "Sous forme de tableau", // lang: fr-ok
  "partsA.costGraph.table": "Coût par jour", // lang: fr-ok
  "partsA.costGraph.day": "Jour", // lang: fr-ok
  "partsA.costGraph.cost": "Coût", // lang: fr-ok
  "partsA.costGraph.runs": "Exécutions", // lang: fr-ok
  "partsA.crossBackend.eyebrow": "Revue", // lang: fr-ok
  "partsA.crossBackend.title": "Revue croisée entre backends", // lang: fr-ok
  "partsA.crossBackend.required": "exigée par la politique", // lang: fr-ok
  "partsA.crossBackend.what": "la revue croisée entre backends", // lang: fr-ok
  "partsA.crossBackend.since": "Depuis le {date}", // lang: fr-ok
  "partsA.crossBackend.other": "Revue par un autre backend", // lang: fr-ok
  "partsA.crossBackend.same": "Revue par le même backend", // lang: fr-ok
  "partsA.crossBackend.caught.one": "{caught} détectée(s) sur {reviews} revue", // lang: fr-ok
  "partsA.crossBackend.caught.many":
    "{caught} détectée(s) sur {reviews} revues", // lang: fr-ok
  "partsA.crossBackend.backends": "Backends :", // lang: fr-ok
  "partsA.crossBackend.noReview": "Aucune revue pour l'instant", // lang: fr-ok
  "partsA.dataHandling.unknown": "inconnu", // lang: fr-ok
  "partsA.dataHandling.days": "{count} jours", // lang: fr-ok
  "partsA.dataHandling.yes": "oui", // lang: fr-ok
  "partsA.dataHandling.no": "non", // lang: fr-ok
  "partsA.dataHandling.declared":
    "Tranibor connaît ce backend ainsi : conservation {retention}, réutilisation {reuse}, région {region}. Votre déclaration ne peut être que plus stricte, et doit citer les conditions dont elle provient. Une valeur inconnue fait échouer toute limite qui la lit.", // lang: fr-ok
  "partsA.dataHandling.retention": "Conservation des requêtes (jours)", // lang: fr-ok
  "partsA.dataHandling.notDeclared": "Non déclaré (inconnu)", // lang: fr-ok
  "partsA.dataHandling.reuse":
    "Requêtes réutilisées (pour entraîner, classer ou réindexer)", // lang: fr-ok
  "partsA.dataHandling.No": "Non", // lang: fr-ok
  "partsA.dataHandling.Yes": "Oui", // lang: fr-ok
  "partsA.dataHandling.region": "Région de traitement des requêtes", // lang: fr-ok
  "partsA.dataHandling.regionPlaceholder": "Non déclaré (inconnu), p. ex. eu", // lang: fr-ok
  "partsA.dataHandling.terms": "Référence des conditions", // lang: fr-ok
  "partsA.dataHandling.termsRequired":
    "(obligatoire dès qu'une valeur est déclarée)", // lang: fr-ok
  "partsA.dataHandling.termsPlaceholder":
    "Réf. du contrat, section ou URL datée", // lang: fr-ok
  "partsA.diffView.note.noPatch":
    "Le SCM ne fournit aucun texte pour ce fichier : vide, binaire ou trop volumineux.", // lang: fr-ok
  "partsA.diffView.note.cut":
    "Coupé : le diff de cette branche dépasse ce que la plateforme conserve.", // lang: fr-ok
  "partsA.diffView.note.withheld":
    "Retenu : un secret a été détecté dans ce fichier.", // lang: fr-ok
  "partsA.diffView.fileCut":
    "Seules les {max} premières lignes sont affichées : téléchargez le diff pour lire la suite.", // lang: fr-ok
  "partsA.diffView.status.added": "Ajouté", // lang: fr-ok
  "partsA.diffView.status.removed": "Supprimé", // lang: fr-ok
  "partsA.diffView.status.renamed": "Renommé", // lang: fr-ok
  "partsA.diffView.outOfScope": "Hors périmètre", // lang: fr-ok
  "partsA.diffView.empty": "Ce diff est vide.", // lang: fr-ok
  "partsA.diffView.withheld":
    "Le patch d'un fichier est retenu lorsqu'il contient ce qui ressemble à un secret ({files}) : seuls son nom et ses compteurs sont conservés.", // lang: fr-ok
  "partsA.diffView.truncated":
    "Ce diff dépasse ce que la plateforme conserve : les fichiers qui n'y tenaient pas sont listés sans leur patch.", // lang: fr-ok
  "partsA.diffView.notShown": "Ce diff n'est pas affiché : {reason}", // lang: fr-ok
  "partsA.diffView.loading": "Chargement du diff…", // lang: fr-ok
  "partsA.docsLink.learnMore": "En savoir plus", // lang: fr-ok
  "partsA.docsLink.newTab": "documentation, s'ouvre dans un nouvel onglet", // lang: fr-ok
  "partsA.docsLink.helpTitle": "Documentation (s'ouvre dans un nouvel onglet)", // lang: fr-ok
  "partsA.docsLink.help": "Aide", // lang: fr-ok
  "partsA.edition.feature.multiOrg":
    "plusieurs organisations sur une seule installation", // lang: fr-ok
  "partsA.edition.feature.saml": "connexion SAML, par organisation", // lang: fr-ok
  "partsA.edition.feature.scim":
    "provisionnement SCIM des utilisateurs et des groupes", // lang: fr-ok
  "partsA.edition.feature.sessionRevocation":
    "révocation des sessions côté serveur", // lang: fr-ok
  "partsA.edition.feature.freshAuthentication":
    "une politique de réauthentification par organisation", // lang: fr-ok
  "partsA.edition.feature.caps":
    "des plafonds mensuels de dépense et de concurrence par organisation", // lang: fr-ok
  "partsA.edition.feature.quota": "un quota Kubernetes par namespace de projet", // lang: fr-ok
  "partsA.edition.feature.suspension": "la suspension d'une organisation", // lang: fr-ok
  "partsA.edition.feature.export": "l'export d'une organisation", // lang: fr-ok
  "partsA.edition.feature.deletion": "la suppression d'une organisation", // lang: fr-ok
  "partsA.edition.feature.platformAdmins":
    "des administrateurs de la plateforme", // lang: fr-ok
  "partsA.edition.feature.theme":
    "une apparence personnalisée par instance et par organisation", // lang: fr-ok
  "partsA.edition.publishedByTitle":
    "Édition entreprise, publiée par {publisher}", // lang: fr-ok
  "partsA.edition.communityTitle":
    "Édition communautaire : la plateforme open source", // lang: fr-ok
  "partsA.edition.enterprise": "Édition entreprise", // lang: fr-ok
  "partsA.edition.community": "Édition communautaire", // lang: fr-ok
  "partsA.edition.edition": "Édition", // lang: fr-ok
  "partsA.edition.publishedBy": "publiée par {publisher}", // lang: fr-ok
  "partsA.edition.core": "cœur", // lang: fr-ok
  "partsA.edition.version": "version", // lang: fr-ok
  "partsA.edition.enterpriseFeatures": "Fonctions de l'édition entreprise", // lang: fr-ok
  "partsA.edition.communityCore":
    "Cette installation fait tourner le cœur communautaire : une seule organisation. L'édition entreprise ajoute :", // lang: fr-ok
  "partsA.edition.whatItAdds": "Ce qu'ajoute l'édition entreprise", // lang: fr-ok
  "partsA.edition.footerText":
    "Un dossier entre, une mise en production maîtrisée en sort.", // lang: fr-ok
  "partsA.edition.versionInformation": "les informations de version", // lang: fr-ok
  "partsA.edition.deployedVersion": "Version déployée", // lang: fr-ok
  "partsA.edition.product": "Produit", // lang: fr-ok
  "partsA.edition.coreRow": "Cœur", // lang: fr-ok
  "partsA.edition.licence": "licence", // lang: fr-ok
  "partsA.edition.editionVersion": "Version de l'édition", // lang: fr-ok
  "partsA.edition.publisher": "Éditeur", // lang: fr-ok
  "partsA.edition.editionLicence": "Licence de l'édition", // lang: fr-ok
  "partsA.edition.buildRevision": "Révision du build", // lang: fr-ok
  "partsA.edition.notRecorded": "non enregistrée", // lang: fr-ok
  "partsA.edition.links": "Liens", // lang: fr-ok
  "partsA.edition.sourceRepository": "Dépôt des sources", // lang: fr-ok
  "partsA.edition.documentation": "Documentation", // lang: fr-ok
  "partsA.edition.copyForSupport": "Copier pour le support", // lang: fr-ok
  "partsA.edition.copied": "Copié.", // lang: fr-ok
  "partsA.edition.copyFailed":
    "Copie impossible : sélectionnez plutôt les valeurs ci-dessus.", // lang: fr-ok
  "partsA.edition.about": "À propos", // lang: fr-ok
  "partsA.evalMatrix.backend": "Backend", // lang: fr-ok
  "partsA.evalMatrix.model": "Modèle", // lang: fr-ok
  "partsA.evalMatrix.validated": "Validé", // lang: fr-ok
  "partsA.evalMatrix.success": "Succès", // lang: fr-ok
  "partsA.evalMatrix.medianCost": "Coût médian", // lang: fr-ok
  "partsA.evalMatrix.memory": "Mémoire", // lang: fr-ok
  "partsA.evalMatrix.context": "Contexte", // lang: fr-ok
  "partsA.evalMatrix.tokensInTitle":
    "jetons d'entrée, lectures du cache comprises", // lang: fr-ok
  "partsA.evalMatrix.tokensIn": "Jetons en entrée", // lang: fr-ok
  "partsA.evalMatrix.cacheRead": "Lecture du cache", // lang: fr-ok
  "partsA.evalMatrix.cacheWriteTitle":
    "jetons d'entrée écrits dans le cache, plus chers qu'un jeton neuf", // lang: fr-ok
  "partsA.evalMatrix.cacheWrite": "Écriture du cache", // lang: fr-ok
  "partsA.evalMatrix.tokensOut": "Jetons en sortie", // lang: fr-ok
  "partsA.evalMatrix.turns": "Tours", // lang: fr-ok
  "partsA.evalMatrix.with": "Avec", // lang: fr-ok
  "partsA.evalMatrix.without": "Sans", // lang: fr-ok
  "partsA.evidence.typing": "typage", // lang: fr-ok
  "partsA.evidence.testsNotRun": "{run} exécutés, {notRun} impossibles à exécuter ici", // lang: fr-ok
  "partsA.evidence.coverage": "couverture", // lang: fr-ok
  "partsA.evidence.title": "Preuves", // lang: fr-ok
  "partsA.evidence.empty": "Aucune preuve enregistrée.", // lang: fr-ok
  "partsA.evidence.fact": "{name} : {value}", // lang: fr-ok
  "partsA.gettingStarted.state.done": "fait", // lang: fr-ok
  "partsA.gettingStarted.state.check": "à vérifier", // lang: fr-ok
  "partsA.gettingStarted.state.todo": "à faire", // lang: fr-ok
  "partsA.gettingStarted.title": "Premiers pas", // lang: fr-ok
  "partsA.gettingStarted.progress": "{done} sur {total} faits", // lang: fr-ok
  "partsA.gettingStarted.fix": "Corriger", // lang: fr-ok
  "partsA.githubRepo.install": "Installer sur GitHub", // lang: fr-ok
  "partsA.githubRepo.linkFailed": "le lien d'installation n'a pas pu être créé", // lang: fr-ok
  "partsA.githubRepo.placeholder": "propriétaire/dépôt", // lang: fr-ok
  "partsA.githubRepo.noApp":
    "Ce déploiement n'a pas de GitHub App : saisissez le dépôt sous la forme propriétaire/dépôt.", // lang: fr-ok
  "partsA.githubRepo.notInstalledOn":
    "L'app Tranibor n'est pas installée sur {owner} pour cette organisation.", // lang: fr-ok
  "partsA.githubRepo.pickInstead": "Choisir plutôt dans la liste", // lang: fr-ok
  "partsA.githubRepo.selected": "Sélectionné :", // lang: fr-ok
  "partsA.githubRepo.notInstalled":
    "L'app Tranibor n'est installée sur aucun compte GitHub de cette organisation.", // lang: fr-ok
  "partsA.githubRepo.refresh": "Actualiser", // lang: fr-ok
  "partsA.githubRepo.search": "Rechercher des dépôts", // lang: fr-ok
  "partsA.githubRepo.matches": "Résultats", // lang: fr-ok
  "partsA.githubRepo.private": "privé", // lang: fr-ok
  "partsA.githubRepo.public": "public", // lang: fr-ok
  "partsA.githubRepo.noMatch": "Aucun dépôt ne correspond.", // lang: fr-ok
  "partsA.githubRepo.typeInstead": "Le saisir plutôt", // lang: fr-ok
  "partsA.githubRepo.typeUrl": "Saisir une URL (GitLab, Azure DevOps…)", // lang: fr-ok
  "partsA.githubRepo.anotherAccount": "Installer sur un autre compte", // lang: fr-ok
  "partsA.glossary.agent.term": "Agent", // lang: fr-ok
  "partsA.glossary.agent.definition":
    "fait le travail d'une étape de workflow : des instructions, un modèle, les compétences qu'il porte et les outils qu'il peut appeler. Un agent interne tourne dans Tranibor, sous un budget ; un agent externe est un client IA enregistré ici, dont les appels portent son nom et ses limites.", // lang: fr-ok
  "partsA.glossary.skill.term": "Compétence", // lang: fr-ok
  "partsA.glossary.skill.definition":
    "un savoir-faire que porte un agent — un SKILL.md et ses fichiers. Une compétence n'accorde aucun droit.", // lang: fr-ok
  "partsA.glossary.connector.term": "Connecteur", // lang: fr-ok
  "partsA.glossary.connector.definition":
    "une instance installée d'un système que Tranibor atteint VERS L'EXTÉRIEUR : un annuaire, une flotte d'appareils, un serveur MCP. Chaque opération est autorisée, soumise à approbation ou interdite. Un catalogue liste ce que la plateforme propose (serveurs MCP, types de connecteurs) ; en installer un depuis ce catalogue crée un connecteur. Les outils de livraison d'un projet — tracker, dépôt, CI, déploiement — se règlent dans les paramètres du projet.", // lang: fr-ok
  "partsA.glossary.client.term": "Client", // lang: fr-ok
  "partsA.glossary.client.definition":
    "un assistant IA qui entre DANS Tranibor par sa porte MCP — Claude Code, Cursor, ChatGPT — avec le jeton d'accès de son humain : ses droits, jamais plus, moins une fois enregistré comme agent externe. Il ne décide jamais.", // lang: fr-ok
  "partsA.glossary.summary":
    "Comment s'articulent agents, compétences, connecteurs et clients", // lang: fr-ok
  "partsA.glossary.flow": "Le parcours d'une demande", // lang: fr-ok
  "partsA.glossary.step1": "Un client ou un tracker ouvre un dossier", // lang: fr-ok
  "partsA.glossary.step2": "Son workflow confie chaque étape à un agent", // lang: fr-ok
  "partsA.glossary.step3": "L'agent appelle des connecteurs selon la politique", // lang: fr-ok
  "partsA.glossary.step4": "Une personne approuve ce que la politique demande", // lang: fr-ok
  "partsA.glossary.supplier":
    "L'agent d'un fournisseur que vous appelez par MCP est un connecteur (un serveur MCP), pas un agent de votre registre.", // lang: fr-ok
  "partsA.gates.title": "Garde-fous", // lang: fr-ok
  "partsA.gates.summary": "{count} évalués · {refused} refusés", // lang: fr-ok
  "partsA.gates.empty":
    "Aucun garde-fou évalué sur cette exécution (la transition n'en déclare aucun, ou l'étape ne s'est pas terminée).", // lang: fr-ok
  "partsA.gates.pending": "En attente", // lang: fr-ok
  "partsA.gates.passed": "Réussi", // lang: fr-ok
  "partsA.gates.refused": "Refusé", // lang: fr-ok
  "partsA.imported.title":
    "Importé d'un historique de démonstration : aucun agent ne l'a exécuté et rien ne l'a mesuré ; son coût ne compte dans aucun budget ni aucune métrique d'agent.", // lang: fr-ok
  "partsA.imported.label": "Importé", // lang: fr-ok
  "partsA.levelBadge.rank": "{label}, {position} sur {total}", // lang: fr-ok
  "partsA.liveLog.filterLabel": "Filtrer le journal", // lang: fr-ok
  "partsA.liveLog.filterPlaceholder": "Filtrer (permission, dod, result…)", // lang: fr-ok
  "partsA.liveLog.events.one": "{count} événement", // lang: fr-ok
  "partsA.liveLog.events.many": "{count} événements", // lang: fr-ok
  "partsA.liveLog.time": "Heure", // lang: fr-ok
  "partsA.liveLog.event": "Événement", // lang: fr-ok
  "partsA.liveLog.detail": "Détail", // lang: fr-ok
  "partsA.liveLog.denied": "Refusé", // lang: fr-ok
  "partsA.liveLog.allowed": "Autorisé", // lang: fr-ok
  "partsA.liveLog.refused": "Refusé", // lang: fr-ok
  "partsA.liveLog.thinking": "(réflexion) {text}", // lang: fr-ok
  "partsA.liveLog.plan": "Plan · {done} sur {total} faites", // lang: fr-ok
  "partsA.knowledgeAccess.saved": "Accès enregistré", // lang: fr-ok
  "partsA.knowledgeAccess.title": "Accès", // lang: fr-ok
  "partsA.knowledge.open": "Ouverte", // lang: fr-ok
  "partsA.knowledge.restricted": "Restreinte", // lang: fr-ok
  "partsA.knowledgeAccess.whoReads": "Qui la lit :", // lang: fr-ok
  "partsA.knowledgeAccess.you": "vous : {role}", // lang: fr-ok
  "partsA.knowledgeAccess.ownedBy":
    "Cette base appartient au projet {project}, dont les propriétaires sont propriétaires de cette base.", // lang: fr-ok
  "partsA.knowledgeAccess.restrictedLabel":
    "Restreinte : seules les personnes ayant un rôle ci-dessous la lisent, et une exécution ne la reçoit que pour un dossier lancé par l'une d'elles", // lang: fr-ok
  "partsA.knowledgeAccess.cannotWiden":
    "Seul un administrateur de l'organisation, ou un propriétaire du projet auquel appartient cette base, change à qui elle est servie ou la restreint.", // lang: fr-ok
  "partsA.knowledgeAccess.noGrants":
    "Aucun droit accordé pour l'instant : la portée ci-dessus décide qui la lit, et ses propriétaires l'alimentent.", // lang: fr-ok
  "partsA.knowledgeAccess.who": "Qui", // lang: fr-ok
  "partsA.knowledgeAccess.role": "Rôle", // lang: fr-ok
  "partsA.knowledgeAccess.pending": "en attente de connexion", // lang: fr-ok
  "partsA.knowledgeAccess.roleOf": "Rôle de {name}", // lang: fr-ok
  "partsA.knowledgeAccess.removeNamed": "Retirer {name}", // lang: fr-ok
  "partsA.knowledgeAccess.remove": "Retirer", // lang: fr-ok
  "partsA.knowledgeAccess.grantTo": "Accorder à", // lang: fr-ok
  "partsA.knowledgeAccess.kind.user": "un membre", // lang: fr-ok
  "partsA.knowledgeAccess.kind.email": "un e-mail", // lang: fr-ok
  "partsA.knowledgeAccess.kind.group": "un groupe", // lang: fr-ok
  "partsA.knowledgeAccess.kind.project": "un projet", // lang: fr-ok
  "partsA.knowledgeAccess.member": "Membre", // lang: fr-ok
  "partsA.knowledgeAccess.chooseMember": "Choisir un membre", // lang: fr-ok
  "partsA.knowledgeAccess.project": "Projet", // lang: fr-ok
  "partsA.knowledgeAccess.chooseProject": "Choisir un projet", // lang: fr-ok
  "partsA.knowledgeAccess.email": "Adresse e-mail", // lang: fr-ok
  "partsA.knowledgeAccess.group": "Groupe", // lang: fr-ok
  "partsA.knowledgeAccess.chooseGroup": "Choisir un groupe", // lang: fr-ok
  "partsA.knowledgeAccess.save": "Enregistrer les accès", // lang: fr-ok
  "partsA.knowledgeAccess.projectGrant":
    "Un droit accordé à un projet couvre les membres propres à ce projet, pas toute personne ayant un rôle dans l'organisation. Un e-mail sans membre attend cette personne.", // lang: fr-ok
  "partsA.knowledgeAccess.ownersOnly":
    "Les titulaires d'un rôle sont montrés aux propriétaires de cette base.", // lang: fr-ok
  "partsA.knowledgeBase.loadingIndex": "Chargement de l'index…", // lang: fr-ok
  "partsA.knowledgeBase.filter.all": "Tous", // lang: fr-ok
  "partsA.knowledgeBase.filter.ready": "Prêts", // lang: fr-ok
  "partsA.knowledgeBase.filter.working": "En conversion", // lang: fr-ok
  "partsA.knowledgeBase.filter.failed": "En échec", // lang: fr-ok
  "partsA.knowledgeBase.uploaded": "{filename} : {status}", // lang: fr-ok
  "partsA.knowledgeBase.uploadFailed": "{name} : {reason}", // lang: fr-ok
  "partsA.knowledgeBase.reading": "Lecture de la base de connaissances…", // lang: fr-ok
  "partsA.knowledgeBase.principlesSkill": "Compétence de principes", // lang: fr-ok
  "partsA.knowledgeBase.review": "Relire", // lang: fr-ok
  "partsA.knowledgeBase.principlesHelp":
    "Une compétence de principes courts distillés des documents, chacun citant sa source, que les agents peuvent charger.", // lang: fr-ok
  "partsA.knowledge.distill": "Distiller", // lang: fr-ok
  "partsA.knowledgeBase.documents": "Documents", // lang: fr-ok
  "partsA.knowledgeBase.downloadTitle":
    "La base en paquet Open Knowledge Format : un fichier markdown par document, avec son en-tête", // lang: fr-ok
  "partsA.knowledgeBase.download": "Télécharger (OKF)", // lang: fr-ok
  "partsA.knowledgeBase.upload": "Téléverser des documents", // lang: fr-ok
  "partsA.knowledgeBase.toUpload": "Documents à téléverser", // lang: fr-ok
  "partsA.knowledgeBase.formats":
    "Office, PDF, HTML, markdown ou texte, convertis en arrière-plan ; les pages scannées d'un PDF sont lues une fois l'OCR activé pour la base.", // lang: fr-ok
  "partsA.knowledgeBase.readOnly":
    "Vous pouvez lire cette base de connaissances, mais pas la modifier.", // lang: fr-ok
  "partsA.knowledgeBase.noDocument": "Aucun document pour l'instant", // lang: fr-ok
  "partsA.knowledgeBase.uploadOrAdd":
    "Téléversez des fichiers ci-dessus, ou ajoutez une source dans l'onglet Sources.", // lang: fr-ok
  "partsA.knowledgeBase.nobodyAdded": "Personne n'a encore ajouté de document.", // lang: fr-ok
  "partsA.knowledgeBase.searchByName": "Rechercher des documents par nom", // lang: fr-ok
  "partsA.knowledgeBase.searchPlaceholder": "Titre ou nom de fichier", // lang: fr-ok
  "partsA.knowledgeBase.filterByStatus": "Filtrer les documents par statut", // lang: fr-ok
  "partsA.knowledgeBase.readingDocuments": "Lecture des documents…", // lang: fr-ok
  "partsA.knowledgeBase.noMatch": "Aucun document ne correspond à « {search} »", // lang: fr-ok
  "partsA.knowledgeBase.noneInState": "Aucun document dans cet état", // lang: fr-ok
  "partsA.knowledgeBase.document": "Document", // lang: fr-ok
  "partsA.knowledgeBase.status": "Statut", // lang: fr-ok
  "partsA.knowledgeBase.uploadedAt": "Téléversé", // lang: fr-ok
  "partsA.knowledgeBase.atSource": "à la source", // lang: fr-ok
  "partsA.knowledge.cut": "Coupé : {reason}", // lang: fr-ok
  "partsA.knowledgeBase.convertAgain": "Convertir de nouveau", // lang: fr-ok
  "partsA.knowledgeBase.delete": "Supprimer", // lang: fr-ok
  "partsA.knowledgeBase.shown": "{count} affichés", // lang: fr-ok
  "partsA.knowledgeBase.ofTotal": "sur {total}", // lang: fr-ok
  "partsA.knowledgeBase.more": "Plus", // lang: fr-ok
  "partsA.knowledgeBase.close": "Fermer", // lang: fr-ok
  "partsA.knowledgeBase.readingDocument": "lecture…", // lang: fr-ok
  "partsA.knowledgeBase.notConverted": "non converti ({status})", // lang: fr-ok
  "partsA.knowledgeBase.sections": "Sections de {name}", // lang: fr-ok
  "partsA.knowledgeBase.tab.overview": "Vue d'ensemble", // lang: fr-ok
  "partsA.knowledgeBase.tab.documents": "Documents", // lang: fr-ok
  "partsA.knowledgeBase.tab.sources": "Sources", // lang: fr-ok
  "partsA.knowledgeBase.tab.quality": "Qualité", // lang: fr-ok
  "partsA.knowledgeBase.tab.index": "Index", // lang: fr-ok
  "partsA.knowledgeBase.tab.access": "Accès", // lang: fr-ok
  "partsA.knowledgeProperties.edit": "Modifier les détails", // lang: fr-ok
  "partsA.knowledgeProperties.name": "Nom", // lang: fr-ok
  "partsA.knowledgeProperties.slugHint": "Son adresse, {slug}, ne change pas.", // lang: fr-ok
  "partsA.knowledgeProperties.description": "Description", // lang: fr-ok
  "partsA.knowledgeProperties.descriptionHint": "Ce que contient la base et quand s'en servir, en une phrase ou deux. Laissez vide pour aucune.", // lang: fr-ok
  "partsA.knowledgeProperties.save": "Enregistrer", // lang: fr-ok
  "partsA.knowledgeProperties.cancel": "Annuler", // lang: fr-ok
  "partsA.knowledgeProperties.noDescription": "Aucune description.", // lang: fr-ok
  "partsA.knowledgeDistill.notPriced": "non tarifé", // lang: fr-ok
  "partsA.knowledgeDistill.stop": "Arrêter", // lang: fr-ok
  "partsA.knowledgeDistill.relaunch": "Relancer", // lang: fr-ok
  "partsA.knowledgeDistill.run": "Exécution de la distillation", // lang: fr-ok
  "partsA.knowledgeDistill.startedBy": "lancée par {who}", // lang: fr-ok
  "partsA.knowledgeDistill.stoppedBy": "arrêtée par {who}", // lang: fr-ok
  "partsA.knowledgeDistill.estimate": "Estimation de la distillation", // lang: fr-ok
  "partsA.knowledgeDistill.reads": "Lecture", // lang: fr-ok
  "partsA.knowledgeDistill.readsValue":
    "{characters} caractères (≈ {tokens} jetons)", // lang: fr-ok
  "partsA.knowledgeDistill.partsAndCalls": "Parties et appels", // lang: fr-ok
  "partsA.knowledgeDistill.parts.one": "{count} partie", // lang: fr-ok
  "partsA.knowledgeDistill.parts.many": "{count} parties", // lang: fr-ok
  "partsA.knowledgeDistill.calls.one": "{count} appel au modèle", // lang: fr-ok
  "partsA.knowledgeDistill.calls.many": "{count} appels au modèle", // lang: fr-ok
  "partsA.knowledgeDistill.model": "Modèle", // lang: fr-ok
  "partsA.knowledgeDistill.cost": "Coût estimé", // lang: fr-ok
  "partsA.knowledgeDistill.stopsAboveCap":
    "L'exécution s'arrête, et ne publie rien, si elle devait dépenser plus de {amount}.", // lang: fr-ok
  "partsA.knowledgeDistill.stopsAboveBudget":
    "L'exécution s'arrête, et ne publie rien, si elle devait dépasser le budget de la plateforme de {amount}.", // lang: fr-ok
  "partsA.knowledgeDistill.leaveOut": "Exclure", // lang: fr-ok
  "partsA.knowledgeDistill.characters": "{count} caractères", // lang: fr-ok
  "partsA.knowledgeDistill.start": "Lancer la distillation", // lang: fr-ok
  "partsA.knowledgeIndex.title": "Index", // lang: fr-ok
  "partsA.knowledgeIndex.reindex": "Réindexer", // lang: fr-ok
  "partsA.knowledgeIndex.state":
    "{documents} document(s) en {chunks} fragments · {mode}", // lang: fr-ok
  "partsA.knowledgeIndex.notIndexed": "Non indexée", // lang: fr-ok
  "partsA.knowledgeIndex.searchLabel":
    "Rechercher dans la base de connaissances", // lang: fr-ok
  "partsA.knowledgeIndex.searchPlaceholder":
    "quelle version de TLS est exigée en transit ?", // lang: fr-ok
  "partsA.knowledgeIndex.search": "Rechercher", // lang: fr-ok
  "partsA.knowledgeIndex.nothing": "Aucun résultat", // lang: fr-ok
  "partsA.knowledgeIndex.top": "début du document", // lang: fr-ok
  "partsA.knowledgeIndex.draft": "brouillon", // lang: fr-ok
  "partsA.knowledgeIndex.stale": "périmé", // lang: fr-ok
  "partsA.knowledgeIndex.evalSet": "Jeu d'évaluation", // lang: fr-ok
  "partsA.knowledgeIndex.recall": "rappel@{k} :", // lang: fr-ok
  "partsA.knowledgeIndex.firstHit": "premier résultat juste :", // lang: fr-ok
  "partsA.knowledgeIndex.rightSection": "bonne section :", // lang: fr-ok
  "partsA.knowledgeIndex.expected": "— attendu {documents}", // lang: fr-ok
  "partsA.knowledgeIndex.found": "trouvée", // lang: fr-ok
  "partsA.knowledgeIndex.notFound": "non trouvée", // lang: fr-ok
  "partsA.knowledgeIndex.got": " ; obtenu {documents}", // lang: fr-ok
  "partsA.knowledgeIndex.gotNothing": "rien", // lang: fr-ok
  "partsA.knowledgeIndex.help":
    "Une question par ligne : question | document attendu, un autre | section > sous-section facultative", // lang: fr-ok
  "partsA.knowledgeIndex.save": "Enregistrer", // lang: fr-ok
  "partsA.knowledgeIndex.measure": "Mesurer le rappel", // lang: fr-ok
  "partsA.knowledgeOverview.status": "Statut", // lang: fr-ok
  "partsA.knowledgeOverview.documentsReady": "Documents prêts", // lang: fr-ok
  "partsA.knowledgeOverview.usedBy": "Qui l'utilise", // lang: fr-ok
  "partsA.knowledgeOverview.agents": "Agents qui la lisent", // lang: fr-ok
  "partsA.knowledgeOverview.notReported": "Non indiqué par ce serveur.", // lang: fr-ok
  "partsA.knowledgeOverview.noAgent": "Aucun agent ne la lit encore", // lang: fr-ok
  "partsA.knowledgeOverview.nameIt":
    "Citez-la dans les connaissances d'un agent pour l'utiliser :", // lang: fr-ok
  "partsA.knowledgeOverview.openAgents": "ouvrir les agents", // lang: fr-ok
  "partsA.knowledgeOverview.servedOnlyVia":
    "Une exécution ne reçoit cette base que si son agent la cite. Une conversation directe avec un agent, non.", // lang: fr-ok
  "partsA.knowledgeOverview.servedRuns":
    "Exécutions auxquelles elle peut être servie", // lang: fr-ok
  "partsA.knowledgeOverview.readers": "Personnes qui la lisent", // lang: fr-ok
  "partsA.knowledgeOverview.howRunsRead": "Comment les exécutions la lisent", // lang: fr-ok
  "partsA.knowledgeOverview.servingMode": "Mode de service", // lang: fr-ok
  "partsA.knowledgeOverview.servingModeLabel": "mode de service", // lang: fr-ok
  "partsA.knowledgeOverview.current": "actuel", // lang: fr-ok
  "partsA.knowledgeOverview.index": "Index : {line}", // lang: fr-ok
  "partsA.knowledgeRefresh.legend": "Actualisation", // lang: fr-ok
  "partsA.knowledgeRefresh.sync": "Synchronisation", // lang: fr-ok
  "partsA.knowledgeRefresh.modeLabel": "mode d'actualisation", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.hours": "toutes les N heures", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.minutes": "toutes les N minutes", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.daily": "tous les jours", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.weekdays": "chaque jour ouvré (lun.–ven.)", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.weekly": "certains jours de la semaine", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.monthly": "une fois par mois", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.cron": "expression cron personnalisée", // lang: fr-ok
  "partsA.knowledgeRefresh.mode.manual": "manuellement uniquement", // lang: fr-ok
  "partsA.knowledgeRefresh.minutes": "Minutes (au moins 5)", // lang: fr-ok
  "partsA.knowledgeRefresh.minutesLabel": "intervalle en minutes", // lang: fr-ok
  "partsA.knowledgeRefresh.hours": "Heures", // lang: fr-ok
  "partsA.knowledgeRefresh.hoursLabel": "intervalle en heures", // lang: fr-ok
  "partsA.knowledgeRefresh.oncePerDay": "24 (une fois par jour)", // lang: fr-ok
  "partsA.knowledgeRefresh.oncePerWeek": "168 (une fois par semaine)", // lang: fr-ok
  "partsA.knowledgeRefresh.dayOfMonth": "Jour du mois", // lang: fr-ok
  "partsA.knowledgeRefresh.dayOfMonthLabel": "jour du mois", // lang: fr-ok
  "partsA.knowledgeRefresh.at": "À", // lang: fr-ok
  "partsA.knowledgeRefresh.timeOfDay": "heure de la journée", // lang: fr-ok
  "partsA.knowledgeRefresh.cron":
    "Cron (minute heure jour mois jour de la semaine)", // lang: fr-ok
  "partsA.knowledgeRefresh.cronLabel": "expression cron", // lang: fr-ok
  "partsA.knowledgeRefresh.timeZone": "Fuseau horaire", // lang: fr-ok
  "partsA.knowledgeRefresh.timeZoneLabel": "fuseau horaire", // lang: fr-ok
  "partsA.knowledgeRefresh.days": "jours de la semaine", // lang: fr-ok
  "partsA.knowledgeRefresh.syncs": "Synchronise {when}", // lang: fr-ok
  "partsA.knowledgeRefresh.zoneTime": "heure de {zone}", // lang: fr-ok
  "partsA.knowledgeRefresh.pickDay":
    "Choisissez au moins un jour (lundi sinon).", // lang: fr-ok
  "partsA.knowledgeSources.kind.sharepoint": "SharePoint / OneDrive", // lang: fr-ok
  "partsA.knowledgeSources.kind.confluence":
    "espace ou arborescence de pages Confluence", // lang: fr-ok
  "partsA.knowledgeSources.kind.web": "site web", // lang: fr-ok
  "partsA.knowledgeSources.kind.git": "dépôt git", // lang: fr-ok
  "partsA.knowledgeSources.kind.mcp": "ressources d'un serveur MCP", // lang: fr-ok
  "partsA.knowledgeSources.option.web": "site web (https, même hôte)", // lang: fr-ok
  "partsA.knowledgeSources.option.git": "dépôt git (https)", // lang: fr-ok
  "partsA.knowledgeSources.option.mcp":
    "ressources d'un serveur MCP (une plateforme de données, un catalogue…)", // lang: fr-ok
  "partsA.knowledgeSources.githubApp":
    "via la GitHub App de la plateforme : dépôts privés compris", // lang: fr-ok
  "partsA.knowledgeSources.publicWeb": "le web public", // lang: fr-ok
  "partsA.knowledgeSources.publicRepository": "un dépôt public", // lang: fr-ok
  "partsA.knowledgeSources.noConnector": "aucun connecteur : {what}", // lang: fr-ok
  "partsA.knowledgeSources.viaConnector": "via le connecteur", // lang: fr-ok
  "partsA.knowledgeSources.connectorUnreadable":
    "Seuls les membres de l'organisation ayant accès à ses connecteurs peuvent l'ouvrir", // lang: fr-ok
  "partsA.knowledgeSources.noLongerDeclared": "(n'est plus déclaré)", // lang: fr-ok
  "partsA.knowledgeSources.title": "Sources", // lang: fr-ok
  "partsA.knowledgeSources.syncAll": "Tout synchroniser maintenant", // lang: fr-ok
  "partsA.knowledgeSources.addSource": "Ajouter une source", // lang: fr-ok
  "partsA.knowledgeSources.none":
    "Aucune source : les documents viennent uniquement des téléversements.", // lang: fr-ok
  "partsA.knowledgeSources.synced": "Synchronisée {when}", // lang: fr-ok
  "partsA.knowledgeSources.notSynced": "Pas encore synchronisée", // lang: fr-ok
  "partsA.knowledgeSources.documents": "{count} document(s)", // lang: fr-ok
  "partsA.knowledgeSources.syncNow": "Synchroniser", // lang: fr-ok
  "partsA.knowledgeSources.editRefresh": "Modifier l'actualisation", // lang: fr-ok
  "partsA.knowledgeSources.removeNamed": "Retirer {name}", // lang: fr-ok
  "partsA.knowledgeSources.remove": "Retirer", // lang: fr-ok
  "partsA.knowledgeSources.applyAll": "appliquer à toutes les sources", // lang: fr-ok
  "partsA.knowledgeSources.saveRefresh": "Enregistrer l'actualisation", // lang: fr-ok
  "partsA.knowledgeSources.gesture": "Ajouter la source {kind} {name}", // lang: fr-ok
  "partsA.knowledgeSources.reason": "la source de connaissances {kind} {name}", // lang: fr-ok
  "partsA.knowledgeSources.kindLabel": "Type", // lang: fr-ok
  "partsA.knowledgeSources.sourceKind": "type de source", // lang: fr-ok
  "partsA.knowledgeSources.noConnectorYet": "aucun connecteur pour l'instant", // lang: fr-ok
  "partsA.knowledgeSources.setUpConnector": "Configurer le connecteur", // lang: fr-ok
  "partsA.knowledgeSources.name": "Nom", // lang: fr-ok
  "partsA.knowledgeSources.sourceName": "nom de la source", // lang: fr-ok
  "partsA.knowledgeSources.connector": "Connecteur", // lang: fr-ok
  "partsA.knowledgeSources.connectorOf": "connecteur {kind}", // lang: fr-ok
  "partsA.knowledgeSources.connectorPick": "connecteur {kind}…", // lang: fr-ok
  "partsA.knowledgeSources.noKindConnector":
    "Cette organisation n'a pas encore de connecteur {what} : ce type ne peut pas se synchroniser tant qu'un administrateur n'a pas", // lang: fr-ok
  "partsA.knowledgeSources.declareA": "déclaré un connecteur {what}", // lang: fr-ok
  "partsA.knowledgeSources.declareAn": "déclaré un connecteur {what}", // lang: fr-ok
  "partsA.knowledgeSources.site": "id du site ou du drive", // lang: fr-ok
  "partsA.knowledgeSources.sitePlaceholder": "id du site, ou id du drive (b!…)", // lang: fr-ok
  "partsA.knowledgeSources.folder": "dossier", // lang: fr-ok
  "partsA.knowledgeSources.folderPlaceholder": "dossier (facultatif)", // lang: fr-ok
  "partsA.knowledgeSources.excludedPathsLabel": "chemins exclus", // lang: fr-ok
  "partsA.knowledgeSources.excludedPlaceholder":
    "chemins exclus : /Archive/*, /*DO NOT USE*", // lang: fr-ok
  "partsA.knowledgeSources.sharepointHelp":
    "SharePoint lit les sites accordés à son application ({scope}), ou ce que le compte de service de son connecteur peut lire.", // lang: fr-ok
  "partsA.knowledgeSources.uriPrefix": "Préfixe d'URI (facultatif)", // lang: fr-ok
  "partsA.knowledgeSources.uriPrefixLabel": "préfixe d'uri", // lang: fr-ok
  "partsA.knowledgeSources.mediaTypes": "Types de média (facultatif)", // lang: fr-ok
  "partsA.knowledgeSources.mediaTypesLabel": "types de média", // lang: fr-ok
  "partsA.knowledgeSources.mcpHelp":
    "Lit les ressources que liste le serveur, avec l'identifiant propre du connecteur : tout ce qu'il peut lire sous le préfixe devient lisible par toute personne à qui cette base est ouverte. Une ressource que le serveur ne liste plus quitte la base à la synchronisation suivante.", // lang: fr-ok
  "partsA.knowledgeSources.spaceKey": "clé de l'espace", // lang: fr-ok
  "partsA.knowledgeSources.spaceKeyPlaceholder": "clé de l'espace (ENG)", // lang: fr-ok
  "partsA.knowledgeSources.pageIds": "ids de page", // lang: fr-ok
  "partsA.knowledgeSources.pageIdsPlaceholder":
    "ids ou URL de pages, séparés par des virgules (facultatif, 50 au plus)", // lang: fr-ok
  "partsA.knowledgeSources.subPages": "et ses sous-pages", // lang: fr-ok
  "partsA.knowledgeSources.attachments":
    "inclure les pièces jointes (pdf, docx, pptx, xlsx, md, txt)", // lang: fr-ok
  "partsA.knowledgeSources.confluenceHelp":
    "Une source Confluence reflète tout ce que le compte du connecteur peut lire dans l'espace : tout devient lisible par toute personne à qui cette base est ouverte. L'id de page est le nombre dans l'URL de la page ({path}).", // lang: fr-ok
  "partsA.knowledgeSources.startAddress": "Adresse de départ", // lang: fr-ok
  "partsA.knowledgeSources.repositoryAddress": "Adresse du dépôt", // lang: fr-ok
  "partsA.knowledgeSources.url": "adresse", // lang: fr-ok
  "partsA.knowledgeSources.pageOnly":
    "Cette page uniquement (aucun lien suivi)", // lang: fr-ok
  "partsA.knowledgeSources.depth": "Profondeur des liens (0–5)", // lang: fr-ok
  "partsA.knowledgeSources.depthLabel": "profondeur d'exploration", // lang: fr-ok
  "partsA.knowledgeSources.maxPages": "Pages au plus (1–500)", // lang: fr-ok
  "partsA.knowledgeSources.maxPagesLabel": "pages au maximum", // lang: fr-ok
  "partsA.knowledgeSources.linkedDocuments":
    "Inclure les documents liés (PDF, Word, PowerPoint, Excel)", // lang: fr-ok
  "partsA.knowledgeSources.excludedPaths": "Chemins exclus", // lang: fr-ok
  "partsA.knowledgeSources.advanced":
    "Avancé : authentification et en-têtes HTTP", // lang: fr-ok
  "partsA.knowledgeSources.signedInThrough": "connecté via {connector}", // lang: fr-ok
  "partsA.knowledgeSources.anonymous": "anonyme", // lang: fr-ok
  "partsA.knowledgeSources.ref": "référence", // lang: fr-ok
  "partsA.knowledgeSources.refPlaceholder": "branche ou commit", // lang: fr-ok
  "partsA.knowledgeSources.paths": "chemins", // lang: fr-ok
  "partsA.knowledgeSources.gitConnector": "connecteur git", // lang: fr-ok
  "partsA.knowledgeSources.publicNoConnector": "dépôt public (sans connecteur)", // lang: fr-ok
  "partsA.knowledgeSources.declareFirst":
    "Déclarez d'abord un connecteur de ce type", // lang: fr-ok
  "partsA.knowledgeSources.add": "Ajouter la source", // lang: fr-ok
  "partsA.knowledgeSources.authentication": "Authentification", // lang: fr-ok
  "partsA.knowledgeSources.webConnector": "connecteur web", // lang: fr-ok
  "partsA.knowledgeSources.anonymousPublic": "anonyme (site public)", // lang: fr-ok
  "partsA.knowledgeSources.setUpLogin": "Configurer un connecteur de connexion", // lang: fr-ok
  "partsA.knowledgeSources.loginHelp":
    "Un site derrière une connexion se lit avec un {bearer}, en {basic} ou avec un {header} (une clé d'API, un cookie de session). Un administrateur de l'organisation le déclare une fois comme connecteur {type}, où c'est un secret attaché à l'hôte du site : il n'est jamais envoyé ailleurs.", // lang: fr-ok
  "partsA.knowledgeSources.bearerToken": "jeton bearer", // lang: fr-ok
  "partsA.knowledgeSources.namedHeader": "en-tête nommé", // lang: fr-ok
  "partsA.knowledgeSources.declareLogin": "déclarer un connecteur de connexion", // lang: fr-ok
  "partsA.knowledgeSources.headers":
    "En-têtes HTTP supplémentaires, un par ligne", // lang: fr-ok
  "partsA.knowledgeSources.headersLabel": "en-têtes http", // lang: fr-ok
  "partsA.knowledgeSources.secretHeader":
    "{names} ressemble à un identifiant secret : il serait stocké en clair, l'API le refuse donc ici. Placez-le dans un connecteur de connexion.", // lang: fr-ok
  "partsA.knowledgeExternal.title": "Index externe", // lang: fr-ok
  "partsA.knowledgeExternal.intro":
    "Cette base est une fenêtre sur un index que votre organisation exploite. La plateforme n'en détient aucun document et n'écrit jamais dans l'index ; l'index décide, document par document, ce que chacun voit.", // lang: fr-ok
  "partsA.knowledgeExternal.noControls":
    "Il n'y a rien à téléverser, synchroniser, réindexer, distiller ou évaluer ici : l'index est alimenté ailleurs.", // lang: fr-ok
  "partsA.knowledgeExternal.whereTitle": "Ce qu'elle vise", // lang: fr-ok
  "partsA.knowledgeExternal.connector": "Connecteur", // lang: fr-ok
  "partsA.knowledgeExternal.project": "Projet dans l'index", // lang: fr-ok
  "partsA.knowledgeExternal.sources": "Sources", // lang: fr-ok
  "partsA.knowledgeExternal.containers": "Conteneurs", // lang: fr-ok
  "partsA.knowledgeExternal.everyone": "Principal « tout le monde »", // lang: fr-ok
  "partsA.knowledgeExternal.all": "tous", // lang: fr-ok
  "partsA.knowledgeExternal.none": "aucun", // lang: fr-ok
  "partsA.knowledgeExternal.statsTitle": "Ce que contient l'index", // lang: fr-ok
  "partsA.knowledgeExternal.documents": "Documents", // lang: fr-ok
  "partsA.knowledgeExternal.sections": "Sections", // lang: fr-ok
  "partsA.knowledgeExternal.restricted": "Documents restreints", // lang: fr-ok
  "partsA.knowledgeExternal.lastIngest": "Dernier chargement", // lang: fr-ok
  "partsA.knowledgeExternal.never": "jamais", // lang: fr-ok
  "partsA.knowledgeExternal.unknown": "non communiqué", // lang: fr-ok
  "partsA.knowledgeExternal.error":
    "L'index n'a pas répondu comme il le devrait : {error}", // lang: fr-ok
  "partsA.knowledgeExternal.editTitle": "Modifier ce qu'elle vise", // lang: fr-ok
  "partsA.knowledgeExternal.save": "Enregistrer", // lang: fr-ok
  "partsA.knowledgeExternal.saved": "Enregistré.", // lang: fr-ok
  "partsA.knowledgeExternal.readOnly":
    "Seule une personne qui peut élargir la portée de la base peut changer ce qu'elle vise.", // lang: fr-ok
  "partsA.knowledgeExternal.badge": "Index externe", // lang: fr-ok
  "partsA.knowledgeExternal.connectorDeleted":
    "{name} (introuvable parmi les connecteurs)", // lang: fr-ok
  "partsA.knowledgeIndex.unavailable":
    "Résultat incomplet : l'index de {bases} n'a pas répondu, ses passages manquent. Cela ne prouve pas que la connaissance se tait. Réessayez plus tard.", // lang: fr-ok
  "partsA.knowledgeIndex.lexicalOnly":
    "Classé par les mots seuls : le classement sémantique n'était pas disponible pour cette recherche (la question n'a pas pu être vectorisée, ou la base attend une réindexation).", // lang: fr-ok
  "partsA.knowledgeIndex.embeddingRefused":
    "Le modèle d'embedding n'est pas autorisé pour cette base : aucun document ne peut être indexé et la base ne répondra rien : {reason}", // lang: fr-ok
  "partsA.knowledgeIndex.indexFailed":
    "{count} document(s) n'ont pas pu être indexés et ne sont pas consultables. Leur raison est dans la liste des documents ; une fois corrigée, réindexez la base.", // lang: fr-ok
  "partsA.knowledgeIndex.noPassages":
    "Cette base ne contient aucun passage : rien ne peut y être trouvé, le rappel ci-dessous ne mesure donc pas sa qualité.", // lang: fr-ok
  "partsA.knowledgeIndex.toReindex":
    "À réindexer : les passages de cette base ont été vectorisés par un autre modèle que celui du déploiement, sa recherche les classe donc par leurs mots seuls. Réindexez-la pour les comparer de nouveau par le sens.", // lang: fr-ok
  "partsA.knowledgeIndex.atSource": "Ouvrir à la source", // lang: fr-ok
  "partsA.knowledgeIndex.sourceAddress": "Source : {url}", // lang: fr-ok
  "partsA.knowledgeIndex.language": "Langue de recherche", // lang: fr-ok
  "partsA.knowledgeIndex.languageHelp":
    "Une base intégrée trouve les autres formes d'un mot de sa langue. La changer réindexe les passages de la base en arrière-plan.", // lang: fr-ok
  "partsA.knowledgeIndex.languageSave": "Changer la langue", // lang: fr-ok
  "partsA.knowledgeIndex.languageReindex":
    "Réindexation en arrière-plan : les résultats peuvent changer un instant.", // lang: fr-ok
  "partsA.knowledgeOcr.title":
    "Lecture des pages scannées (OCR)", // lang: fr-ok
  "partsA.knowledgeOcr.help":
    "Une page de PDF sans couche de texte (un scan, une diapositive dont le texte a été vectorisé) est lue par un modèle, page par page, une fois l'OCR activé. Le texte lu est signalé comme tel dans le document et dans chaque citation. Désactivé par défaut.", // lang: fr-ok
  "partsA.knowledgeOcr.enabled":
    "Lire les pages sans texte des PDF de cette base", // lang: fr-ok
  "partsA.knowledgeOcr.model":
    "Modèle", // lang: fr-ok
  "partsA.knowledgeOcr.localHint":
    "Celui de la plateforme : tourne dans l'API, n'envoie rien nulle part, ne coûte rien.", // lang: fr-ok
  "partsA.knowledgeOcr.gatewayHint":
    "Un modèle de la passerelle : payant, il reçoit chaque page en image, sous la classe de données de la base. Au choix d'un administrateur.", // lang: fr-ok
  "partsA.knowledgeOcr.maxPages":
    "Pages lues par document, au plus", // lang: fr-ok
  "partsA.knowledgeOcr.maxUsd":
    "Budget par mois (dollars US)", // lang: fr-ok
  "partsA.knowledgeOcr.estimate":
    "Estimer", // lang: fr-ok
  "partsA.knowledgeOcr.save":
    "Enregistrer l'OCR", // lang: fr-ok
  "partsA.knowledgeOcr.estimated":
    "{pages} pages à lire dans {documents} documents avec {model} ({cached} déjà lues, {over} au-delà du plafond) : environ {cost}.", // lang: fr-ok
  "partsA.knowledgeOcr.saved":
    "Enregistré : les documents qui ont des pages à lire sont reconvertis en arrière-plan.", // lang: fr-ok
  "partsA.knowledgeOcr.readBy":
    "Pages {pages} sur {total} lues par OCR ({model}), non tirées du fichier.", // lang: fr-ok
  "partsA.knowledgeOcr.unread":
    "Les pages {pages} n'ont pas de couche de texte et n'ont pas été lues : les avertissements disent pourquoi.", // lang: fr-ok
  "partsA.knowledgeOcr.readAgainWith":
    "Relire les pages avec", // lang: fr-ok
  "partsA.knowledgeOcr.baseModel":
    "Le modèle de la base", // lang: fr-ok
  "partsA.knowledgeOcr.readAgain":
    "Relire", // lang: fr-ok
  "partsA.picker.suggestions": "Suggestions", // lang: fr-ok
  "partsA.picker.loading": "Chargement…", // lang: fr-ok
  "partsA.picker.failed": "La liste n'a pas pu être lue.", // lang: fr-ok
  "partsA.picker.nothing": "Aucun résultat.", // lang: fr-ok
  "partsA.picker.more": "Il y a d'autres résultats : précisez la recherche.", // lang: fr-ok
  "partsA.picker.useTyped": "Utiliser « {text} »", // lang: fr-ok
  "partsA.picker.remove": "Retirer {name}", // lang: fr-ok
  "partsA.picker.unknownGroup":
    "Ce n'est pas un groupe de l'organisation. À garder seulement si votre fournisseur d'identité l'envoie.", // lang: fr-ok
  "partsA.picker.noGroup":
    "L'organisation n'a pas encore de groupe. Saisissez-en un que votre fournisseur d'identité envoie.", // lang: fr-ok
  "partsA.picker.unknownMember": "Pas un membre de l'organisation", // lang: fr-ok
  "partsA.picker.noProjectHasGroup":
    "Aucun projet n'a ce groupe : l'opération serait fermée à tous les projets.", // lang: fr-ok
  "partsA.picker.noProjectGroup":
    "Aucun projet n'a encore de groupe. Laissez vide pour ouvrir à tous les projets.", // lang: fr-ok
  "partsA.knowledgeHealth.title":
    "Santé", // lang: fr-ok
  "partsA.knowledgeHealth.intro":
    "Ce que la plateforme peut prouver sur cette base, lu dans ses documents et ses sources sans modèle. Il n'y a pas de note globale, à dessein ; les lignes sont groupées selon ce qu'elles demandent.", // lang: fr-ok
  "partsA.knowledgeHealth.more":
    "… et {count} de plus", // lang: fr-ok
  "partsA.knowledgeHealth.clean":
    "Rien à corriger parmi les {count} contrôles.", // lang: fr-ok
  "partsA.knowledgeHealth.cleanList":
    "Sans défaut : {lines}.", // lang: fr-ok
  "partsA.knowledgeHealth.level.blocking": "À corriger : non servi, ou plus suivi", // lang: fr-ok
  "partsA.knowledgeHealth.level.improve": "À améliorer", // lang: fr-ok
  "partsA.knowledgeHealth.level.info": "Pour information", // lang: fr-ok
  "partsA.knowledgeHealth.needsNewFile": "Ce fichier ne contient aucun texte à lire (un scan, ou un texte vectorisé), et l'OCR ne lit que les pages d'un PDF. Le convertir à nouveau n'y change rien : remplacez-le par une version dont le texte se sélectionne.", // lang: fr-ok
  "partsA.knowledgeHealth.goDocuments": "Les voir dans les documents", // lang: fr-ok
  "partsA.knowledgeHealth.goSources": "Aller aux sources", // lang: fr-ok
  "partsA.knowledgeHealth.line.index_failed": "Documents convertis mais refusés par l'index de recherche", // lang: fr-ok
  "partsA.knowledgeIndicators.label": "La base en quatre mesures", // lang: fr-ok
  "partsA.knowledgeIndicators.documents": "Documents prêts", // lang: fr-ok
  "partsA.knowledgeIndicators.failed": "{count} en échec", // lang: fr-ok
  "partsA.knowledgeIndicators.working": "{count} en cours de conversion", // lang: fr-ok
  "partsA.knowledgeIndicators.noFailure": "aucun échec", // lang: fr-ok
  "partsA.knowledgeIndicators.sources": "Sources synchronisées", // lang: fr-ok
  "partsA.knowledgeIndicators.noSource": "aucune source : documents téléversés", // lang: fr-ok
  "partsA.knowledgeIndicators.sourcesWrong": "{failing} en panne, {overdue} en retard", // lang: fr-ok
  "partsA.knowledgeIndicators.sourcesFine": "aucune erreur, aucun retard", // lang: fr-ok
  "partsA.knowledgeIndicators.search": "Qualité de recherche", // lang: fr-ok
  "partsA.knowledgeIndicators.conflicts": "Conflits", // lang: fr-ok
  "partsA.knowledgeIndicators.neverAudited": "jamais auditée", // lang: fr-ok
  "partsA.knowledgeIndicators.auditHelp": "Un audit compare les passages entre eux.", // lang: fr-ok
  "partsA.knowledgeIndicators.conflictsOpen": "en attente d'une personne", // lang: fr-ok
  "partsA.knowledgeHealth.eval":
    "Évaluation : {line}", // lang: fr-ok
  "partsA.knowledgeHealth.eval.none":
    "Pas de jeu d'évaluation : rien ne mesure si les questions trouvent leurs documents.", // lang: fr-ok
  "partsA.knowledgeHealth.eval.questions.one":
    "{count} question", // lang: fr-ok
  "partsA.knowledgeHealth.eval.questions.many":
    "{count} questions", // lang: fr-ok
  "partsA.knowledgeHealth.eval.measuredNothing":
    "{asked}, lancé la dernière fois sur un index vide : relancez-le.", // lang: fr-ok
  "partsA.knowledgeHealth.eval.neverRun":
    "{asked}, jamais lancé.", // lang: fr-ok
  "partsA.knowledgeHealth.eval.scores":
    "{asked} : rappel@5 {recall}, premier résultat {hit}.", // lang: fr-ok
  "partsA.knowledgeHealth.eval.outdated":
    "Les documents ont changé depuis : relancez-le.", // lang: fr-ok
  "partsA.knowledgeHealth.indexLabel":
    "indexer cette base", // lang: fr-ok
  "partsA.knowledgeHealth.index":
    "Indexer cette base pour son évaluation et son audit. Les exécutions reçoivent toujours ses fichiers ; chaque document est découpé et vectorisé, ce qui coûte un plongement par passage, à nouveau à chaque modification.", // lang: fr-ok
  "partsA.knowledgeHealth.line.failed":
    "Documents dont la conversion a échoué", // lang: fr-ok
  "partsA.knowledgeHealth.line.converting":
    "Documents pas encore convertis", // lang: fr-ok
  "partsA.knowledgeHealth.line.warnings":
    "Documents convertis avec une partie laissée de côté", // lang: fr-ok
  "partsA.knowledgeHealth.line.no_outline":
    "Documents sans titre de section", // lang: fr-ok
  "partsA.knowledgeHealth.line.deprecated":
    "Documents qui se déclarent obsolètes (ni servis ni cherchés)", // lang: fr-ok
  "partsA.knowledgeHealth.line.draft":
    "Documents qui se déclarent brouillons (toujours servis)", // lang: fr-ok
  "partsA.knowledgeHealth.line.stale":
    "Documents au-delà de leur `stale_after` et toujours servis", // lang: fr-ok
  "partsA.knowledgeHealth.line.near_duplicates":
    "Paires de documents quasi identiques (souvent deux versions d'un même document)", // lang: fr-ok
  "partsA.knowledgeHealth.line.unsigned":
    "Documents pas encore comparés aux autres (convertis avant ; réindexer ou reconvertir)", // lang: fr-ok
  "partsA.knowledgeHealth.line.sources_failing":
    "Sources dont la dernière synchronisation a échoué", // lang: fr-ok
  "partsA.knowledgeHealth.line.left_out":
    "Fichiers d'une source que la base n'a pas, ou dans une ancienne version", // lang: fr-ok
  "partsA.knowledgeHealth.line.sources_overdue":
    "Sources dont la prochaine synchronisation est en retard", // lang: fr-ok
  "partsA.knowledgeHealth.line.not_in_eval":
    "Documents prêts qu'aucune question du jeu d'évaluation n'attend", // lang: fr-ok
  "partsA.knowledgeHealth.line.conflicts_open":
    "Conflits ouverts entre passages (voir le registre des conflits)", // lang: fr-ok
  "partsA.knowledgeHealth.note.no_outline":
    "Lu en base comme une ligne qui commence par `#` ; un titre dans un bloc de code compte.", // lang: fr-ok
  "partsA.knowledgeHealth.note.near_duplicates":
    "Estimé à partir des signatures MinHash, signalé à partir d'une similarité de {threshold}.", // lang: fr-ok
  "partsA.knowledgeConflicts.title":
    "Conflits", // lang: fr-ok
  "partsA.knowledgeConflicts.intro":
    "Passages de cette base qu'un modèle a jugés incompatibles, chacun avec sa phrase exacte. Un conflit ne dit pas quel document a raison : corrigez la source, ou dites pourquoi les deux tiennent.", // lang: fr-ok
  "partsA.knowledgeConflicts.notIndexed":
    "Indexez cette base pour l'auditer.", // lang: fr-ok
  "partsA.knowledgeConflicts.never":
    "Jamais auditée.", // lang: fr-ok
  "partsA.knowledgeConflicts.running":
    "Audit en cours…", // lang: fr-ok
  "partsA.knowledgeConflicts.overBudget":
    "Arrêté à son budget : ", // lang: fr-ok
  "partsA.knowledgeConflicts.pairs.one":
    "{count} paire jugée", // lang: fr-ok
  "partsA.knowledgeConflicts.pairs.many":
    "{count} paires jugées", // lang: fr-ok
  "partsA.knowledgeConflicts.leftOut":
    " ({count} laissées de côté)", // lang: fr-ok
  "partsA.knowledgeConflicts.found.one":
    "{count} conflit", // lang: fr-ok
  "partsA.knowledgeConflicts.found.many":
    "{count} conflits", // lang: fr-ok
  "partsA.knowledgeConflicts.dropped.one":
    ", {count} verdict écarté", // lang: fr-ok
  "partsA.knowledgeConflicts.dropped.many":
    ", {count} verdicts écartés", // lang: fr-ok
  "partsA.knowledgeConflicts.leftBase":
    " (sorti de la base)", // lang: fr-ok
  "partsA.knowledgeConflicts.untitled":
    "Conflit", // lang: fr-ok
  "partsA.knowledgeConflicts.verdict.contradiction":
    "contradiction", // lang: fr-ok
  "partsA.knowledgeConflicts.verdict.outdated":
    "périmé", // lang: fr-ok
  "partsA.knowledgeConflicts.state.open":
    "ouvert", // lang: fr-ok
  "partsA.knowledgeConflicts.state.dismissed":
    "écarté", // lang: fr-ok
  "partsA.knowledgeConflicts.state.accepted":
    "accepté", // lang: fr-ok
  "partsA.knowledgeConflicts.state.resolved":
    "résolu", // lang: fr-ok
  "partsA.knowledgeConflicts.reasonLabel":
    "raison", // lang: fr-ok
  "partsA.knowledgeConflicts.reasonPlaceholder":
    "Pourquoi (obligatoire)", // lang: fr-ok
  "partsA.knowledgeConflicts.dismiss":
    "Pas un conflit", // lang: fr-ok
  "partsA.knowledgeConflicts.accept":
    "Les deux tiennent", // lang: fr-ok
  "partsA.knowledgeConflicts.refused":
    "Refusé", // lang: fr-ok
  "partsA.knowledgeConflicts.audit":
    "Auditer…", // lang: fr-ok
  "partsA.knowledgeConflicts.estimate":
    "{pairs} paires, {calls} nouveaux jugements", // lang: fr-ok
  "partsA.knowledgeConflicts.estimate.price":
    ", environ {price} $", // lang: fr-ok
  "partsA.knowledgeConflicts.estimate.unpriced":
    ", sans prix connu", // lang: fr-ok
  "partsA.knowledgeConflicts.estimate.leftOut":
    " ; {count} paires laissées de côté", // lang: fr-ok
  "partsA.knowledgeConflicts.start":
    "Lancer l'audit", // lang: fr-ok
  "partsA.knowledgeConflicts.afterSyncLabel":
    "auditer après chaque synchronisation", // lang: fr-ok
  "partsA.knowledgeConflicts.afterSync":
    "Auditer à nouveau après chaque synchronisation qui modifie la base (seules les paires modifiées sont jugées, sous le même budget).", // lang: fr-ok
  "partsA.knowledgeConflicts.counts":
    "{open} ouverts · {dismissed} écartés · {accepted} acceptés · {resolved} résolus", // lang: fr-ok
  "partsA.knowledgeConflicts.confirmed":
    " · {pct} % confirmés", // lang: fr-ok
};
