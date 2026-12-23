// SPDX-License-Identifier: Apache-2.0
// The French sentences of the same screen (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { home as english } from "./home.en";

export const home: Record<keyof typeof english, string> = {
  "home.hello": "Bonjour, {name}.", // lang: fr-ok
  "home.helloAnonymous": "Bonjour.", // lang: fr-ok
  "home.summary.agentsOne": "1 agent travaille en ce moment", // lang: fr-ok
  "home.summary.agentsMany": "{count} agents travaillent en ce moment", // lang: fr-ok
  "home.summary.quiet": "Tout est calme pour le moment. Posez une question pour commencer.", // lang: fr-ok
  "home.scope.label": "Interroger", // lang: fr-ok
  "home.scope.everything": "Tout", // lang: fr-ok
  "home.ok.seeAll": "Tout voir ({n})", // lang: fr-ok
  "home.recent.title": "Reprenez où vous en étiez", // lang: fr-ok
  "home.recent.filters": "Filtrer ce que vous avez ouvert récemment", // lang: fr-ok
  "home.recent.filter.all": "Tout", // lang: fr-ok
  "home.recent.filter.project": "Projets", // lang: fr-ok
  "home.recent.filter.knowledge": "Connaissances", // lang: fr-ok
  "home.recent.emptyTitle": "Rien à reprendre pour le moment", // lang: fr-ok
  "home.recent.emptyBody": "Posez une question ci-dessus, ou ouvrez un projet ou une base de connaissances : ce que vous ouvrez apparaît ici.", // lang: fr-ok
  "home.recent.emptyAction": "Parcourir les projets", // lang: fr-ok
  "home.recent.noneFiltered": "Rien de ce type pour le moment.", // lang: fr-ok
  "home.recent.loading": "Chargement de votre activité récente…", // lang: fr-ok
  "home.kind.discussion": "Discussion avec Ask", // lang: fr-ok
  "home.kind.project": "Projet", // lang: fr-ok
  "home.kind.knowledge": "Base de connaissances", // lang: fr-ok
  "home.kind.agent": "Agent IA", // lang: fr-ok
  "home.kind.skill": "Compétence", // lang: fr-ok
  "home.kind.assistant": "Assistant IA", // lang: fr-ok
  "home.untitled": "Nouvelle discussion", // lang: fr-ok
  "home.badge.needsOk": "À valider", // lang: fr-ok
  "home.badge.pinned": "Épinglée", // lang: fr-ok
  "home.col.projects": "Projets", // lang: fr-ok
  "home.col.knowledge": "Connaissances", // lang: fr-ok
  "home.col.all": "Tout", // lang: fr-ok
  "home.col.allAria": "Tout voir : {what}", // lang: fr-ok
  "home.col.automations": "Automatisations", // lang: fr-ok
  "home.col.automationNext": "Prochaine : {when}", // lang: fr-ok
  "home.col.automationLast": "Dernière exécution : {outcome}", // lang: fr-ok
  "home.col.loading": "Chargement…", // lang: fr-ok
  "home.col.noDiscussions": "Aucune discussion pour le moment.", // lang: fr-ok
  "home.col.noProjects": "Aucun projet pour le moment.", // lang: fr-ok
  "home.col.noKnowledge": "Aucune base de connaissances pour le moment.", // lang: fr-ok
  "home.col.projectActive": "{n} en cours", // lang: fr-ok
  "home.col.baseDocs": "{n} documents", // lang: fr-ok
};
