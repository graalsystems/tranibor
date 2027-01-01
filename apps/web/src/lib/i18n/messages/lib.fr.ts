// SPDX-License-Identifier: Apache-2.0
// The French sentences of the `lib/` helpers (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { lib as english } from "./lib.en";

export const lib: Record<keyof typeof english, string> = {
  "lib.format.andMore": "{names} et {n} de plus", // lang: fr-ok
  "lib.format.days": "{days} j {hours} h", // lang: fr-ok
  "lib.format.hours": "{hours} h {minutes} min", // lang: fr-ok
  "lib.format.minutes": "{minutes} min", // lang: fr-ok
  "lib.format.seconds": "{seconds} s", // lang: fr-ok
  "lib.activity.run": "Exécution {id}", // lang: fr-ok
  "lib.activity.turn": "Tour de conversation {id}", // lang: fr-ok
  "lib.activity.codeSession": "Session de code {id}", // lang: fr-ok
  "lib.activity.tokens": "{input} en entrée · {output} en sortie{cache}", // lang: fr-ok
  "lib.activity.cache": " · {read} lus en cache · {written} écrits en cache", // lang: fr-ok
  "lib.spend.fxNote":
    "Les montants sont des USD tels que mesurés, convertis en {currency} au taux déclaré par l'organisation (1 USD = {rate} {currency}{when}). Le registre et les budgets restent en USD.", // lang: fr-ok
  "lib.spend.fxSetOn": ", fixé le {date}", // lang: fr-ok
  "lib.memories.shared.label": "La mémoire partagée du projet", // lang: fr-ok
  "lib.memories.shared.hint":
    "Ce que sait le projet, lu et écrit par les exécutions qui l'utilisent.", // lang: fr-ok
  "lib.memories.own.label": "Sa propre mémoire dans le projet", // lang: fr-ok
  "lib.memories.own.hint":
    "Ce que cet agent a appris dans le projet : aucun autre agent ne la lit.", // lang: fr-ok
  "lib.memories.inOrganisation": "{name} (de l'organisation)", // lang: fr-ok
  "lib.memories.inProject": "{name} (du projet)", // lang: fr-ok
  "lib.memories.writesNothing": "n'écrit rien", // lang: fr-ok
  "lib.memories.proposesTo":
    "propose à {name}, ce qu'un administrateur accepte", // lang: fr-ok
  "lib.memories.writesShared": "écrit dans la mémoire partagée du projet", // lang: fr-ok
  "lib.memories.writesOwn": "écrit dans sa propre mémoire du projet", // lang: fr-ok
  "lib.memories.writesTo": "écrit dans {slug} du projet", // lang: fr-ok
  "lib.memories.none": "aucune · ne lit et n'écrit rien", // lang: fr-ok
  "lib.memories.countOrganisation.one": "{n} mémoire d'organisation", // lang: fr-ok
  "lib.memories.countOrganisation.many": "{n} mémoires d'organisation", // lang: fr-ok
  "lib.memories.countProject.one": "{n} mémoire de projet", // lang: fr-ok
  "lib.memories.countProject.many": "{n} mémoires de projet", // lang: fr-ok
  "lib.memories.reachProjects": "projets {projects}", // lang: fr-ok
  "lib.memories.noneYet": "aucun pour l'instant", // lang: fr-ok
  "lib.memories.reachAll": "tous les projets", // lang: fr-ok
  "lib.integrations.a2aEntry": "Une application ou un autre agent (A2A)", // lang: fr-ok
  "lib.integrations.client.other": "Autre client MCP", // lang: fr-ok
  "lib.integrations.client.rest": "API REST", // lang: fr-ok
  "lib.integrations.callsFrom.machine": "votre machine", // lang: fr-ok
  "lib.integrations.callsFrom.vendor": "le cloud de l'éditeur", // lang: fr-ok
  "lib.integrations.auth.mcpToken": "jeton MCP", // lang: fr-ok
  "lib.integrations.auth.fullAccess": "jeton d'accès complet", // lang: fr-ok
  "lib.integrations.status.ready": "prêt", // lang: fr-ok
  "lib.integrations.status.needsHttpsAndOAuth":
    "demande une adresse HTTPS publique et OAuth", // lang: fr-ok
  "lib.integrations.status.needsHttps": "demande une adresse HTTPS publique", // lang: fr-ok
  "lib.integrations.where.claudeCodeOAuth":
    "un terminal — puis /mcp dans Claude Code, choisissez tranibor puis Authenticate : votre navigateur vous connecte", // lang: fr-ok
  "lib.integrations.where.terminal": "un terminal", // lang: fr-ok
  "lib.integrations.where.cursor":
    "~/.cursor/mcp.json — puis exportez TRANIBOR_TOKEN dans votre shell", // lang: fr-ok
  "lib.integrations.where.vscode":
    ".vscode/mcp.json — VS Code demande le jeton une fois et le garde dans son coffre de secrets", // lang: fr-ok
  "lib.integrations.where.other": "les réglages MCP de votre client", // lang: fr-ok
  "lib.integrations.where.cli":
    "un terminal — la CLI demande un jeton d'accès complet, créé dans Mon compte (Créer un jeton d'API)", // lang: fr-ok
  "lib.integrations.where.rest":
    "un terminal — l'API REST demande un jeton d'accès complet, créé dans Mon compte (Créer un jeton d'API)", // lang: fr-ok
  "lib.integrations.where.claudeAi":
    "claude.ai — Paramètres, Connecteurs, Ajouter un connecteur personnalisé, puis Paramètres avancés", // lang: fr-ok
  "lib.a2a.where.cli": "un terminal où la CLI tranibor est installée", // lang: fr-ok
  "lib.a2a.where.curl":
    "un terminal, ou n'importe quel client HTTP : JSON-RPC sur HTTP", // lang: fr-ok
  "lib.a2a.where.v1":
    "un terminal, ou un client A2A 1.0 : la même URL, les noms de la 1.0 (l'en-tête est facultatif)", // lang: fr-ok
  "lib.plugins.reason.server": "il apporte le serveur {name} ({image})", // lang: fr-ok
  "lib.plugins.reason.skillRisk": "sa compétence {name} est à haut risque ({findings})", // lang: fr-ok
  "lib.plugins.reason.appPage": "son application {name} apporte sa propre page ({page})", // lang: fr-ok
  "lib.plugins.reason.gitSource":
    "il provient du dépôt git {url}, qu'aucune politique de source ne dispense", // lang: fr-ok
  "lib.plugins.reason.separator": " ; ", // lang: fr-ok
  "lib.plugins.required.missing":
    "Ce plugin requiert des plugins que l'organisation n'a pas installés : {list}.", // lang: fr-ok
  "lib.plugins.required.unavailable":
    "Ce plugin requiert des plugins que sa source ne propose pas dans la plage voulue : {list}. Rien n'a été installé.", // lang: fr-ok
  "lib.plugins.required.needsApproval":
    "Rien n'a été installé : {list} nécessite l'approbation d'un second administrateur. Installez-le d'abord depuis sa propre page, puis réessayez.", // lang: fr-ok
  "lib.plugins.trust.keyless": "Signé par {identity} (émetteur {issuer})", // lang: fr-ok
  "lib.plugins.trust.key": "Signé avec la clé {fingerprint}", // lang: fr-ok
  "lib.plugins.trust.offline":
    "Répertoire hors ligne : de confiance parce qu'il est livré dans l'image", // lang: fr-ok
  "lib.plugins.kind.skills": "Compétences", // lang: fr-ok
  "lib.plugins.kind.templates": "Modèles", // lang: fr-ok
  "lib.plugins.kind.evals": "Évaluations", // lang: fr-ok
  "lib.plugins.kind.procedures": "Procédures", // lang: fr-ok
  "lib.plugins.kind.servers": "Serveurs", // lang: fr-ok
  "lib.plugins.notAdmin":
    "Seul un administrateur de l'organisation installe, met à niveau, désinstalle ou approuve des plugins. Vous pouvez les consulter.", // lang: fr-ok
  "lib.plugins.server.notRunning": "arrêté", // lang: fr-ok
  "lib.plugins.server.deployed": "déployé", // lang: fr-ok
  "lib.plugins.server.error": "en erreur", // lang: fr-ok
  "lib.plugins.unconfigured": "non configuré", // lang: fr-ok
  "lib.plugins.instanceNameHint":
    "2 à 48 caractères : lettres minuscules, chiffres et tirets, en commençant par une lettre.", // lang: fr-ok
  "lib.plugins.instance.ready": "prête", // lang: fr-ok
  "lib.plugins.instance.failing": "en échec", // lang: fr-ok
  "lib.plugins.instance.starting": "en démarrage", // lang: fr-ok
  "lib.catalogue.projectsOf": "Projets de {connector}…", // lang: fr-ok
  "lib.catalogue.projects": "Projets…", // lang: fr-ok
  "lib.catalogue.category.ai-ml": "IA et apprentissage automatique", // lang: fr-ok
  "lib.catalogue.category.browser": "Navigateur", // lang: fr-ok
  "lib.catalogue.category.crm": "CRM", // lang: fr-ok
  "lib.catalogue.category.data": "Données", // lang: fr-ok
  "lib.catalogue.category.databases": "Bases de données", // lang: fr-ok
  "lib.catalogue.category.developer-tools": "Outils de développement", // lang: fr-ok
  "lib.catalogue.category.engineering": "Ingénierie", // lang: fr-ok
  "lib.catalogue.category.hr": "RH", // lang: fr-ok
  "lib.catalogue.category.knowledge": "Connaissances", // lang: fr-ok
  "lib.catalogue.category.legal": "Juridique", // lang: fr-ok
  "lib.catalogue.category.observability": "Observabilité", // lang: fr-ok
  "lib.catalogue.category.operations": "Exploitation", // lang: fr-ok
  "lib.catalogue.category.product": "Produit", // lang: fr-ok
  "lib.catalogue.category.productivity": "Productivité", // lang: fr-ok
  "lib.catalogue.category.project-management": "Gestion de projet", // lang: fr-ok
  "lib.catalogue.category.research": "Recherche documentaire", // lang: fr-ok
  "lib.catalogue.category.review": "Relecture", // lang: fr-ok
  "lib.catalogue.category.sales": "Ventes", // lang: fr-ok
  "lib.catalogue.category.search": "Recherche", // lang: fr-ok
  "lib.catalogue.category.security": "Sécurité", // lang: fr-ok
  "lib.catalogue.category.source-control": "Gestion de versions", // lang: fr-ok
  "lib.catalogue.category.testing": "Tests", // lang: fr-ok
  "lib.mcpCatalogue.needsOAuth":
    "Demande OAuth : chaque personne se connecte avec son propre compte, ce que ce déploiement ne sait pas porter.", // lang: fr-ok
  "lib.mcpCatalogue.needsHosting":
    "S'exécute en processus local : héberger le code d'un tiers relève de votre opérateur, pas d'un bouton d'installation.", // lang: fr-ok
  "lib.mcpCatalogue.auth.none": "Aucun identifiant", // lang: fr-ok
  "lib.mcpCatalogue.auth.bearer": "Jeton bearer", // lang: fr-ok
  "lib.mcpCatalogue.auth.header": "Clé dans {header}", // lang: fr-ok
  "lib.mcpCatalogue.brief.perPerson": "Connexion par personne", // lang: fr-ok
  "lib.mcpCatalogue.brief.none": "Aucune clé", // lang: fr-ok
  "lib.mcpCatalogue.brief.key": "Clé d'API", // lang: fr-ok
  "lib.discovery.added.one":
    "{n} nouvel outil (fermé jusqu'à ce que vous l'ouvriez)", // lang: fr-ok
  "lib.discovery.added.many":
    "{n} nouveaux outils (fermés jusqu'à ce que vous les ouvriez)", // lang: fr-ok
  "lib.discovery.changed.one": "{n} a changé de définition (fermé jusqu'à ce qu'une personne la revoie)", // lang: fr-ok
  "lib.discovery.changed.many": "{n} ont changé de définition (fermés jusqu'à ce qu'une personne les revoie)", // lang: fr-ok
  "lib.discovery.removed.one": "{n} retiré", // lang: fr-ok
  "lib.discovery.removed.many": "{n} retirés", // lang: fr-ok
  "lib.discovery.unchanged.one": "rien n'a changé ({n} outil)", // lang: fr-ok
  "lib.discovery.unchanged.many": "rien n'a changé ({n} outils)", // lang: fr-ok
  "lib.knowledge.scopeProjects": "projets : {projects}", // lang: fr-ok
  "lib.knowledge.scopeGroups": "groupes : {groups}", // lang: fr-ok
  "lib.knowledge.scopeOrg": "toute l'organisation", // lang: fr-ok
  "lib.knowledge.usedByGroups":
    "Personnes des groupes {groups} (jamais les agents)", // lang: fr-ok
  "lib.knowledge.usedByAll": "Tous les projets", // lang: fr-ok
  "lib.knowledge.status.ready.one": "{n} prêt", // lang: fr-ok
  "lib.knowledge.status.ready.many": "{n} prêts", // lang: fr-ok
  "lib.knowledge.status.pending": "{n} en attente", // lang: fr-ok
  "lib.knowledge.status.converting": "{n} en conversion", // lang: fr-ok
  "lib.knowledge.status.failed": "{n} en échec", // lang: fr-ok
  "lib.knowledge.status.indexFailed": "{n} hors index", // lang: fr-ok
  "lib.knowledge.noDocument": "aucun document", // lang: fr-ok
  "lib.knowledge.searchMode.hybrid":
    "hybride — plein texte et embeddings (pgvector)", // lang: fr-ok
  "lib.knowledge.searchMode.fullText":
    "plein texte seul — pgvector n'est pas installé, ou aucun modèle d'embeddings", // lang: fr-ok
  "lib.knowledge.searchMode.inProcess":
    "en mémoire du processus (base de développement)", // lang: fr-ok
  "lib.knowledge.notMeasured": "non mesuré", // lang: fr-ok
  "lib.knowledge.sync.never": "jamais synchronisé", // lang: fr-ok
  "lib.knowledge.sync.added.one": "{n} ajouté", // lang: fr-ok
  "lib.knowledge.sync.added.many": "{n} ajoutés", // lang: fr-ok
  "lib.knowledge.sync.updated": "{n} mis à jour", // lang: fr-ok
  "lib.knowledge.sync.deleted.one": "{n} supprimé", // lang: fr-ok
  "lib.knowledge.sync.deleted.many": "{n} supprimés", // lang: fr-ok
  "lib.knowledge.sync.skipped.one": "{n} ignoré", // lang: fr-ok
  "lib.knowledge.sync.skipped.many": "{n} ignorés", // lang: fr-ok
  "lib.knowledge.sync.truncated.one": "{n} tronqué", // lang: fr-ok
  "lib.knowledge.sync.truncated.many": "{n} tronqués", // lang: fr-ok
  "lib.knowledge.sync.noChange": "aucun changement", // lang: fr-ok
  "lib.knowledge.githubAppLabel": "Lire au moyen de la GitHub App", // lang: fr-ok
  "lib.knowledge.githubAppHelp":
    "La App lit avec un jeton en lecture seule valable une heure, et seulement les dépôts d'une installation que cette organisation a revendiquée (Paramètres, Connexions).", // lang: fr-ok
  "lib.knowledge.failure.tooLarge":
    "la base est trop grande pour être lue en une seule distillation : écartez les plus gros documents", // lang: fr-ok
  "lib.knowledge.failure.overBudget": "arrêtée avant d'avoir dépensé le budget", // lang: fr-ok
  "lib.knowledge.failure.noDocument": "aucun document converti à distiller", // lang: fr-ok
  "lib.knowledge.failure.modelRefused":
    "le modèle n'est pas autorisé à distiller (voir /admin/models)", // lang: fr-ok
  "lib.knowledge.failure.nothingCited":
    "aucun principe ne citait un document de la base : rien n'a été publié", // lang: fr-ok
  "lib.knowledge.failure.gateway": "la passerelle de modèles a échoué", // lang: fr-ok
  "lib.knowledge.failure.cancelled": "annulée", // lang: fr-ok
  "lib.knowledge.spent": " · ${amount} dépensés", // lang: fr-ok
  "lib.knowledge.distillation.none": "non distillée", // lang: fr-ok
  "lib.knowledge.distillation.running": "distillation en cours…{progress}", // lang: fr-ok
  "lib.knowledge.distillation.failed": "échec : {why}{spent}", // lang: fr-ok
  "lib.knowledge.distillation.stopped": "arrêtée{by}{spent}", // lang: fr-ok
  "lib.knowledge.distillation.stoppedBy": " par {who}", // lang: fr-ok
  "lib.knowledge.distillation.waiting":
    "{skill} v{version} : {principles} principes, en attente de relecture{dropped}{disagree}", // lang: fr-ok
  "lib.knowledge.distillation.dropped.one": " ({n} écarté : sans source)", // lang: fr-ok
  "lib.knowledge.distillation.dropped.many": " ({n} écartés : sans source)", // lang: fr-ok
  "lib.knowledge.distillation.disagree.one": " · les sources divergent en {n} endroit", // lang: fr-ok
  "lib.knowledge.distillation.disagree.many": " · les sources divergent en {n} endroits", // lang: fr-ok
  "lib.knowledge.day.0": "dimanche", // lang: fr-ok
  "lib.knowledge.day.1": "lundi", // lang: fr-ok
  "lib.knowledge.day.2": "mardi", // lang: fr-ok
  "lib.knowledge.day.3": "mercredi", // lang: fr-ok
  "lib.knowledge.day.4": "jeudi", // lang: fr-ok
  "lib.knowledge.day.5": "vendredi", // lang: fr-ok
  "lib.knowledge.day.6": "samedi", // lang: fr-ok
  "lib.knowledge.dayShort.0": "dim.", // lang: fr-ok
  "lib.knowledge.dayShort.1": "lun.", // lang: fr-ok
  "lib.knowledge.dayShort.2": "mar.", // lang: fr-ok
  "lib.knowledge.dayShort.3": "mer.", // lang: fr-ok
  "lib.knowledge.dayShort.4": "jeu.", // lang: fr-ok
  "lib.knowledge.dayShort.5": "ven.", // lang: fr-ok
  "lib.knowledge.dayShort.6": "sam.", // lang: fr-ok
  "lib.knowledge.refresh.at": " à {time}", // lang: fr-ok
  "lib.knowledge.refresh.manual":
    "seulement quand quelqu'un clique sur Synchroniser", // lang: fr-ok
  "lib.knowledge.refresh.manualShort": "manuelle", // lang: fr-ok
  "lib.knowledge.refresh.everyMinutes": "toutes les {n} minutes", // lang: fr-ok
  "lib.knowledge.refresh.everyHour": "toutes les heures", // lang: fr-ok
  "lib.knowledge.refresh.everyHours": "toutes les {n} heures", // lang: fr-ok
  "lib.knowledge.refresh.everyDay": "tous les jours{at}", // lang: fr-ok
  "lib.knowledge.refresh.everyNDays": "tous les {n} jours", // lang: fr-ok
  "lib.knowledge.refresh.everyWeekday":
    "chaque jour ouvré (du lundi au vendredi){at}", // lang: fr-ok
  "lib.knowledge.refresh.everyDays": "chaque {days}{at}", // lang: fr-ok
  "lib.knowledge.refresh.and": "{head} et {last}", // lang: fr-ok
  "lib.knowledge.refresh.monthly": "le {day} de chaque mois{at}", // lang: fr-ok
  "lib.knowledge.refresh.cron": "selon le cron {cron}", // lang: fr-ok
  "lib.knowledge.nextSync": "prochaine {when}", // lang: fr-ok
  "lib.knowledge.dueNow": "prévue maintenant", // lang: fr-ok
  "lib.knowledge.access.restricted":
    "restreinte : on la lit grâce à un accès accordé ; une exécution ne la reçoit que pour une personne qui la lit", // lang: fr-ok
  "lib.knowledge.access.readableBy": "lisible par {scope}", // lang: fr-ok
  "lib.knowledge.role.owner": "alimente, distille, partage et archive", // lang: fr-ok
  "lib.knowledge.role.editor": "alimente, synchronise et distille", // lang: fr-ok
  "lib.knowledge.role.viewer": "lit", // lang: fr-ok
  "lib.knowledge.role.reach": "lit par la portée de la base", // lang: fr-ok
  "lib.knowledge.run.parts": " · {done}/{total} parties", // lang: fr-ok
  "lib.knowledge.run.by": " · par {who}", // lang: fr-ok
  "lib.knowledge.passages.one": "{n} extrait", // lang: fr-ok
  "lib.knowledge.passages.many": "{n} extraits", // lang: fr-ok
  "lib.knowledge.health.served.one":
    "{n} document prêt est servi aux exécutions des agents qui nomment cette base.", // lang: fr-ok
  "lib.knowledge.health.served.many":
    "Les {n} documents prêts sont servis aux exécutions des agents qui nomment cette base.", // lang: fr-ok
  "lib.knowledge.health.servedNone":
    "Rien n'est encore servi : aucun document n'est prêt.", // lang: fr-ok
  "lib.knowledge.health.archivedTitle": "Archivée", // lang: fr-ok
  "lib.knowledge.health.archivedDetail":
    "Plus aucune exécution ne reçoit cette base ; ses documents restent lisibles ici.", // lang: fr-ok
  "lib.knowledge.health.embeddingRefused": "le modèle d'embedding n'est pas autorisé pour cette base, rien ne peut être indexé ({reason})", // lang: fr-ok
  "lib.knowledge.health.unindexedDocs.one": "{n} document n'a pas pu être indexé", // lang: fr-ok
  "lib.knowledge.health.unindexedDocs.many": "{n} documents n'ont pas pu être indexés", // lang: fr-ok
  "lib.knowledge.health.failedDocs.one":
    "{n} document n'a pas pu être converti", // lang: fr-ok
  "lib.knowledge.health.failedDocs.many":
    "{n} documents n'ont pas pu être convertis", // lang: fr-ok
  "lib.knowledge.health.brokenSources.one":
    "{n} source n'a pas pu être synchronisée ({names})", // lang: fr-ok
  "lib.knowledge.health.brokenSources.many":
    "{n} sources n'ont pas pu être synchronisées ({names})", // lang: fr-ok
  "lib.knowledge.health.overdueSources.one": "{n} source en retard", // lang: fr-ok
  "lib.knowledge.health.overdueSources.many": "{n} sources en retard", // lang: fr-ok
  "lib.knowledge.health.short.failed.one": "{n} document en échec", // lang: fr-ok
  "lib.knowledge.health.short.failed.many": "{n} documents en échec", // lang: fr-ok
  "lib.knowledge.health.short.sourcesFailing.one": "{n} source en panne", // lang: fr-ok
  "lib.knowledge.health.short.sourcesFailing.many": "{n} sources en panne", // lang: fr-ok
  "lib.knowledge.health.short.disputed.one": "{n} conflit", // lang: fr-ok
  "lib.knowledge.health.short.disputed.many": "{n} conflits", // lang: fr-ok
  "lib.knowledge.health.disputedTitle": "À trancher", // lang: fr-ok
  "lib.knowledge.health.disputed.one": "{n} conflit entre deux passages attend une personne", // lang: fr-ok
  "lib.knowledge.health.disputed.many": "{n} conflits entre des passages attendent une personne", // lang: fr-ok
  "lib.knowledge.quality.notMeasured": "non mesurée", // lang: fr-ok
  "lib.knowledge.quality.external": "L'index externe est interrogé selon ses propres règles : aucune évaluation ne s'y lance d'ici.", // lang: fr-ok
  "lib.knowledge.quality.noQuestion": "Aucune question d'évaluation ne dit quel document devrait répondre.", // lang: fr-ok
  "lib.knowledge.quality.emptyIndex": "La dernière évaluation a tourné alors que l'index était vide : relancez-la.", // lang: fr-ok
  "lib.knowledge.quality.neverRun": "Les questions d'évaluation n'ont jamais été lancées.", // lang: fr-ok
  "lib.knowledge.quality.measured.one": "Part des documents attendus retrouvés dans les 5 premiers résultats, sur {n} question.", // lang: fr-ok
  "lib.knowledge.quality.measured.many": "Part des documents attendus retrouvés dans les 5 premiers résultats, sur {n} questions.", // lang: fr-ok
  "lib.knowledge.health.attentionTitle": "À traiter", // lang: fr-ok
  "lib.knowledge.health.attentionDetail":
    "{what}. {served} Les raisons sont indiquées ci-dessous.", // lang: fr-ok
  "lib.knowledge.health.converting":
    "Conversion : {ready} documents prêts sur {total}", // lang: fr-ok
  "lib.knowledge.health.syncing": "Synchronisation de {names}", // lang: fr-ok
  "lib.knowledge.health.convertingDetail":
    "{served} Cette page suit le travail jusqu'à son terme.", // lang: fr-ok
  "lib.knowledge.health.emptyTitle": "Vide", // lang: fr-ok
  "lib.knowledge.health.emptyDetail":
    "Aucun document pour l'instant : téléversez des fichiers ou ajoutez une source ci-dessous. Un agent qui nomme cette base ne reçoit rien d'ici là.", // lang: fr-ok
  "lib.knowledge.health.howIndex": "recherche dans un index", // lang: fr-ok
  "lib.knowledge.health.howFiles":
    "copie dans chaque exécution sous forme de fichiers", // lang: fr-ok
  "lib.knowledge.health.readyTitle": "Prête", // lang: fr-ok
  "lib.knowledge.health.readyDetail.one":
    "{n} document prêt pour les exécutions des agents qui nomment cette base ({how}).", // lang: fr-ok
  "lib.knowledge.health.readyDetail.many":
    "{n} documents prêts pour les exécutions des agents qui nomment cette base ({how}).", // lang: fr-ok
  "lib.knowledge.readers.restricted":
    "Seules les personnes à qui un rôle est accordé ci-dessous, et les administrateurs de l'organisation.", // lang: fr-ok
  "lib.knowledge.readers.projects.one":
    "Les membres du projet {projects}, et toute personne ayant un rôle dans l'organisation.", // lang: fr-ok
  "lib.knowledge.readers.projects.many":
    "Les membres des projets {projects}, et toute personne ayant un rôle dans l'organisation.", // lang: fr-ok
  "lib.knowledge.readers.groups.one":
    "Les personnes du groupe {groups} du fournisseur d'identité qui ont aussi un rôle dans l'organisation.", // lang: fr-ok
  "lib.knowledge.readers.groups.many":
    "Les personnes des groupes {groups} du fournisseur d'identité qui ont aussi un rôle dans l'organisation.", // lang: fr-ok
  "lib.knowledge.readers.org":
    "Toute personne ayant un rôle dans l'organisation. Les personnes qui n'appartiennent qu'à des projets ne la lisent pas, sauf si un rôle leur est accordé ci-dessous.", // lang: fr-ok
  "lib.knowledge.servedRuns.groups":
    "Aucune exécution : une base de groupe n'est lue que par des personnes.", // lang: fr-ok
  "lib.knowledge.servedRuns.projects.one":
    "Les exécutions du projet {projects}.", // lang: fr-ok
  "lib.knowledge.servedRuns.projects.many":
    "Les exécutions des projets {projects}.", // lang: fr-ok
  "lib.knowledge.servedRuns.org":
    "Les exécutions de tous les projets de l'organisation.", // lang: fr-ok
  "lib.knowledge.servedRuns.restricted":
    "{who} Restreinte : seulement pour une tâche lancée par quelqu'un qui la lit.", // lang: fr-ok
  "lib.knowledge.serving.files.label": "Fichiers", // lang: fr-ok
  "lib.knowledge.serving.files.text":
    "Les documents sont copiés dans l'espace de travail de l'exécution et l'agent les lit en entier. Convient à un petit corpus, sous 200 k jetons environ : un corpus plus grand encombrerait le contexte de l'agent.", // lang: fr-ok
  "lib.knowledge.serving.index.text":
    "Les documents sont découpés en passages puis interrogés — plein texte et embeddings (hybride) là où le déploiement les a — et l'agent cite les passages qu'il a utilisés. Aucun plafond de taille : le bon choix pour un grand corpus.", // lang: fr-ok
  "lib.knowledge.index.none": "Pas encore indexée.", // lang: fr-ok
  "lib.knowledge.index.hybrid": "recherche hybride", // lang: fr-ok
  "lib.knowledge.index.fullText": "recherche plein texte seule", // lang: fr-ok
  "lib.knowledge.index.search": "recherche", // lang: fr-ok
  "lib.knowledge.index.line": "{documents} en {passages} · {how}", // lang: fr-ok
  "lib.knowledge.document.ready": "Prêt", // lang: fr-ok
  "lib.knowledge.document.pending": "En attente", // lang: fr-ok
  "lib.knowledge.document.converting": "En conversion", // lang: fr-ok
  "lib.knowledge.document.failed": "Échec", // lang: fr-ok
  "lib.knowledge.document.indexFailed": "Non indexé", // lang: fr-ok
  "lib.knowledge.source.syncing": "Synchronisation", // lang: fr-ok
  "lib.knowledge.source.failed": "Échec de synchronisation", // lang: fr-ok
  "lib.knowledge.source.upToDate": "À jour", // lang: fr-ok
  "lib.knowledge.source.never": "Jamais synchronisée", // lang: fr-ok
  "lib.knowledge.okf.withdrawn": "Retiré", // lang: fr-ok
  "lib.knowledge.okf.withdrawnTitle":
    "Son en-tête OKF dit deprecated : aucune exécution, conversation ni recherche ne le reçoit", // lang: fr-ok
  "lib.knowledge.okf.stale": "Périmé", // lang: fr-ok
  "lib.knowledge.okf.staleTitle": "Son en-tête OKF le dit périmé après {after}", // lang: fr-ok
  "lib.knowledge.okf.draft": "Brouillon", // lang: fr-ok
  "lib.knowledge.okf.draftTitle": "Son en-tête OKF dit draft", // lang: fr-ok
  "lib.outposts.online": "En ligne", // lang: fr-ok
  "lib.outposts.offline": "Hors ligne", // lang: fr-ok
  "lib.outposts.lastSeen": "Vu pour la dernière fois {when}", // lang: fr-ok
  "lib.outposts.neverSeen": "Jamais vu", // lang: fr-ok
  "lib.outposts.instance.pending": "En attente", // lang: fr-ok
  "lib.outposts.instance.active": "Approuvée", // lang: fr-ok
  "lib.outposts.instance.revoked": "Révoquée", // lang: fr-ok
  "lib.outposts.state.active": "Actif", // lang: fr-ok
  "lib.outposts.state.paused": "En pause", // lang: fr-ok
  "lib.outposts.state.revoked": "Révoqué", // lang: fr-ok
  "lib.outposts.state.pending": "En attente", // lang: fr-ok
  "lib.outposts.state.claimed": "Pris en charge", // lang: fr-ok
  "lib.outposts.state.answered": "Répondu", // lang: fr-ok
  "lib.outposts.state.refused": "Refusé", // lang: fr-ok
  "lib.outposts.state.expired": "Expiré", // lang: fr-ok
  "lib.outposts.state.timed_out": "Délai dépassé", // lang: fr-ok
  "lib.outposts.state.in_doubt": "Incertain", // lang: fr-ok
  "lib.status.queued": "en file", // lang: fr-ok
  "lib.status.cancelled": "annulée", // lang: fr-ok
  "lib.status.timedOut": "délai dépassé", // lang: fr-ok
  "lib.status.waiting": "en attente", // lang: fr-ok
  "lib.status.open": "ouverte", // lang: fr-ok
  "lib.status.closed": "fermée", // lang: fr-ok
  "lib.status.expired": "expirée", // lang: fr-ok
  "lib.status.revoked": "révoquée", // lang: fr-ok
  "lib.status.completed": "terminée", // lang: fr-ok
  "lib.status.stopped": "arrêtée", // lang: fr-ok
  "lib.status.answered": "réponse donnée", // lang: fr-ok
  "lib.status.scopeChange": "changement de périmètre", // lang: fr-ok
  "lib.status.notRun": "non exécutée", // lang: fr-ok
  "lib.status.building": "en construction", // lang: fr-ok
  "lib.status.ready": "prête", // lang: fr-ok
  "lib.status.submitted": "envoyée", // lang: fr-ok
  "lib.status.inputRequired": "réponse attendue", // lang: fr-ok
  "lib.status.authRequired": "connexion requise", // lang: fr-ok
  "lib.status.project.draft": "en brouillon", // lang: fr-ok
  "lib.status.project.provisioning": "en cours de provisionnement", // lang: fr-ok
  "lib.status.project.active": "actif", // lang: fr-ok
  "lib.status.project.suspended": "suspendu", // lang: fr-ok
  "lib.status.project.archived": "archivé", // lang: fr-ok
  "lib.status.interpreter.failed": "échec", // lang: fr-ok
  "lib.status.interpreter.terminated": "interrompu", // lang: fr-ok
  "lib.outposts.toolListing": "Liste des outils", // lang: fr-ok
  "lib.outposts.refused": "refusé", // lang: fr-ok
  "lib.outposts.disabled":
    "Les avant-postes sont désactivés sur ce déploiement", // lang: fr-ok
  "lib.outposts.doorKeyMissing":
    "La porte des avant-postes n'a pas de clé de signature sur ce déploiement", // lang: fr-ok
  "lib.outposts.readiness.disabled":
    "Les avant-postes sont désactivés sur ce déploiement (TRANIBOR_OUTPOSTS) : rien n'est créé et aucun jeton n'est émis tant que son opérateur ne les active pas. Ce qui existe peut toujours être consulté, révoqué et supprimé.", // lang: fr-ok
  "lib.outposts.readiness.doorKeyMissing":
    "La porte des avant-postes n'a pas de clé de signature sur ce déploiement : il n'y a aucune clé à épingler, donc aucun jeton d'enrôlement n'est émis tant que son opérateur n'en définit pas une.", // lang: fr-ok
  "lib.outposts.gesture.approvalRequiresSession":
    "Une instance s'approuve dans la session d'une personne", // lang: fr-ok
  "lib.outposts.gesture.enrolmentUsed": "Ce jeton a déjà enrôlé une instance", // lang: fr-ok
  "lib.outposts.route.paused": "L'avant-poste ne reçoit rien", // lang: fr-ok
  "lib.outposts.route.offline": "L'avant-poste est hors ligne", // lang: fr-ok
  "lib.outposts.route.refused": "L'avant-poste a refusé l'appel", // lang: fr-ok
  "lib.outposts.route.timeout": "L'avant-poste n'a pas répondu à temps", // lang: fr-ok
  "lib.outposts.tooManyCalls": "Trop d'appels à l'avant-poste", // lang: fr-ok
  "lib.outposts.retrySeconds.one": "Réessayez dans {n} seconde.", // lang: fr-ok
  "lib.outposts.retrySeconds.many": "Réessayez dans {n} secondes.", // lang: fr-ok
  "lib.outposts.retryMinutes.one": "Réessayez dans {n} minute.", // lang: fr-ok
  "lib.outposts.retryMinutes.many": "Réessayez dans {n} minutes.", // lang: fr-ok
  "lib.outposts.aliasProblem":
    "Un alias, jamais une adresse : une lettre minuscule, puis des lettres minuscules, des chiffres ou des tirets (63 au plus).", // lang: fr-ok
  "lib.outposts.timeoutProblem": "Un nombre de secondes{between}.", // lang: fr-ok
  "lib.outposts.timeoutBetween": " entre {min} et {max}", // lang: fr-ok
  "lib.egress.family.api": "l'API", // lang: fr-ok
  "lib.egress.family.workers": "les workers", // lang: fr-ok
  "lib.egress.family.runners": "les pods d'agents", // lang: fr-ok
  "lib.egress.org.allowed": "autorisé", // lang: fr-ok
  "lib.egress.org.by": " par {who}", // lang: fr-ok
  "lib.egress.org.on": " le {date}", // lang: fr-ok
  "lib.egress.org.requested": "demandé{by}{on}, en attente d'un administrateur", // lang: fr-ok
  "lib.egress.org.notAllowed": "non autorisé", // lang: fr-ok
  "lib.egress.ceiling.open": "déclaré ouvert", // lang: fr-ok
  "lib.egress.ceiling.outside": "hors du plafond déclaré", // lang: fr-ok
  "lib.egress.ceiling.undeclared": "non déclaré par ce déploiement", // lang: fr-ok
  "lib.mcpGateway.mode.off.label": "Désactivée", // lang: fr-ok
  "lib.mcpGateway.mode.off.note":
    "La passerelle est conservée mais inutilisée.", // lang: fr-ok
  "lib.mcpGateway.mode.available.label": "Disponible", // lang: fr-ok
  "lib.mcpGateway.mode.available.note":
    "Un connecteur peut passer par la passerelle ; les connecteurs directs fonctionnent toujours.", // lang: fr-ok
  "lib.mcpGateway.mode.required.label": "Obligatoire", // lang: fr-ok
  "lib.mcpGateway.mode.required.note":
    "Les nouveaux connecteurs MCP directs sont refusés et les existants ne sont pas appelés. Le serveur d'un plugin n'est pas concerné.", // lang: fr-ok
  "lib.mcpGateway.auth.bearer": "Jeton bearer", // lang: fr-ok
  "lib.mcpGateway.auth.header": "En-tête personnalisé", // lang: fr-ok
  "lib.mcpGateway.auth.oauthClientCredentials": "Identifiants client OAuth", // lang: fr-ok
  "lib.mcpGateway.auth.jwtAssertion": "Assertion signée (JWT)", // lang: fr-ok
  "lib.mcpGateway.endpoint.example":
    "Utilisez une URL http ou https, par exemple {example}.", // lang: fr-ok
  "lib.mcpGateway.endpoint.http": "Utilisez une URL http ou https.", // lang: fr-ok
  "lib.mcpGateway.endpoint.noExtras":
    "Ni identifiants, ni requête, ni fragment dans le point d'accès.", // lang: fr-ok
  "lib.mcpGateway.endpoint.path":
    "Avec un routage par chemin, le chemin contient exactement un {server}.", // lang: fr-ok
  "lib.mcpGateway.endpoint.header":
    "Avec un routage par en-tête, le point d'accès ne contient pas de {server}.", // lang: fr-ok
  "lib.outboundProxy.kind.web_fetch": "Lecture du web (web_fetch)", // lang: fr-ok
  "lib.outboundProxy.kind.web_search": "Recherche web (web_search)", // lang: fr-ok
  "lib.outboundProxy.kind.knowledge_web":
    "Exploration web des bases de connaissances (knowledge_web)", // lang: fr-ok
  "lib.outboundProxy.kind.search_engines":
    "Moteurs de recherche (search_engines)", // lang: fr-ok
  "lib.outboundProxy.relayOnly":
    "seulement là où le déploiement fait tourner le relais", // lang: fr-ok
  "lib.outboundProxy.endpointPattern":
    "Utilisez hôte:port, sans schéma ni identifiants, par exemple gate.example.com:7000.", // lang: fr-ok
  "lib.outboundProxy.port": "Le port est compris entre 1 et 65535.", // lang: fr-ok
  "lib.network.empty": "un motif d'hôte ne peut pas être vide", // lang: fr-ok
  "lib.network.carries.scheme": "un schéma", // lang: fr-ok
  "lib.network.carries.path": "un chemin", // lang: fr-ok
  "lib.network.carries.userInfo": "des informations d'utilisateur", // lang: fr-ok
  "lib.network.carries.port": "un port", // lang: fr-ok
  "lib.network.carries.space": "un espace", // lang: fr-ok
  "lib.network.notAPattern":
    "`{raw}` n'est pas un motif d'hôte : il contient {why}", // lang: fr-ok
  "lib.network.ipAddress": "`{raw}` est une adresse IP : écrivez le nom d'hôte", // lang: fr-ok
  "lib.network.star":
    "`{raw}` : `*` n'est permis que seul ou en tête, sous la forme `*.`", // lang: fr-ok
  "lib.network.twoLabels":
    "`{raw}` : `*.` doit être suivi d'un domaine d'au moins deux labels", // lang: fr-ok
  "lib.network.emptyLabel": "`{raw}` contient un label vide", // lang: fr-ok
  "lib.network.badCharacter":
    "`{raw}` contient un caractère qu'un nom d'hôte ne peut pas porter", // lang: fr-ok
  "lib.network.denied": "refusé par l'organisation ({pattern})", // lang: fr-ok
  "lib.network.outsideAllowed": "hors des hôtes autorisés par l'organisation", // lang: fr-ok
  "lib.network.projectHosts": "les hôtes du projet", // lang: fr-ok
  "lib.network.noInternet": "pas d'internet", // lang: fr-ok
  "lib.network.hosts.one": "{n} hôte", // lang: fr-ok
  "lib.network.hosts.many": "{n} hôtes", // lang: fr-ok
  "lib.network.perHost": "{n}/min par hôte", // lang: fr-ok
  "lib.network.builtinOff": "outils web intégrés désactivés", // lang: fr-ok
  "lib.ceiling.number": "Saisissez un nombre", // lang: fr-ok
  "lib.ceiling.wholeNumber": "Saisissez un nombre entier", // lang: fr-ok
  "lib.ceiling.moreThan": "Doit être supérieur à {min}", // lang: fr-ok
  "lib.ceiling.atLeast": "Doit être au moins égal à {min}", // lang: fr-ok
  "lib.context.system": "Prompt système", // lang: fr-ok
  "lib.context.toolsPlatform": "Outils de la plateforme", // lang: fr-ok
  "lib.context.toolsMcp": "Outils MCP", // lang: fr-ok
  "lib.context.skills": "Compétences", // lang: fr-ok
  "lib.context.knowledge": "Connaissances", // lang: fr-ok
  "lib.context.memory": "Mémoire", // lang: fr-ok
  "lib.context.backend": "Ajouté par le backend", // lang: fr-ok
  "lib.attachments.between": "au moins {min} et au plus {max} fichiers", // lang: fr-ok
  "lib.attachments.upTo": "jusqu'à {max} fichiers", // lang: fr-ok
  "lib.attachments.accepted": "Types acceptés : {types} ; {bounds}.", // lang: fr-ok
  "lib.attachments.typeRefused":
    "{name} : ce type de fichier n'est pas accepté ({types})", // lang: fr-ok
  "lib.attachments.tooLarge": "{name} : ce fichier dépasse {size}", // lang: fr-ok
  "lib.procedures.value.apiUrl": "L'adresse de l'API de cette plateforme", // lang: fr-ok
  "lib.procedures.value.publicUrl":
    "L'adresse de la console de cette plateforme", // lang: fr-ok
  "lib.procedures.value.org": "Votre organisation", // lang: fr-ok
  "lib.procedures.value.oauthCallback":
    "URL de rappel OAuth à enregistrer chez l'éditeur", // lang: fr-ok
  "lib.procedures.value.trackerWebhook": "URL du webhook de ce projet", // lang: fr-ok
  "lib.procedures.value.webhook": "URL du webhook pour {argument}", // lang: fr-ok
  "lib.procedures.audience.orgAdmin": "Un administrateur de l'organisation", // lang: fr-ok
  "lib.procedures.audience.projectOwner": "Un responsable de projet", // lang: fr-ok
  "lib.procedures.audience.operator": "La personne qui exploite la plateforme", // lang: fr-ok
  "lib.procedures.audience.everyone": "Tout le monde", // lang: fr-ok
  "lib.decider.kind.approval": "approbation", // lang: fr-ok
  "lib.decider.kind.scopeChange": "changement de périmètre", // lang: fr-ok
  "lib.decider.kind.task": "tâche", // lang: fr-ok
  "lib.decider.userThenGroup":
    "{user}, puis le groupe {group} une fois son SLA dépassé", // lang: fr-ok
  "lib.decider.group": "le groupe {group}", // lang: fr-ok
  "lib.decider.anyone": "toute personne qui peut décider dans le projet", // lang: fr-ok
  "lib.connectorState.justNow": "à l'instant", // lang: fr-ok
  "lib.connectorState.minutesAgo": "il y a {n} min", // lang: fr-ok
  "lib.connectorState.hoursAgo": "il y a {n} h", // lang: fr-ok
  "lib.connectorState.daysAgo": "il y a {n} j", // lang: fr-ok
  "lib.connectorState.simulates": "simule {kind} ; rien de réel n'est déployé", // lang: fr-ok
  "lib.connectorState.connected": "Connecté", // lang: fr-ok
  "lib.connectorState.tested": "testé {when}", // lang: fr-ok
  "lib.connectorState.failing": "En échec", // lang: fr-ok
  "lib.connectorState.lastTestFailed": "le dernier test a échoué", // lang: fr-ok
  "lib.connectorState.degraded": "Dégradé", // lang: fr-ok
  "lib.connectorState.lastTestDegraded": "le dernier test était dégradé", // lang: fr-ok
  "lib.connectorState.notTested": "Pas encore testé", // lang: fr-ok
  "lib.connectorState.provided": "Fourni par la plateforme", // lang: fr-ok
  "lib.connectorState.notConnected": "Non connecté", // lang: fr-ok
  "lib.connectorState.workflowNeedsIt": "un workflow en a besoin", // lang: fr-ok
  "lib.provenance.notObserved": "déclaré terminé, non observé", // lang: fr-ok
  "lib.provenance.notVerified": "déclaré terminé, pas encore vérifié", // lang: fr-ok
  "lib.remoteRun.cardChanged":
    "La carte de l'agent a changé depuis la publication de cette version. Rien n'a été envoyé. Publiez une nouvelle version pour accepter le changement.", // lang: fr-ok
  "lib.remoteRun.authRequired":
    "L'agent distant a refusé l'identifiant. Reconnectez-le dans l'administration.", // lang: fr-ok
  "lib.remoteRun.inputRequired":
    "L'agent distant a posé une question et attend une réponse. Y répondre n'est pas encore pris en charge.", // lang: fr-ok
  "lib.remoteRun.timeout":
    "L'agent distant n'a pas terminé à temps ; sa tâche a été annulée.", // lang: fr-ok
  "lib.remoteRun.failed": "L'agent distant a terminé sa tâche sans succès.", // lang: fr-ok
  "lib.skillCatalogue.installed": "Installée", // lang: fr-ok
  "lib.skillCatalogue.pendingReview": "En attente de relecture", // lang: fr-ok
  "lib.skillCatalogue.install": "Installer", // lang: fr-ok
  "lib.skillCatalogue.update": "Mettre à jour", // lang: fr-ok
  "lib.skillCatalogue.files.one":
    "{n} fichier, {size} KiB, depuis {repo} au commit {sha}.", // lang: fr-ok
  "lib.skillCatalogue.files.many":
    "{n} fichiers, {size} KiB, depuis {repo} au commit {sha}.", // lang: fr-ok
  "lib.skillCatalogue.scanClean": "L'analyse n'a rien trouvé.", // lang: fr-ok
  "lib.skillCatalogue.scanFound.one":
    "L'analyse a trouvé {n} point qu'un relecteur devrait lire.", // lang: fr-ok
  "lib.skillCatalogue.scanFound.many":
    "L'analyse a trouvé {n} points qu'un relecteur devrait lire.", // lang: fr-ok
  "lib.skillCatalogue.copyleft":
    "Une licence copyleft : les fichiers sont récupérés depuis le dépôt, pas livrés dans l'image.", // lang: fr-ok
  "lib.skillCatalogue.highRisk":
    "Risque élevé : un second administrateur devra l'approuver avant qu'un agent puisse la porter.", // lang: fr-ok
  "lib.skillCatalogue.fetchedFromGit":
    "Récupérée depuis GitHub à l'installation, à ce commit précis.", // lang: fr-ok
  "lib.workflowName.pattern":
    "Lettres minuscules, chiffres et tirets uniquement", // lang: fr-ok
  "lib.workflowName.reserved":
    "{name} est réservé : la console a une page à cette adresse — choisissez un autre nom", // lang: fr-ok
  "lib.harness.none.a2a": "Il tourne ailleurs et se joint par A2A.", // lang: fr-ok
  "lib.harness.none.prompt":
    "C'est un agent de prompt : la plateforme fait tourner sa boucle d'outils, sans bac à sable.", // lang: fr-ok
  "lib.harness.none.voice": "C'est une session vocale : pas de bac à sable.", // lang: fr-ok
  "lib.harness.none.hosted":
    "Il tourne dans son propre conteneur : la plateforme ne lui donne aucun outil de code.", // lang: fr-ok
  "lib.harness.files.label": "Fichiers", // lang: fr-ok
  "lib.harness.files.none":
    "aucun dépôt n'est cloné : seulement les fichiers de travail de l'étape", // lang: fr-ok
  "lib.harness.files.read":
    "lire et chercher dans le clone de la tâche ; rien ne peut y être écrit", // lang: fr-ok
  "lib.harness.files.write":
    "lire, modifier et créer des fichiers dans le clone de la tâche", // lang: fr-ok
  "lib.harness.shell":
    "des commandes dans le pod isolé de l'exécution : gVisor là où le déploiement le configure, sans root, sans identifiants Kubernetes ; le réseau seulement par le proxy de sortie de l'exécution ; les commandes consignées dans les événements de l'exécution", // lang: fr-ok
  "lib.harness.git": "par le shell, sur le clone de la tâche", // lang: fr-ok
  "lib.harness.search.label": "Recherche", // lang: fr-ok
  "lib.harness.search.detail": "trouver des fichiers et du texte dans le clone", // lang: fr-ok
  "lib.harness.web.label": "Lecture et recherche web", // lang: fr-ok
  "lib.harness.web.detail":
    "ceux de la CLI, sauf si la politique réseau du projet les désactive", // lang: fr-ok
  "lib.whoWrites.pluginTracker": "un tracker de plugin", // lang: fr-ok
  "lib.whoWrites.customTracker": "tracker personnalisé", // lang: fr-ok
  "lib.whoWrites.internalTracker": "le tracker interne", // lang: fr-ok
  "lib.whoWrites.jiraAccount": "le compte du jeton d'API du connecteur", // lang: fr-ok
  "lib.whoWrites.githubApp": "la GitHub App de Tranibor", // lang: fr-ok
  "lib.whoWrites.gitlabAccount":
    "le compte propriétaire du jeton GitLab du connecteur", // lang: fr-ok
  "lib.whoWrites.servicenowUser":
    "l'utilisateur d'intégration ServiceNow du connecteur", // lang: fr-ok
  "lib.whoWrites.servicenowClient": "le client OAuth ServiceNow du connecteur", // lang: fr-ok
  "lib.whoWrites.pluginServer": "le serveur de plugin {plugin}/{server}", // lang: fr-ok
  "lib.whoWrites.pluginsServer": "le serveur du plugin", // lang: fr-ok
  "lib.whoWrites.credential": "l'identifiant du connecteur", // lang: fr-ok
  "lib.whoWrites.key": "la clé du connecteur", // lang: fr-ok
  "lib.whoWrites.platform": "la plateforme", // lang: fr-ok
  "lib.whoWrites.via": "via {tracker} en tant que {account}", // lang: fr-ok
  "lib.whoWrites.initiator.mcp": "{subject}, par MCP", // lang: fr-ok
  "lib.whoWrites.initiator.a2a": "le client A2A {subject}", // lang: fr-ok
  "lib.whoWrites.initiator.machine": "l'application {name}", // lang: fr-ok
  "lib.whoWrites.initiator.schedule": "la planification {subject}", // lang: fr-ok
  "lib.whoWrites.initiator.tracker": "un webhook {tracker}", // lang: fr-ok
  "lib.whoWrites.initiator.workItem": "la tâche {subject}", // lang: fr-ok
  "lib.whoWrites.initiator.finding": "le constat {subject}", // lang: fr-ok
  "lib.whoWrites.initiator.trial": "un essai de {subject}", // lang: fr-ok
  "lib.whoWrites.initiator.subscriber":
    "une tâche permanente ou une règle de {subject}", // lang: fr-ok
  "lib.policyNetwork.unparsable":
    "le YAML de la politique ne s'analyse pas : corrigez-le d'abord dans l'éditeur de politique", // lang: fr-ok
  "lib.policyNetwork.severalDocuments":
    "la politique contient plusieurs documents YAML : modifiez-la dans l'éditeur de politique", // lang: fr-ok
  "lib.policyNetwork.notAMapping":
    "la politique n'est pas un mapping YAML : modifiez-la dans l'éditeur de politique", // lang: fr-ok
  "lib.policyNetwork.notWritten":
    "le réseau n'a pas pu être écrit dans cette politique : modifiez `sandbox.network` dans l'éditeur de politique", // lang: fr-ok
  "lib.connectorKinds.label.identity": "annuaire (identité)", // lang: fr-ok
  "lib.connectorKinds.label.mdm": "parc d'appareils (MDM)", // lang: fr-ok
  "lib.connectorKinds.label.shipping": "transporteur (expédition)", // lang: fr-ok
  "lib.connectorKinds.label.access_control": "accès physique (badges)", // lang: fr-ok
  "lib.connectorKinds.label.marketdata": "données de marché (cours)", // lang: fr-ok
  "lib.connectorKinds.label.web_search": "recherche web", // lang: fr-ok
  "lib.connectorKinds.label.mcp": "serveur MCP", // lang: fr-ok
  "lib.connectorKinds.label.tracker": "suivi des tâches", // lang: fr-ok
  "lib.connectorKinds.label.scm": "code source", // lang: fr-ok
  "lib.connectorKinds.label.ci": "pipelines de CI", // lang: fr-ok
  "lib.connectorKinds.label.cd": "déploiement (CD)", // lang: fr-ok
  "lib.connectorKinds.label.runtime": "environnement d'exécution des agents", // lang: fr-ok
  "lib.connectorKinds.label.gateway": "passerelle de modèles", // lang: fr-ok
  "lib.connectorKinds.label.memory": "mémoire", // lang: fr-ok
  "lib.connectorKinds.title.tracker": "Suivi des tâches", // lang: fr-ok
  "lib.connectorKinds.title.scm": "Code source", // lang: fr-ok
  "lib.connectorKinds.title.ci": "Pipelines de CI", // lang: fr-ok
  "lib.connectorKinds.title.cd": "Déploiement (CD)", // lang: fr-ok
  "lib.connectorKinds.title.runtime": "Environnement d'exécution des agents", // lang: fr-ok
  "lib.connectorKinds.title.gateway": "Passerelle de modèles", // lang: fr-ok
  "lib.connectorKinds.title.memory": "Mémoire", // lang: fr-ok
  "lib.projectConfig.saved": "Enregistré", // lang: fr-ok
  "lib.projectConfig.stale":
    "Quelqu'un d'autre a modifié ces réglages : rechargez la page", // lang: fr-ok
  "lib.projectConfig.refused": "refusé", // lang: fr-ok
  "lib.defaultSuffix": " (par défaut)", // lang: fr-ok
  "lib.workspace.none": "aucun — ne voit jamais le dépôt", // lang: fr-ok
  "lib.workspace.read": "lecture — lit le dépôt du projet, n'en écrit rien", // lang: fr-ok
  "lib.workspace.write": "écriture — modifie le dépôt du projet", // lang: fr-ok
  "lib.mcpTools.noTool": "aucun outil — nommez des outils, ou * pour tous", // lang: fr-ok
  "lib.mcpTools.bound": "{name} (arguments liés)", // lang: fr-ok
  "lib.agentDiff.group.model": "Modèle et environnement d'exécution", // lang: fr-ok
  "lib.agentDiff.group.capabilities": "Capacités", // lang: fr-ok
  "lib.agentDiff.group.limits": "Limites et budget", // lang: fr-ok
  "lib.agentDiff.group.evals": "Suite d'évaluations", // lang: fr-ok
  "lib.agentDiff.group.other": "Autres champs", // lang: fr-ok
  "lib.agentDiff.none": "aucun", // lang: fr-ok
  "lib.agentDiff.roleDefault": "la valeur par défaut du rôle", // lang: fr-ok
  "lib.agentDiff.language": "Langue de sortie", // lang: fr-ok
  "lib.agentDiff.english": "anglais", // lang: fr-ok
  "lib.agentDiff.model": "Modèle", // lang: fr-ok
  "lib.agentDiff.projectProfile": "le profil du projet", // lang: fr-ok
  "lib.agentDiff.projectBackend": "le backend du projet", // lang: fr-ok
  "lib.agentDiff.workspace": "Espace de travail", // lang: fr-ok
  "lib.agentDiff.maxTurns": "Tours maximum", // lang: fr-ok
  "lib.agentDiff.maxMinutes": "Minutes maximum", // lang: fr-ok
  "lib.agentDiff.budgetRun": "Budget par exécution", // lang: fr-ok
  "lib.agentDiff.budgetDay": "Budget par jour", // lang: fr-ok
  "lib.agentDiff.budgetMonth": "Budget par mois", // lang: fr-ok
  "lib.agentDiff.memory": "Mémoire {name}", // lang: fr-ok
  "lib.agentDiff.memoryWritten": "lue et écrite", // lang: fr-ok
  "lib.agentDiff.memoryRead": "lue", // lang: fr-ok
  "lib.agentDiff.memoryOrder": "Ordre des mémoires", // lang: fr-ok
  "lib.agentDiff.memoryOrderDetail":
    "la mémoire placée avant l'emporte sur un sujet que deux partagent", // lang: fr-ok
  "lib.agentDiff.skill": "Compétence {slug}", // lang: fr-ok
  "lib.agentDiff.latestVersion": "dernière version", // lang: fr-ok
  "lib.agentDiff.inherited": "hérité du projet", // lang: fr-ok
  "lib.agentDiff.closed": "aucun (fermé)", // lang: fr-ok
  "lib.agentDiff.catalogueTools": "Outils du catalogue", // lang: fr-ok
  "lib.agentDiff.extensionTools": "Outils de plugin", // lang: fr-ok
  "lib.agentDiff.webTools": "Outils web", // lang: fr-ok
  "lib.agentDiff.toolScripts": "Scripts d'outils", // lang: fr-ok
  "lib.agentDiff.noDefault": "aucun par défaut", // lang: fr-ok
  "lib.agentDiff.toolsOf": "Outils de {connector}", // lang: fr-ok
  "lib.agentDiff.knowledgeBase": "Base de connaissances {slug}", // lang: fr-ok
  "lib.agentDiff.readEachRun": "lue à chaque exécution", // lang: fr-ok
  "lib.agentDiff.case": "Cas {name}", // lang: fr-ok
  "lib.agentDiff.caseDetail": "son entrée ou ses assertions", // lang: fr-ok
  "lib.agentDiff.field": "Champ {key}", // lang: fr-ok
  "lib.rules.glob.any": "n'importe quoi", // lang: fr-ok
  "lib.rules.glob.is": "vaut {value}", // lang: fr-ok
  "lib.rules.glob.endsIn": "se termine par {value}", // lang: fr-ok
  "lib.rules.glob.startsWith": "commence par {value}", // lang: fr-ok
  "lib.rules.glob.contains": "contient {value}", // lang: fr-ok
  "lib.rules.glob.matches": "correspond à {value}", // lang: fr-ok
  "lib.rules.tools.any": "n'importe quel outil", // lang: fr-ok
  "lib.rules.tools.one": "l'outil {name}", // lang: fr-ok
  "lib.rules.tools.family": "les outils {prefix}", // lang: fr-ok
  "lib.rules.tools.matching": "les outils correspondant à {name}", // lang: fr-ok
  "lib.rules.mcp.ofAny": "de n'importe quel serveur MCP", // lang: fr-ok
  "lib.rules.mcp.ofServer": "du serveur {server}", // lang: fr-ok
  "lib.rules.mcp.everyTool": "tous les outils {of}", // lang: fr-ok
  "lib.rules.connector.ofAny": "de n'importe quel connecteur", // lang: fr-ok
  "lib.rules.connector.ofType": "du connecteur {type}", // lang: fr-ok
  "lib.rules.connector.anyOperation": "n'importe quelle opération", // lang: fr-ok
  "lib.rules.connector.operation": "l'opération {name}", // lang: fr-ok
  "lib.rules.condition.not": "{argument} ne correspond pas à : {pattern}", // lang: fr-ok
  "lib.rules.when": "quand {conditions}", // lang: fr-ok
  "lib.rules.and": "et", // lang: fr-ok
  "lib.rules.shell.startsWith": "les commandes shell qui commencent par `{prefix}`", // lang: fr-ok
  "lib.rules.shell.matching": "les commandes shell correspondant à `{pattern}`", // lang: fr-ok
  "lib.rules.files.under": "les fichiers sous {path}", // lang: fr-ok
  "lib.rules.files.named": "les fichiers nommés {name}", // lang: fr-ok
  "lib.rules.files.matching": "les fichiers correspondant à `{glob}`", // lang: fr-ok
  "lib.rules.host.any": "n'importe quel hôte", // lang: fr-ok
  "lib.rules.host.under": "n'importe quel hôte sous {domain}", // lang: fr-ok
  "lib.rules.host.one": "l'hôte {host}", // lang: fr-ok
  "lib.rules.model.any": "n'importe quel modèle", // lang: fr-ok
  "lib.rules.model.anyOf": "n'importe quel modèle {provider}", // lang: fr-ok
  "lib.rules.model.one": "le modèle {model}", // lang: fr-ok
  "lib.rules.action.call": "appeler {what}", // lang: fr-ok
  "lib.rules.action.reach": "joindre {what}", // lang: fr-ok
  "lib.rules.action.run": "exécuter {what}", // lang: fr-ok
  "lib.rules.action.read": "lire {what}", // lang: fr-ok
  "lib.rules.action.write": "écrire dans {what}", // lang: fr-ok
  "lib.rules.action.use": "utiliser {what}", // lang: fr-ok
  "lib.rules.may.ceiling": "Les agents de cette organisation peuvent {action}", // lang: fr-ok
  "lib.rules.mayNot.ceiling": "Interdit aux agents de cette organisation : {action}", // lang: fr-ok
  "lib.rules.may.project": "Les agents de ce projet peuvent {action}", // lang: fr-ok
  "lib.rules.mayNot.project": "Interdit aux agents de ce projet : {action}", // lang: fr-ok
  "lib.rules.may.agent": "Cet agent peut {action}", // lang: fr-ok
  "lib.rules.mayNot.agent": "Interdit à cet agent : {action}", // lang: fr-ok
  "lib.rules.runsMay.ceiling": "Les exécutions de cette organisation peuvent {action}", // lang: fr-ok
  "lib.rules.runsMayNot.ceiling": "Interdit aux exécutions de cette organisation : {action}", // lang: fr-ok
  "lib.rules.runsMay.project": "Les exécutions de ce projet peuvent {action}", // lang: fr-ok
  "lib.rules.runsMayNot.project": "Interdit aux exécutions de ce projet : {action}", // lang: fr-ok
  "lib.rules.runsMay.agent": "Les exécutions de cet agent peuvent {action}", // lang: fr-ok
  "lib.rules.runsMayNot.agent": "Interdit aux exécutions de cet agent : {action}", // lang: fr-ok
  "lib.rules.ask.calls": "Une personne doit approuver tout appel visant {what}", // lang: fr-ok
  "lib.rules.ask.writes": "Une personne doit approuver toute écriture dans {what}", // lang: fr-ok
  "lib.rules.withSchema": "quand les arguments de l'appel satisfont la condition écrite à côté", // lang: fr-ok
  "lib.rules.effect.deny": "Refuser", // lang: fr-ok
  "lib.rules.effect.ask": "Demander", // lang: fr-ok
  "lib.rules.effect.allow": "Autoriser", // lang: fr-ok
  "lib.rules.unreadable": "{effect} : {rule}", // lang: fr-ok
  "lib.rules.default.onlyAllowed.ceiling": "Les agents de cette organisation ne peuvent faire que ce que les règles ci-dessous autorisent.", // lang: fr-ok
  "lib.rules.default.onlyAllowed.project": "Les agents de ce projet ne peuvent faire que ce que les règles ci-dessous autorisent.", // lang: fr-ok
  "lib.rules.default.onlyAllowed.agent": "Cet agent ne peut faire que ce que les règles ci-dessous autorisent.", // lang: fr-ok
  "lib.rules.default.mustAsk.ceiling": "Les agents de cette organisation doivent demander à une personne avant tout ce que les règles ci-dessous n'autorisent pas.", // lang: fr-ok
  "lib.rules.default.mustAsk.project": "Les agents de ce projet doivent demander à une personne avant tout ce que les règles ci-dessous n'autorisent pas.", // lang: fr-ok
  "lib.rules.default.mustAsk.agent": "Cet agent doit demander à une personne avant tout ce que les règles ci-dessous n'autorisent pas.", // lang: fr-ok
  "lib.knowledge.searchMode.external": "l'index externe (c'est lui qui classe les passages)", // lang: fr-ok
  "lib.knowledge.index.external": "index externe", // lang: fr-ok
  "lib.knowledge.health.externalTitle": "Lecture d'un index externe", // lang: fr-ok
  "lib.knowledge.health.externalDetail": "Cette base ne détient aucun document : chaque recherche interroge l'index, qui décide document par document ce que chacun voit.", // lang: fr-ok
  "lib.knowledge.health.externalDownTitle": "L'index ne répond pas comme il le devrait", // lang: fr-ok
  "lib.knowledge.language.simple": "Les mots tels qu'écrits (par défaut)", // lang: fr-ok
  "lib.knowledge.language.french": "Français", // lang: fr-ok
  "lib.knowledge.language.english": "Anglais", // lang: fr-ok
  "lib.knowledge.language.german": "Allemand", // lang: fr-ok
  "lib.knowledge.language.spanish": "Espagnol", // lang: fr-ok
  "lib.knowledge.language.italian": "Italien", // lang: fr-ok
  "lib.knowledge.language.dutch": "Néerlandais", // lang: fr-ok
  "lib.knowledge.language.portuguese": "Portugais", // lang: fr-ok
  "lib.schedule.time": "{h} h {mm}", // lang: fr-ok
  "lib.schedule.weekly": "Tous les {days} à {time}", // lang: fr-ok
  "lib.schedule.daily": "Tous les jours à {time}", // lang: fr-ok
  "lib.schedule.weekdays": "Du lundi au vendredi à {time}", // lang: fr-ok
  "lib.schedule.monthly": "Le {day} de chaque mois à {time}", // lang: fr-ok
  "lib.schedule.hourly": "Toutes les heures, à la minute {minute}", // lang: fr-ok
  "lib.schedule.asIs": "{cron} : un cron que la console ne sait pas dire en mots, il s'exécute tel qu'écrit", // lang: fr-ok
  "lib.schedule.day.0": "dimanches", // lang: fr-ok
  "lib.schedule.day.1": "lundis", // lang: fr-ok
  "lib.schedule.day.2": "mardis", // lang: fr-ok
  "lib.schedule.day.3": "mercredis", // lang: fr-ok
  "lib.schedule.day.4": "jeudis", // lang: fr-ok
  "lib.schedule.day.5": "vendredis", // lang: fr-ok
  "lib.schedule.day.6": "samedis", // lang: fr-ok
  "lib.schedule.ordinal.one": "{n}er", // lang: fr-ok
  "lib.schedule.ordinal.two": "{n}e", // lang: fr-ok
  "lib.schedule.ordinal.few": "{n}e", // lang: fr-ok
  "lib.schedule.ordinal.other": "{n}", // lang: fr-ok
};
