// SPDX-License-Identifier: Apache-2.0
/** English messages of the shared components whose file names start with a to l (ADR 0241). Keys start with `partsA.`; `partsA.fr.ts` holds the same keys. */
export const partsA = {
  "partsA.access.kind.read": "read",
  "partsA.access.kind.write": "write",
  "partsA.access.kind.execute": "execute",
  "partsA.access.kind.network": "network",
  "partsA.access.kind.tool": "tool",
  "partsA.access.kind.other": "other",
  "partsA.access.title": "Access",
  "partsA.access.summary": "{events} events · {refusals} refusals",
  "partsA.access.inferred": "{count} kinds inferred",
  "partsA.access.empty": "No access recorded for this run.",
  "partsA.access.refused": "Refused",
  "partsA.access.noReason": "no reason",
  "partsA.access.kind": "Kind",
  "partsA.access.target": "Target",
  "partsA.access.requests": "Requests",
  "partsA.access.refusedCount": "{count} refused",
  "partsA.access.toolCost": "Catalogue tools: {cost} €",
  "partsA.agentPlan.status.pending": "to do",
  "partsA.agentPlan.status.inProgress": "in progress",
  "partsA.agentPlan.status.completed": "done",
  "partsA.agentPlan.progress": "{done} of {total}",
  "partsA.agentPlan.progressDone": "done",
  "partsA.agentPlan.revision": "Revision {number}",
  "partsA.agentPlan.tasksDone": "Tasks done",
  "partsA.agentPlan.plan": "Agent plan",
  "partsA.agentPlan.removedIn": "removed in revision {revision}",
  "partsA.agentPlan.afterDone": ", after being marked done",
  "partsA.agentPlan.high": "High",
  "partsA.common.attempt": "attempt {attempt}",
  "partsA.common.agent": "agent {agent}",
  "partsA.agentProposal.proposedBy": "Proposed by",
  "partsA.agentProposal.outcome": "outcome: {outcome}",
  "partsA.agentProposal.confidence": "confidence {confidence}",
  "partsA.agentProposal.noRepositoryChange":
    "No change in the repository: this is a proposal to apply. The agent committed nothing and opened no pull request.",
  "partsA.common.files.one": "{count} file",
  "partsA.common.files.many": "{count} files",
  "partsA.artifactValue.patchWithheld": "patch withheld",
  "partsA.artifacts.none":
    "no artifact yet: the steps have not produced any output.",
  "partsA.artifacts.tabs": "artifacts",
  "partsA.artifacts.revision": "revision",
  "partsA.artifacts.download": "download {filename}",
  "partsA.artifacts.export": "Export {name} to {format}",
  "partsA.artifacts.exportFormat.docx": "Word",
  "partsA.artifacts.exportFormat.pptx": "PowerPoint",
  "partsA.artifacts.exportFormat.xlsx": "Excel",
  "partsA.artifacts.producedBy": "Produced by",
  "partsA.artifacts.aStep": "a step",
  "partsA.artifacts.readBy": "read by",
  "partsA.artifacts.refused": "this revision is not shown: {reason}",
  "partsA.artifacts.loading": "loading the content…",
  "partsA.artifacts.readingFile": "Reading the file…",
  "partsA.artifacts.cannotPlay":
    "Your browser cannot play {mediaType}: download the file.",
  "partsA.artifacts.downloadOnly":
    "The console does not open this file; download it to read it.",
  "partsA.artifacts.reading": "reading…",
  "partsA.artifacts.sarifInvalid": "this SARIF report is not valid JSON.",
  "partsA.artifacts.sarifEmpty": "the report has no result.",
  "partsA.artifacts.sarifResults": "sarif results",
  "partsA.artifacts.sarif.level": "level",
  "partsA.artifacts.sarif.rule": "rule",
  "partsA.artifacts.sarif.message": "message",
  "partsA.artifacts.sarif.location": "location",
  "partsA.artifacts.sarif.tool": "tool",
  "partsA.common.refused": "refused",
  "partsA.common.Refused": "Refused",
  "partsA.common.cancel": "Cancel",
  "partsA.confirmation.required": "required",
  "partsA.connectors.savedConnected": "{kind} connector saved: connected",
  "partsA.connectors.savedFailing": "{kind} connector saved: failing, {error}",
  "partsA.connectors.testFailed": "the test failed",
  "partsA.connectors.savedUntested": "{kind} connector saved: not tested yet",
  "partsA.connectors.secretSaved": "{kind}: {field} saved",
  "partsA.connectors.secretCleared": "{kind}: {field} cleared",
  "partsA.connectors.connectionOk": "{kind}: connection OK",
  "partsA.connectors.addConnector": "Add a connector",
  "partsA.common.add": "Add",
  "partsA.contextBreakdown.title": "Context",
  "partsA.contextBreakdown.notMeasurable":
    "Not measurable for this backend: the platform does not see its model calls.",
  "partsA.contextBreakdown.notMeasurableNamed":
    "Not measurable for this backend ({backend}): the platform does not see its model calls.",
  "partsA.contextBreakdown.noCall": "No model call measured yet.",
  "partsA.contextBreakdown.tokens": "tokens",
  "partsA.contextBreakdown.ofWindow": "of {window}",
  "partsA.contextBreakdown.call": "call {call}",
  "partsA.contextBreakdown.freeUnknownLong":
    "Free space unknown: the catalogue does not know this model's window",
  "partsA.contextBreakdown.free": "{free} free",
  "partsA.contextBreakdown.bar": "Context: {sections}",
  "partsA.contextBreakdown.freeUnknown": "free space unknown",
  "partsA.contextBreakdown.freeShare": "free {share}",
  "partsA.contextBreakdown.section": "Section",
  "partsA.contextBreakdown.tokensHeader": "Tokens",
  "partsA.contextBreakdown.ofTheWindow": "Of the window",
  "partsA.contextBreakdown.ofTheTotal": "Of the total",
  "partsA.contextBreakdown.freeSpace": "Free space",
  "partsA.contextBreakdown.unknown": "unknown",
  "partsA.contextBreakdown.note":
    "Split estimated, total exact: the model counted {count} input tokens; the platform estimates each section and scales them to that count.",
  "partsA.contextBreakdown.callsKept": "{count} calls kept for this run.",
  "partsA.contextReduction.title": "context reduction",
  "partsA.contextReduction.onShellOutput": "on shell output",
  "partsA.contextReduction.appliedBy": "applied by {backend}",
  "partsA.contextReduction.notApplied":
    "not applied: {backend} has no hook for it",
  "partsA.contextReduction.endedBeforeAgent":
    "the run ended before its agent started",
  "partsA.contextReduction.compression": "compression",
  "partsA.contextReduction.ran": "ran",
  "partsA.contextReduction.profile": "profile {profile}",
  "partsA.contextReduction.unavailableFailed": "unavailable, stage failed",
  "partsA.contextReduction.unavailableDirect":
    "unavailable, went to the gateway directly",
  "partsA.contextReduction.endedBefore": "the run ended before it started",
  "partsA.contextReduction.removed": "{removed} tokens removed of {before}",
  "partsA.contextReduction.savings":
    "{compressed} of {requests} model requests compressed · {retrievals} original(s) asked back · headroom's own count, before the gateway: the cost is the gateway's",
  "partsA.costGraph.chart": "Cost per day, {count} days",
  "partsA.costGraph.chartPeak":
    "Cost per day, {count} days: highest {amount} on {day}",
  "partsA.costGraph.bar": "{day} — {amount} ({runs} runs)",
  "partsA.costGraph.asTable": "As a table",
  "partsA.costGraph.table": "Cost per day",
  "partsA.costGraph.day": "Day",
  "partsA.costGraph.cost": "Cost",
  "partsA.costGraph.runs": "Runs",
  "partsA.crossBackend.eyebrow": "Review",
  "partsA.crossBackend.title": "Cross-backend review",
  "partsA.crossBackend.required": "required by the policy",
  "partsA.crossBackend.what": "the cross-backend review",
  "partsA.crossBackend.since": "Since {date}",
  "partsA.crossBackend.other": "Reviewed by another backend",
  "partsA.crossBackend.same": "Reviewed by the same backend",
  "partsA.crossBackend.caught.one": "{caught} caught out of {reviews} review",
  "partsA.crossBackend.caught.many": "{caught} caught out of {reviews} reviews",
  "partsA.crossBackend.backends": "Backends:",
  "partsA.crossBackend.noReview": "No review yet",
  "partsA.dataHandling.unknown": "unknown",
  "partsA.dataHandling.days": "{count} days",
  "partsA.dataHandling.yes": "yes",
  "partsA.dataHandling.no": "no",
  "partsA.dataHandling.declared":
    "Tranibor knows this backend as: retention {retention}, reuse {reuse}, region {region}. Your declaration can only be stricter, and it must name the terms it comes from. An unknown value fails every bound that reads it.",
  "partsA.dataHandling.retention": "Query retention (days)",
  "partsA.dataHandling.notDeclared": "Not declared (unknown)",
  "partsA.dataHandling.reuse": "Queries reused (to train, rank or re-index)",
  "partsA.dataHandling.No": "No",
  "partsA.dataHandling.Yes": "Yes",
  "partsA.dataHandling.region": "Region where queries are processed",
  "partsA.dataHandling.regionPlaceholder": "Not declared (unknown), e.g. eu",
  "partsA.dataHandling.terms": "Terms reference",
  "partsA.dataHandling.termsRequired": "(required once anything is declared)",
  "partsA.dataHandling.termsPlaceholder": "Contract ref, section, or dated URL",
  "partsA.diffView.note.noPatch":
    "The SCM gives no text for this file: empty, binary, or too large.",
  "partsA.diffView.note.cut":
    "Cut: the diff of this branch is larger than the platform keeps.",
  "partsA.diffView.note.withheld":
    "Withheld: a secret was detected in this file.",
  "partsA.diffView.fileCut":
    "Only the first {max} lines are drawn: download the diff to read the rest.",
  "partsA.diffView.status.added": "Added",
  "partsA.diffView.status.removed": "Removed",
  "partsA.diffView.status.renamed": "Renamed",
  "partsA.diffView.outOfScope": "Out of scope",
  "partsA.diffView.empty": "This diff is empty.",
  "partsA.diffView.withheld":
    "The patch of a file is withheld when it holds what looks like a secret ({files}): only its name and counters are kept.",
  "partsA.diffView.truncated":
    "This diff is larger than the platform keeps: the files that did not fit are listed without their patch.",
  "partsA.diffView.notShown": "This diff is not shown: {reason}",
  "partsA.diffView.loading": "Loading the diff…",
  "partsA.docsLink.learnMore": "Learn more",
  "partsA.docsLink.newTab": "documentation, opens in a new tab",
  "partsA.docsLink.helpTitle": "Documentation (opens in a new tab)",
  "partsA.docsLink.help": "Help",
  "partsA.edition.feature.multiOrg":
    "several organisations on one installation",
  "partsA.edition.feature.saml": "SAML sign-in, per organisation",
  "partsA.edition.feature.scim": "SCIM provisioning of users and groups",
  "partsA.edition.feature.sessionRevocation": "server-side session revocation",
  "partsA.edition.feature.freshAuthentication":
    "a fresh-authentication policy per organisation",
  "partsA.edition.feature.caps":
    "monthly spend and concurrency caps per organisation",
  "partsA.edition.feature.quota": "a Kubernetes quota per project namespace",
  "partsA.edition.feature.suspension": "suspending an organisation",
  "partsA.edition.feature.export": "exporting an organisation",
  "partsA.edition.feature.deletion": "deleting an organisation",
  "partsA.edition.feature.platformAdmins": "platform administrators",
  "partsA.edition.feature.theme": "a custom look per instance and organisation",
  "partsA.edition.publishedByTitle":
    "Enterprise edition, published by {publisher}",
  "partsA.edition.communityTitle":
    "Community edition: the open-source platform",
  "partsA.edition.enterprise": "Enterprise edition",
  "partsA.edition.community": "Community edition",
  "partsA.edition.edition": "Edition",
  "partsA.edition.publishedBy": "published by {publisher}",
  "partsA.edition.core": "core",
  "partsA.edition.version": "version",
  "partsA.edition.enterpriseFeatures": "Enterprise features",
  "partsA.edition.communityCore":
    "This installation runs the community core: one organisation. The enterprise edition adds:",
  "partsA.edition.whatItAdds": "What the enterprise edition adds",
  "partsA.edition.footerText":
    "A ticket goes in, a controlled production release comes out.",
  "partsA.edition.versionInformation": "the version information",
  "partsA.edition.deployedVersion": "Deployed version",
  "partsA.edition.product": "Product",
  "partsA.edition.coreRow": "Core",
  "partsA.edition.licence": "licence",
  "partsA.edition.editionVersion": "Edition version",
  "partsA.edition.publisher": "Publisher",
  "partsA.edition.editionLicence": "Edition licence",
  "partsA.edition.buildRevision": "Build revision",
  "partsA.edition.notRecorded": "not recorded",
  "partsA.edition.links": "Links",
  "partsA.edition.sourceRepository": "Source repository",
  "partsA.edition.documentation": "Documentation",
  "partsA.edition.copyForSupport": "Copy for support",
  "partsA.edition.copied": "Copied.",
  "partsA.edition.copyFailed":
    "Could not copy: select the values above instead.",
  "partsA.edition.about": "About",
  "partsA.evalMatrix.backend": "Backend",
  "partsA.evalMatrix.model": "Model",
  "partsA.evalMatrix.validated": "Validated",
  "partsA.evalMatrix.success": "Success",
  "partsA.evalMatrix.medianCost": "Median cost",
  "partsA.evalMatrix.memory": "Memory",
  "partsA.evalMatrix.context": "Context",
  "partsA.evalMatrix.tokensInTitle": "input tokens, cache reads included",
  "partsA.evalMatrix.tokensIn": "Tokens in",
  "partsA.evalMatrix.cacheRead": "Cache read",
  "partsA.evalMatrix.cacheWriteTitle":
    "input tokens written to the cache, dearer than a fresh one",
  "partsA.evalMatrix.cacheWrite": "Cache write",
  "partsA.evalMatrix.tokensOut": "Tokens out",
  "partsA.evalMatrix.turns": "Turns",
  "partsA.evalMatrix.with": "With",
  "partsA.evalMatrix.without": "Without",
  "partsA.evidence.typing": "typing",
  "partsA.evidence.testsNotRun": "{run} run, {notRun} not runnable here",
  "partsA.evidence.coverage": "coverage",
  "partsA.evidence.title": "Evidence",
  "partsA.evidence.empty": "No evidence recorded.",
  "partsA.evidence.fact": "{name}: {value}",
  "partsA.gettingStarted.state.done": "done",
  "partsA.gettingStarted.state.check": "to check",
  "partsA.gettingStarted.state.todo": "to do",
  "partsA.gettingStarted.title": "Getting started",
  "partsA.gettingStarted.progress": "{done} of {total} done",
  "partsA.gettingStarted.fix": "Fix",
  "partsA.githubRepo.install": "Install on GitHub",
  "partsA.githubRepo.linkFailed": "the install link could not be made",
  "partsA.githubRepo.placeholder": "owner/repo",
  "partsA.githubRepo.noApp":
    "This deployment has no GitHub App: type the repository as owner/repo.",
  "partsA.githubRepo.notInstalledOn":
    "The Tranibor App is not installed on {owner} for this organisation.",
  "partsA.githubRepo.pickInstead": "Pick from the list instead",
  "partsA.githubRepo.selected": "Selected:",
  "partsA.githubRepo.notInstalled":
    "The Tranibor App is not installed on any GitHub account of this organisation.",
  "partsA.githubRepo.refresh": "Refresh",
  "partsA.githubRepo.search": "Search repositories",
  "partsA.githubRepo.matches": "Matches",
  "partsA.githubRepo.private": "private",
  "partsA.githubRepo.public": "public",
  "partsA.githubRepo.noMatch": "No repository matches.",
  "partsA.githubRepo.typeInstead": "Type it instead",
  "partsA.githubRepo.typeUrl": "Enter a URL (GitLab, Azure DevOps…)",
  "partsA.githubRepo.anotherAccount": "Install on another account",
  "partsA.glossary.agent.term": "Agent",
  "partsA.glossary.agent.definition":
    "does the work of a workflow step: instructions, a model, the skills it carries and the tools it may call. An internal agent runs in Tranibor, under a budget; an external agent is an AI client registered here, whose calls carry its name and limits.",
  "partsA.glossary.skill.term": "Skill",
  "partsA.glossary.skill.definition":
    "know-how an agent carries — a SKILL.md and its files. A skill grants no right.",
  "partsA.glossary.connector.term": "Connector",
  "partsA.glossary.connector.definition":
    "an installed instance of a system Tranibor reaches OUT to: a directory, a device fleet, an MCP server. Each operation is allowed, needs an approval, or is forbidden. A catalogue lists what the platform offers (MCP servers, connector types); installing one from it makes a connector. A project's delivery tools — tracker, repository, CI, deployment — are set in the project's settings.",
  "partsA.glossary.client.term": "Client",
  "partsA.glossary.client.definition":
    "an AI assistant that reaches IN to Tranibor through its MCP door — Claude Code, Cursor, ChatGPT — with its human's access token: their rights, never more, fewer once registered as an external agent. It never decides.",
  "partsA.glossary.summary":
    "How agents, skills, connectors and clients fit together",
  "partsA.glossary.flow": "How a request flows",
  "partsA.glossary.step1": "A client or a tracker opens a work item",
  "partsA.glossary.step2": "Its workflow hands each step to an agent",
  "partsA.glossary.step3": "The agent calls connectors under the policy",
  "partsA.glossary.step4": "A person approves what the policy asks",
  "partsA.glossary.supplier":
    "A supplier's agent that you call over MCP is a connector (an MCP server), not an agent of your registry.",
  "partsA.gates.title": "Gates",
  "partsA.gates.summary": "{count} evaluated · {refused} refused",
  "partsA.gates.empty":
    "No gate evaluated on this run (the transition declares none, or the stage did not complete).",
  "partsA.gates.pending": "Pending",
  "partsA.gates.passed": "Passed",
  "partsA.gates.refused": "Refused",
  "partsA.imported.title":
    "Imported from a demonstration history: no agent ran it and nothing measured it; its cost counts in no budget and no agent metric.",
  "partsA.imported.label": "Imported",
  "partsA.levelBadge.rank": "{label}, {position} of {total}",
  "partsA.liveLog.filterLabel": "Filter the journal",
  "partsA.liveLog.filterPlaceholder": "Filter (permission, dod, result…)",
  "partsA.liveLog.events.one": "{count} event",
  "partsA.liveLog.events.many": "{count} events",
  "partsA.liveLog.time": "Time",
  "partsA.liveLog.event": "Event",
  "partsA.liveLog.detail": "Detail",
  "partsA.liveLog.denied": "Denied",
  "partsA.liveLog.allowed": "Allowed",
  "partsA.liveLog.refused": "Refused",
  "partsA.liveLog.thinking": "(thinking) {text}",
  "partsA.liveLog.plan": "Plan · {done} of {total} done",
  "partsA.knowledgeAccess.saved": "Access saved",
  "partsA.knowledgeAccess.title": "Access",
  "partsA.knowledge.open": "Open",
  "partsA.knowledge.restricted": "Restricted",
  "partsA.knowledgeAccess.whoReads": "Who reads it:",
  "partsA.knowledgeAccess.you": "you: {role}",
  "partsA.knowledgeAccess.ownedBy":
    "This base is owned by project {project}, whose owners are owners of this base.",
  "partsA.knowledgeAccess.restrictedLabel":
    "Restricted: only the people granted a role below read it, and a run is served it only for a work item one of them started",
  "partsA.knowledgeAccess.cannotWiden":
    "Only an organisation administrator, or an owner of the project that owns this base, changes who it is served to or restricts it.",
  "partsA.knowledgeAccess.noGrants":
    "No grant yet: the reach above decides who reads it, and its owners feed it.",
  "partsA.knowledgeAccess.who": "Who",
  "partsA.knowledgeAccess.role": "Role",
  "partsA.knowledgeAccess.pending": "waiting for sign-in",
  "partsA.knowledgeAccess.roleOf": "Role of {name}",
  "partsA.knowledgeAccess.removeNamed": "Remove {name}",
  "partsA.knowledgeAccess.remove": "Remove",
  "partsA.knowledgeAccess.grantTo": "Grant to",
  "partsA.knowledgeAccess.kind.user": "a member",
  "partsA.knowledgeAccess.kind.email": "an e-mail",
  "partsA.knowledgeAccess.kind.group": "a group",
  "partsA.knowledgeAccess.kind.project": "a project",
  "partsA.knowledgeAccess.member": "Member",
  "partsA.knowledgeAccess.chooseMember": "Choose a member",
  "partsA.knowledgeAccess.project": "Project",
  "partsA.knowledgeAccess.chooseProject": "Choose a project",
  "partsA.knowledgeAccess.email": "E-mail",
  "partsA.knowledgeAccess.group": "Group",
  "partsA.knowledgeAccess.chooseGroup": "Choose a group",
  "partsA.knowledgeAccess.save": "Save access",
  "partsA.knowledgeAccess.projectGrant":
    "A project grant covers that project's own members, not everyone with an organisation role. An e-mail with no member yet waits for that person.",
  "partsA.knowledgeAccess.ownersOnly":
    "Who holds a role is shown to the owners of this base.",
  "partsA.knowledgeBase.loadingIndex": "Loading the index…",
  "partsA.knowledgeBase.filter.all": "All",
  "partsA.knowledgeBase.filter.ready": "Ready",
  "partsA.knowledgeBase.filter.working": "Converting",
  "partsA.knowledgeBase.filter.failed": "Failed",
  "partsA.knowledgeBase.uploaded": "{filename}: {status}",
  "partsA.knowledgeBase.uploadFailed": "{name}: {reason}",
  "partsA.knowledgeBase.reading": "Reading the knowledge base…",
  "partsA.knowledgeBase.principlesSkill": "Principles skill",
  "partsA.knowledgeBase.review": "Review",
  "partsA.knowledgeBase.principlesHelp":
    "A skill of short principles distilled from the documents, each citing its source, for agents to load.",
  "partsA.knowledge.distill": "Distill",
  "partsA.knowledgeBase.documents": "Documents",
  "partsA.knowledgeBase.downloadTitle":
    "The base as an Open Knowledge Format bundle: one markdown file per document, with its header",
  "partsA.knowledgeBase.download": "Download (OKF)",
  "partsA.knowledgeBase.upload": "Upload documents",
  "partsA.knowledgeBase.toUpload": "Documents to upload",
  "partsA.knowledgeBase.formats":
    "Office, PDF, HTML, markdown or text, converted in the background; the scanned pages of a PDF are read once OCR is on for the base.",
  "partsA.knowledgeBase.readOnly":
    "You can read this knowledge base but not change it.",
  "partsA.knowledgeBase.noDocument": "No document yet",
  "partsA.knowledgeBase.uploadOrAdd":
    "Upload files above, or add a source in the Sources tab.",
  "partsA.knowledgeBase.nobodyAdded": "Nobody has added a document yet.",
  "partsA.knowledgeBase.searchByName": "Search documents by name",
  "partsA.knowledgeBase.searchPlaceholder": "Title or file name",
  "partsA.knowledgeBase.filterByStatus": "Filter documents by status",
  "partsA.knowledgeBase.readingDocuments": "Reading the documents…",
  "partsA.knowledgeBase.noMatch": "No document matches “{search}”",
  "partsA.knowledgeBase.noneInState": "No document in this state",
  "partsA.knowledgeBase.document": "Document",
  "partsA.knowledgeBase.status": "Status",
  "partsA.knowledgeBase.uploadedAt": "Uploaded",
  "partsA.knowledgeBase.atSource": "at the source",
  "partsA.knowledge.cut": "Cut: {reason}",
  "partsA.knowledgeBase.convertAgain": "Convert again",
  "partsA.knowledgeBase.delete": "Delete",
  "partsA.knowledgeBase.shown": "{count} shown",
  "partsA.knowledgeBase.ofTotal": "of {total}",
  "partsA.knowledgeBase.more": "More",
  "partsA.knowledgeBase.close": "Close",
  "partsA.knowledgeBase.readingDocument": "reading…",
  "partsA.knowledgeBase.notConverted": "not converted ({status})",
  "partsA.knowledgeBase.sections": "Sections of {name}",
  "partsA.knowledgeBase.tab.overview": "Overview",
  "partsA.knowledgeBase.tab.documents": "Documents",
  "partsA.knowledgeBase.tab.sources": "Sources",
  "partsA.knowledgeBase.tab.quality": "Quality",
  "partsA.knowledgeBase.tab.index": "Index",
  "partsA.knowledgeBase.tab.access": "Access",
  "partsA.knowledgeProperties.edit": "Edit details",
  "partsA.knowledgeProperties.name": "Name",
  "partsA.knowledgeProperties.slugHint": "Its address, {slug}, does not change.",
  "partsA.knowledgeProperties.description": "Description",
  "partsA.knowledgeProperties.descriptionHint": "What the base holds and when to use it, in a sentence or two. Leave it empty for none.",
  "partsA.knowledgeProperties.save": "Save",
  "partsA.knowledgeProperties.cancel": "Cancel",
  "partsA.knowledgeProperties.noDescription": "No description.",
  "partsA.knowledgeDistill.notPriced": "not priced",
  "partsA.knowledgeDistill.stop": "Stop",
  "partsA.knowledgeDistill.relaunch": "Relaunch",
  "partsA.knowledgeDistill.run": "Distillation run",
  "partsA.knowledgeDistill.startedBy": "started by {who}",
  "partsA.knowledgeDistill.stoppedBy": "stopped by {who}",
  "partsA.knowledgeDistill.estimate": "Distillation estimate",
  "partsA.knowledgeDistill.reads": "Reads",
  "partsA.knowledgeDistill.readsValue":
    "{characters} characters (≈ {tokens} tokens)",
  "partsA.knowledgeDistill.partsAndCalls": "Parts and calls",
  "partsA.knowledgeDistill.parts.one": "{count} part",
  "partsA.knowledgeDistill.parts.many": "{count} parts",
  "partsA.knowledgeDistill.calls.one": "{count} model call",
  "partsA.knowledgeDistill.calls.many": "{count} model calls",
  "partsA.knowledgeDistill.model": "Model",
  "partsA.knowledgeDistill.cost": "Estimated cost",
  "partsA.knowledgeDistill.stopsAboveCap":
    "The run stops, and publishes nothing, if it would spend more than {amount}.",
  "partsA.knowledgeDistill.stopsAboveBudget":
    "The run stops, and publishes nothing, if it would spend more than the platform budget of {amount}.",
  "partsA.knowledgeDistill.leaveOut": "Leave out",
  "partsA.knowledgeDistill.characters": "{count} characters",
  "partsA.knowledgeDistill.start": "Start distillation",
  "partsA.knowledgeIndex.title": "Index",
  "partsA.knowledgeIndex.reindex": "Reindex",
  "partsA.knowledgeIndex.state":
    "{documents} document(s) in {chunks} chunks · {mode}",
  "partsA.knowledgeIndex.notIndexed": "Not indexed",
  "partsA.knowledgeIndex.searchLabel": "Search the knowledge base",
  "partsA.knowledgeIndex.searchPlaceholder":
    "which TLS version is required in transit?",
  "partsA.knowledgeIndex.search": "Search",
  "partsA.knowledgeIndex.nothing": "Nothing matches",
  "partsA.knowledgeIndex.top": "top of the document",
  "partsA.knowledgeIndex.draft": "draft",
  "partsA.knowledgeIndex.stale": "out of date",
  "partsA.knowledgeIndex.evalSet": "Eval set",
  "partsA.knowledgeIndex.recall": "recall@{k}:",
  "partsA.knowledgeIndex.firstHit": "first hit right:",
  "partsA.knowledgeIndex.rightSection": "right section:",
  "partsA.knowledgeIndex.expected": "— expected {documents}",
  "partsA.knowledgeIndex.found": "found",
  "partsA.knowledgeIndex.notFound": "not found",
  "partsA.knowledgeIndex.got": "; got {documents}",
  "partsA.knowledgeIndex.gotNothing": "nothing",
  "partsA.knowledgeIndex.help":
    "One question per line: question | expected document, another | optional section > subsection",
  "partsA.knowledgeIndex.save": "Save",
  "partsA.knowledgeIndex.measure": "Measure recall",
  "partsA.knowledgeOverview.status": "Status",
  "partsA.knowledgeOverview.documentsReady": "Documents ready",
  "partsA.knowledgeOverview.usedBy": "Who uses it",
  "partsA.knowledgeOverview.agents": "Agents that read it",
  "partsA.knowledgeOverview.notReported": "Not reported by this server.",
  "partsA.knowledgeOverview.noAgent": "No agent reads it yet",
  "partsA.knowledgeOverview.nameIt":
    "Name it in an agent's knowledge to use it:",
  "partsA.knowledgeOverview.openAgents": "open the agents",
  "partsA.knowledgeOverview.servedOnlyVia":
    "A run is served this base only when its agent names it. A direct conversation with an agent is not.",
  "partsA.knowledgeOverview.servedRuns": "Runs it may be served to",
  "partsA.knowledgeOverview.readers": "People who read it",
  "partsA.knowledgeOverview.howRunsRead": "How runs read it",
  "partsA.knowledgeOverview.servingMode": "Serving mode",
  "partsA.knowledgeOverview.servingModeLabel": "serving mode",
  "partsA.knowledgeOverview.current": "current",
  "partsA.knowledgeOverview.index": "Index: {line}",
  "partsA.knowledgeRefresh.legend": "Refresh",
  "partsA.knowledgeRefresh.sync": "Sync",
  "partsA.knowledgeRefresh.modeLabel": "refresh mode",
  "partsA.knowledgeRefresh.mode.hours": "every N hours",
  "partsA.knowledgeRefresh.mode.minutes": "every N minutes",
  "partsA.knowledgeRefresh.mode.daily": "every day",
  "partsA.knowledgeRefresh.mode.weekdays": "every weekday (Mon–Fri)",
  "partsA.knowledgeRefresh.mode.weekly": "on chosen days of the week",
  "partsA.knowledgeRefresh.mode.monthly": "once a month",
  "partsA.knowledgeRefresh.mode.cron": "custom cron expression",
  "partsA.knowledgeRefresh.mode.manual": "manually only",
  "partsA.knowledgeRefresh.minutes": "Minutes (at least 5)",
  "partsA.knowledgeRefresh.minutesLabel": "interval in minutes",
  "partsA.knowledgeRefresh.hours": "Hours",
  "partsA.knowledgeRefresh.hoursLabel": "interval in hours",
  "partsA.knowledgeRefresh.oncePerDay": "24 (once a day)",
  "partsA.knowledgeRefresh.oncePerWeek": "168 (once a week)",
  "partsA.knowledgeRefresh.dayOfMonth": "Day of the month",
  "partsA.knowledgeRefresh.dayOfMonthLabel": "day of the month",
  "partsA.knowledgeRefresh.at": "At",
  "partsA.knowledgeRefresh.timeOfDay": "time of day",
  "partsA.knowledgeRefresh.cron": "Cron (minute hour day month weekday)",
  "partsA.knowledgeRefresh.cronLabel": "cron expression",
  "partsA.knowledgeRefresh.timeZone": "Time zone",
  "partsA.knowledgeRefresh.timeZoneLabel": "time zone",
  "partsA.knowledgeRefresh.days": "days of the week",
  "partsA.knowledgeRefresh.syncs": "Syncs {when}",
  "partsA.knowledgeRefresh.zoneTime": "{zone} time",
  "partsA.knowledgeRefresh.pickDay":
    "Pick at least one day (Monday otherwise).",
  "partsA.knowledgeSources.kind.sharepoint": "SharePoint / OneDrive",
  "partsA.knowledgeSources.kind.confluence": "Confluence space or page tree",
  "partsA.knowledgeSources.kind.web": "web site",
  "partsA.knowledgeSources.kind.git": "git repository",
  "partsA.knowledgeSources.kind.mcp": "MCP server's resources",
  "partsA.knowledgeSources.option.web": "web site (https, same host)",
  "partsA.knowledgeSources.option.git": "git repository (https)",
  "partsA.knowledgeSources.option.mcp":
    "MCP server's resources (a data platform, a catalogue…)",
  "partsA.knowledgeSources.githubApp":
    "through the platform's GitHub App: private repositories too",
  "partsA.knowledgeSources.publicWeb": "the public web",
  "partsA.knowledgeSources.publicRepository": "a public repository",
  "partsA.knowledgeSources.noConnector": "no connector: {what}",
  "partsA.knowledgeSources.viaConnector": "via connector",
  "partsA.knowledgeSources.connectorUnreadable":
    "Only the organisation's members with access to its connectors can open it",
  "partsA.knowledgeSources.noLongerDeclared": "(no longer declared)",
  "partsA.knowledgeSources.title": "Sources",
  "partsA.knowledgeSources.syncAll": "Sync all now",
  "partsA.knowledgeSources.addSource": "Add a source",
  "partsA.knowledgeSources.none":
    "No source: the documents come from uploads only.",
  "partsA.knowledgeSources.synced": "Synced {when}",
  "partsA.knowledgeSources.notSynced": "Not synced yet",
  "partsA.knowledgeSources.documents": "{count} document(s)",
  "partsA.knowledgeSources.syncNow": "Sync now",
  "partsA.knowledgeSources.editRefresh": "Edit refresh",
  "partsA.knowledgeSources.removeNamed": "Remove {name}",
  "partsA.knowledgeSources.remove": "Remove",
  "partsA.knowledgeSources.applyAll": "apply to all sources",
  "partsA.knowledgeSources.saveRefresh": "Save refresh",
  "partsA.knowledgeSources.gesture": "Add the {kind} source {name}",
  "partsA.knowledgeSources.reason": "the {kind} knowledge source {name}",
  "partsA.knowledgeSources.kindLabel": "Kind",
  "partsA.knowledgeSources.sourceKind": "source kind",
  "partsA.knowledgeSources.noConnectorYet": "no connector yet",
  "partsA.knowledgeSources.setUpConnector": "Set up the connector",
  "partsA.knowledgeSources.name": "Name",
  "partsA.knowledgeSources.sourceName": "source name",
  "partsA.knowledgeSources.connector": "Connector",
  "partsA.knowledgeSources.connectorOf": "{kind} connector",
  "partsA.knowledgeSources.connectorPick": "{kind} connector…",
  "partsA.knowledgeSources.noKindConnector":
    "This organisation has no {what} connector yet: this kind cannot sync until an administrator",
  "partsA.knowledgeSources.declareA": "declares a {what} connector",
  "partsA.knowledgeSources.declareAn": "declares an {what} connector",
  "partsA.knowledgeSources.site": "site or drive id",
  "partsA.knowledgeSources.sitePlaceholder": "site id, or drive id (b!…)",
  "partsA.knowledgeSources.folder": "folder",
  "partsA.knowledgeSources.folderPlaceholder": "folder (optional)",
  "partsA.knowledgeSources.excludedPathsLabel": "excluded paths",
  "partsA.knowledgeSources.excludedPlaceholder":
    "excluded paths: /Archive/*, /*DO NOT USE*",
  "partsA.knowledgeSources.sharepointHelp":
    "SharePoint reads the sites granted to its application ({scope}), or what its connector's service account may read.",
  "partsA.knowledgeSources.uriPrefix": "URI prefix (optional)",
  "partsA.knowledgeSources.uriPrefixLabel": "uri prefix",
  "partsA.knowledgeSources.mediaTypes": "Media types (optional)",
  "partsA.knowledgeSources.mediaTypesLabel": "media types",
  "partsA.knowledgeSources.mcpHelp":
    "Reads the resources the server lists, under the connector's own credential: everything it can read under the prefix becomes readable by everyone this base is open to. A resource the server no longer lists leaves the base at the next sync.",
  "partsA.knowledgeSources.spaceKey": "space key",
  "partsA.knowledgeSources.spaceKeyPlaceholder": "space key (ENG)",
  "partsA.knowledgeSources.pageIds": "page ids",
  "partsA.knowledgeSources.pageIdsPlaceholder":
    "page ids or page URLs, comma separated (optional, up to 50)",
  "partsA.knowledgeSources.subPages": "and its sub-pages",
  "partsA.knowledgeSources.attachments":
    "include attachments (pdf, docx, pptx, xlsx, md, txt)",
  "partsA.knowledgeSources.confluenceHelp":
    "A Confluence source mirrors everything the connector's account can read in the space: it becomes readable by everyone this base is open to. The page id is the number in the page's URL ({path}).",
  "partsA.knowledgeSources.startAddress": "Start address",
  "partsA.knowledgeSources.repositoryAddress": "Repository address",
  "partsA.knowledgeSources.url": "url",
  "partsA.knowledgeSources.pageOnly": "This page only (no links followed)",
  "partsA.knowledgeSources.depth": "Link depth (0–5)",
  "partsA.knowledgeSources.depthLabel": "crawl depth",
  "partsA.knowledgeSources.maxPages": "Pages at most (1–500)",
  "partsA.knowledgeSources.maxPagesLabel": "max pages",
  "partsA.knowledgeSources.linkedDocuments":
    "Include linked documents (PDF, Word, PowerPoint, Excel)",
  "partsA.knowledgeSources.excludedPaths": "Excluded paths",
  "partsA.knowledgeSources.advanced":
    "Advanced: authentication and HTTP headers",
  "partsA.knowledgeSources.signedInThrough": "signed in through {connector}",
  "partsA.knowledgeSources.anonymous": "anonymous",
  "partsA.knowledgeSources.ref": "ref",
  "partsA.knowledgeSources.refPlaceholder": "branch or commit",
  "partsA.knowledgeSources.paths": "paths",
  "partsA.knowledgeSources.gitConnector": "git connector",
  "partsA.knowledgeSources.publicNoConnector":
    "public repository (no connector)",
  "partsA.knowledgeSources.declareFirst":
    "Declare a connector of this kind first",
  "partsA.knowledgeSources.add": "Add source",
  "partsA.knowledgeSources.authentication": "Authentication",
  "partsA.knowledgeSources.webConnector": "web connector",
  "partsA.knowledgeSources.anonymousPublic": "anonymous (public site)",
  "partsA.knowledgeSources.setUpLogin": "Set up a login connector",
  "partsA.knowledgeSources.loginHelp":
    "A site behind a login is read with a {bearer}, {basic} or a {header} (an API key, a session cookie). An organisation administrator declares it once as a {type} connector, where it is a secret pinned to the site's host: it is never sent anywhere else.",
  "partsA.knowledgeSources.bearerToken": "bearer token",
  "partsA.knowledgeSources.namedHeader": "named header",
  "partsA.knowledgeSources.declareLogin": "declare a login connector",
  "partsA.knowledgeSources.headers": "Extra HTTP headers, one per line",
  "partsA.knowledgeSources.headersLabel": "http headers",
  "partsA.knowledgeSources.secretHeader":
    "{names} looks like a credential: it would be stored in the clear, so the API refuses it here. Put it in a login connector.",
  "partsA.knowledgeExternal.title": "External index",
  "partsA.knowledgeExternal.intro":
    "This base is a window on an index your organisation runs. The platform holds none of its documents and never writes to the index; the index decides, document by document, what each person sees.",
  "partsA.knowledgeExternal.noControls":
    "There is nothing to upload, sync, reindex, distil or evaluate here: the index is filled elsewhere.",
  "partsA.knowledgeExternal.whereTitle": "Where it points",
  "partsA.knowledgeExternal.connector": "Connector",
  "partsA.knowledgeExternal.project": "Project in the index",
  "partsA.knowledgeExternal.sources": "Sources",
  "partsA.knowledgeExternal.containers": "Containers",
  "partsA.knowledgeExternal.everyone": "Everyone principal",
  "partsA.knowledgeExternal.all": "all",
  "partsA.knowledgeExternal.none": "none",
  "partsA.knowledgeExternal.statsTitle": "What the index holds",
  "partsA.knowledgeExternal.documents": "Documents",
  "partsA.knowledgeExternal.sections": "Sections",
  "partsA.knowledgeExternal.restricted": "Restricted documents",
  "partsA.knowledgeExternal.lastIngest": "Last ingest",
  "partsA.knowledgeExternal.never": "never",
  "partsA.knowledgeExternal.unknown": "not reported",
  "partsA.knowledgeExternal.error":
    "The index did not answer as it should: {error}",
  "partsA.knowledgeExternal.editTitle": "Change what it points at",
  "partsA.knowledgeExternal.save": "Save",
  "partsA.knowledgeExternal.saved": "Saved.",
  "partsA.knowledgeExternal.readOnly":
    "Only someone who may widen the base's reach can change where it points.",
  "partsA.knowledgeExternal.badge": "External index",
  "partsA.knowledgeExternal.connectorDeleted":
    "{name} (not found among the connectors)",
  "partsA.knowledgeIndex.unavailable":
    "Incomplete result: the index of {bases} did not answer, so its passages are missing. This is not proof that the knowledge is silent. Try again later.",
  "partsA.knowledgeIndex.lexicalOnly":
    "Ranked by words alone: the semantic ranking was unavailable for this search (the question could not be embedded, or the base waits for a reindex).",
  "partsA.knowledgeIndex.embeddingRefused":
    "The embedding model is not allowed for this base, so no document can be indexed and the base will answer nothing: {reason}",
  "partsA.knowledgeIndex.indexFailed":
    "{count} document(s) could not be indexed and are not searchable. Their reason is in the documents list; once it is fixed, reindex the base.",
  "partsA.knowledgeIndex.noPassages":
    "This base holds no passages: nothing can be found in it, so the recall below does not measure its quality.",
  "partsA.knowledgeIndex.toReindex":
    "To reindex: this base's passages were embedded by another model than the one the deployment uses now, so its search ranks them by their words alone. Reindex it to compare them by meaning again.",
  "partsA.knowledgeIndex.atSource": "Open at the source",
  "partsA.knowledgeIndex.sourceAddress": "Source: {url}",
  "partsA.knowledgeIndex.language": "Search language",
  "partsA.knowledgeIndex.languageHelp":
    "A built-in base finds other forms of a word in its language. Changing it re-indexes the base's passages in the background.",
  "partsA.knowledgeIndex.languageSave": "Change language",
  "partsA.knowledgeIndex.languageReindex":
    "Re-indexing in the background: results may change for a moment.",
  "partsA.knowledgeOcr.title":
    "Reading scanned pages (OCR)",
  "partsA.knowledgeOcr.help":
    "A PDF page without a text layer (a scan, a slide whose text was drawn as shapes) is read by a model, page by page, once OCR is on. The text read is marked as such in the document and in every citation. Off by default.",
  "partsA.knowledgeOcr.enabled":
    "Read the pages without text of this base's PDFs",
  "partsA.knowledgeOcr.model":
    "Model",
  "partsA.knowledgeOcr.localHint":
    "The platform's own: runs in the API, sends nothing anywhere, costs nothing.",
  "partsA.knowledgeOcr.gatewayHint":
    "A gateway model: paid, it receives each page as an image, under the base's data class. An administrator's to choose.",
  "partsA.knowledgeOcr.maxPages":
    "Pages read per document, at most",
  "partsA.knowledgeOcr.maxUsd":
    "Budget per month (US dollars)",
  "partsA.knowledgeOcr.estimate":
    "Estimate",
  "partsA.knowledgeOcr.save":
    "Save OCR",
  "partsA.knowledgeOcr.estimated":
    "{pages} pages to read in {documents} documents with {model} ({cached} already read, {over} past the cap): about {cost}.",
  "partsA.knowledgeOcr.saved":
    "Saved: the documents with pages to read are converted again in the background.",
  "partsA.knowledgeOcr.readBy":
    "Pages {pages} of {total} read by OCR ({model}), not taken from the file.",
  "partsA.knowledgeOcr.unread":
    "Pages {pages} hold no text layer and were not read: the warnings say why.",
  "partsA.knowledgeOcr.readAgainWith":
    "Read the pages again with",
  "partsA.knowledgeOcr.baseModel":
    "The base's model",
  "partsA.knowledgeOcr.readAgain":
    "Read again",
  "partsA.picker.suggestions": "Suggestions",
  "partsA.picker.loading": "Loading…",
  "partsA.picker.failed": "The list could not be read.",
  "partsA.picker.nothing": "Nothing matches.",
  "partsA.picker.more": "More matches exist: type to narrow the list.",
  "partsA.picker.useTyped": "Use “{text}”",
  "partsA.picker.remove": "Remove {name}",
  "partsA.picker.unknownGroup":
    "Not a group of the organisation. Keep it only if your identity provider sends it.",
  "partsA.picker.noGroup":
    "The organisation has no group yet. Type one that your identity provider sends.",
  "partsA.picker.unknownMember": "Not a member of the organisation",
  "partsA.picker.noProjectHasGroup":
    "No project has this group: the operation would be closed to every project.",
  "partsA.picker.noProjectGroup":
    "No project has a group yet. Leave empty to open it to every project.",
  "partsA.knowledgeHealth.title":
    "Health",
  "partsA.knowledgeHealth.intro":
    "What the platform can prove about this base, read from its documents and sources with no model. There is no overall score, by design; the lines are grouped by what they ask of you.",
  "partsA.knowledgeHealth.more":
    "… and {count} more",
  "partsA.knowledgeHealth.clean":
    "Nothing to fix among the {count} checks.",
  "partsA.knowledgeHealth.cleanList":
    "Clean: {lines}.",
  "partsA.knowledgeHealth.level.blocking": "To fix: not served, or no longer followed",
  "partsA.knowledgeHealth.level.improve": "Could be better",
  "partsA.knowledgeHealth.level.info": "For information",
  "partsA.knowledgeHealth.needsNewFile": "This file holds no text to read (a scan, or text turned into shapes), and OCR reads only the pages of a PDF. Converting it again changes nothing: replace it with a version whose text can be selected.",
  "partsA.knowledgeHealth.goDocuments": "Show them in the documents",
  "partsA.knowledgeHealth.goSources": "Go to the sources",
  "partsA.knowledgeHealth.line.index_failed": "Documents converted but refused by the search index",
  "partsA.knowledgeIndicators.label": "The base in four measures",
  "partsA.knowledgeIndicators.documents": "Documents ready",
  "partsA.knowledgeIndicators.failed": "{count} failed",
  "partsA.knowledgeIndicators.working": "{count} still converting",
  "partsA.knowledgeIndicators.noFailure": "no failure",
  "partsA.knowledgeIndicators.sources": "Sources in sync",
  "partsA.knowledgeIndicators.noSource": "no source: documents are uploaded",
  "partsA.knowledgeIndicators.sourcesWrong": "{failing} failing, {overdue} late",
  "partsA.knowledgeIndicators.sourcesFine": "no error, none late",
  "partsA.knowledgeIndicators.search": "Search quality",
  "partsA.knowledgeIndicators.conflicts": "Conflicts",
  "partsA.knowledgeIndicators.neverAudited": "never audited",
  "partsA.knowledgeIndicators.auditHelp": "An audit compares the passages with each other.",
  "partsA.knowledgeIndicators.conflictsOpen": "waiting for a person",
  "partsA.knowledgeHealth.eval":
    "Eval: {line}",
  "partsA.knowledgeHealth.eval.none":
    "No eval set: nothing measures whether questions find their documents.",
  "partsA.knowledgeHealth.eval.questions.one":
    "{count} question",
  "partsA.knowledgeHealth.eval.questions.many":
    "{count} questions",
  "partsA.knowledgeHealth.eval.measuredNothing":
    "{asked}, last run while the index held nothing: run it again.",
  "partsA.knowledgeHealth.eval.neverRun":
    "{asked}, never run.",
  "partsA.knowledgeHealth.eval.scores":
    "{asked}: recall@5 {recall}, first hit {hit}.",
  "partsA.knowledgeHealth.eval.outdated":
    "The documents changed since: run it again.",
  "partsA.knowledgeHealth.indexLabel":
    "index this base",
  "partsA.knowledgeHealth.index":
    "Index this base for its eval and its audit. Runs are still served its files; every document is cut and embedded, which costs one embedding per passage, again at each change.",
  "partsA.knowledgeHealth.line.failed":
    "Documents whose conversion failed",
  "partsA.knowledgeHealth.line.converting":
    "Documents not converted yet",
  "partsA.knowledgeHealth.line.warnings":
    "Documents converted with a part left out",
  "partsA.knowledgeHealth.line.no_outline":
    "Documents with no heading",
  "partsA.knowledgeHealth.line.deprecated":
    "Documents that declare themselves deprecated (neither served nor searched)",
  "partsA.knowledgeHealth.line.draft":
    "Documents that declare themselves drafts (still served)",
  "partsA.knowledgeHealth.line.stale":
    "Documents past their `stale_after` and still served",
  "partsA.knowledgeHealth.line.near_duplicates":
    "Pairs of documents that are near duplicates (often two versions of one document)",
  "partsA.knowledgeHealth.line.unsigned":
    "Documents not compared for near duplicates yet (converted before; reindex or convert again)",
  "partsA.knowledgeHealth.line.sources_failing":
    "Sources whose last sync failed",
  "partsA.knowledgeHealth.line.left_out":
    "Files of a source that the base does not hold, or holds in an old version",
  "partsA.knowledgeHealth.line.sources_overdue":
    "Sources whose next sync is overdue",
  "partsA.knowledgeHealth.line.not_in_eval":
    "Ready documents no question of the eval set expects",
  "partsA.knowledgeHealth.line.conflicts_open":
    "Open conflicts between passages (see the conflicts register)",
  "partsA.knowledgeHealth.note.no_outline":
    "Read in the database as a line starting with `#`; a heading inside a fenced block counts.",
  "partsA.knowledgeHealth.note.near_duplicates":
    "Estimated from MinHash signatures, reported at a similarity of {threshold} or more.",
  "partsA.knowledgeConflicts.title":
    "Conflicts",
  "partsA.knowledgeConflicts.intro":
    "Passages of this base that a model found incompatible, each with its exact sentence. A conflict is not a verdict on which document is right: fix the source, or say why both stand.",
  "partsA.knowledgeConflicts.notIndexed":
    "Index this base to audit it.",
  "partsA.knowledgeConflicts.never":
    "Never audited.",
  "partsA.knowledgeConflicts.running":
    "Auditing…",
  "partsA.knowledgeConflicts.overBudget":
    "Stopped at its budget: ",
  "partsA.knowledgeConflicts.pairs.one":
    "{count} pair judged",
  "partsA.knowledgeConflicts.pairs.many":
    "{count} pairs judged",
  "partsA.knowledgeConflicts.leftOut":
    " ({count} left out)",
  "partsA.knowledgeConflicts.found.one":
    "{count} conflict",
  "partsA.knowledgeConflicts.found.many":
    "{count} conflicts",
  "partsA.knowledgeConflicts.dropped.one":
    ", {count} verdict dropped",
  "partsA.knowledgeConflicts.dropped.many":
    ", {count} verdicts dropped",
  "partsA.knowledgeConflicts.leftBase":
    " (left the base)",
  "partsA.knowledgeConflicts.untitled":
    "Conflict",
  "partsA.knowledgeConflicts.verdict.contradiction":
    "contradiction",
  "partsA.knowledgeConflicts.verdict.outdated":
    "outdated",
  "partsA.knowledgeConflicts.state.open":
    "open",
  "partsA.knowledgeConflicts.state.dismissed":
    "dismissed",
  "partsA.knowledgeConflicts.state.accepted":
    "accepted",
  "partsA.knowledgeConflicts.state.resolved":
    "resolved",
  "partsA.knowledgeConflicts.reasonLabel":
    "reason",
  "partsA.knowledgeConflicts.reasonPlaceholder":
    "Why (required)",
  "partsA.knowledgeConflicts.dismiss":
    "Not a conflict",
  "partsA.knowledgeConflicts.accept":
    "Both stand",
  "partsA.knowledgeConflicts.refused":
    "Refused",
  "partsA.knowledgeConflicts.audit":
    "Audit…",
  "partsA.knowledgeConflicts.estimate":
    "{pairs} pairs, {calls} new judgements",
  "partsA.knowledgeConflicts.estimate.price":
    ", about ${price}",
  "partsA.knowledgeConflicts.estimate.unpriced":
    ", not priced",
  "partsA.knowledgeConflicts.estimate.leftOut":
    "; {count} pairs left out",
  "partsA.knowledgeConflicts.start":
    "Start the audit",
  "partsA.knowledgeConflicts.afterSyncLabel":
    "audit after each sync",
  "partsA.knowledgeConflicts.afterSync":
    "Audit again after each sync that changes the base (only the changed pairs are judged, under the same budget).",
  "partsA.knowledgeConflicts.counts":
    "{open} open · {dismissed} dismissed · {accepted} accepted · {resolved} resolved",
  "partsA.knowledgeConflicts.confirmed":
    " · {pct} % confirmed",
} as const;
