// SPDX-License-Identifier: Apache-2.0
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { entryLabel, spendSoFar } from "@/lib/activity";
import { a2aSnippets } from "@/lib/a2a-snippets";
import { groupLabel } from "@/lib/agent-diff";
import { requestLabel } from "@/lib/a-decider";
import { acceptedSentence } from "@/lib/attachments";
import { categoryLabel, projectsLabel } from "@/lib/catalogue";
import { kindLabel } from "@/lib/connector-kinds";
import { connectorState } from "@/lib/connector-state";
import { contextView } from "@/lib/context-breakdown";
import { discoverySummary } from "@/lib/discovery";
import { familyLabel, orgLine } from "@/lib/egress";
import { harnessOf } from "@/lib/harness";
import {
  LOCALE_KEY,
  translate,
  useMessages,
  type MessageKey,
} from "@/lib/i18n";
import { clientLabel, clientStatusLabel, extrait } from "@/lib/integrations";
import {
  baseHealth,
  describeRefresh,
  draftOf,
  statusSummary,
  usedByLabel,
} from "@/lib/knowledge";
import { authLabel, whyNotInstallable } from "@/lib/mcp-catalogue";
import { modeLabel } from "@/lib/mcp-gateway";
import { reachLabel, summaryOf } from "@/lib/memories";
import { validatePattern } from "@/lib/network";
import { proxyKindLabel } from "@/lib/outbound-proxy";
import { presence, retryIn } from "@/lib/outposts";
import {
  contentKindLabel,
  instanceNameHint,
  notAdmin,
  trustLabel,
} from "@/lib/plugins";
import { FIELDS, problemWith } from "@/lib/policy-ceiling-form";
import { audienceLabel, labelOfValue } from "@/lib/procedures";
import { declaredEnd } from "@/lib/provenance";
import { remoteReasonText } from "@/lib/remote-run";
import { installAction } from "@/lib/skill-catalogue";
import { fxNote } from "@/lib/spend";
import { initiatorInWords } from "@/lib/who-writes";
import { workflowNameError } from "@/lib/workflow-name";
import { workspaceLabel } from "@/lib/workspace";
import { noToolLabel } from "@/lib/mcp-tools";
import type {
  ActivityEntry,
  ConnectorDiscovery,
  ContextBreakdown,
  EgressVerdict,
  McpCatalogueEntry,
  PluginTrust,
  SkillCatalogueEntry,
} from "@/lib/types";

/**
 * The `lib/` helpers that build a sentence outside a hook (ADR 0241): during a render that resolved French
 * (the stored choice), each one says the French catalogue's message, and says English otherwise.
 */
const fr = (key: MessageKey, values?: Record<string, string | number>) =>
  translate("fr", key, values);

/** Each helper, called during the render, and the French it must say there. */
const SAMPLES: [string, () => string, string][] = [
  [
    "entryLabel",
    () => entryLabel({ kind: "turn", id: "0123456789abcdef" } as ActivityEntry),
    fr("lib.activity.turn", { id: "01234567" }),
  ],
  [
    "spendSoFar",
    () =>
      spendSoFar({
        spend: { tokens_in: 12, tokens_out: 3, cost_usd: 0 },
      } as Pick<ActivityEntry, "spend">).tokens,
    fr("lib.activity.tokens", { input: "12", output: "3", cache: "" }),
  ],
  [
    "fxNote",
    () => fxNote("MXN", 18.5, "2026-01-02"),
    fr("lib.spend.fxNote", {
      currency: "MXN",
      rate: 18.5,
      when: fr("lib.spend.fxSetOn", { date: "2026-01-02" }),
    }),
  ],
  [
    "reachLabel",
    () => reachLabel({ reach: "org", projects: [] }),
    fr("lib.memories.reachAll"),
  ],
  [
    "summaryOf",
    () => summaryOf([{ scope: "project", slug: "shared", mode: "write" }]),
    `${fr("lib.memories.countProject.one", { n: 1 })} · ${fr("lib.memories.writesShared")}`,
  ],
  [
    "statusSummary",
    () => statusSummary({ ready: 3, failed: 1 }),
    `${fr("lib.knowledge.status.ready.many", { n: 3 })} · ${fr("lib.knowledge.status.failed", { n: 1 })}`,
  ],
  [
    "usedByLabel",
    () => usedByLabel({ scope: "org" }),
    fr("lib.knowledge.usedByAll"),
  ],
  [
    "describeRefresh",
    () =>
      describeRefresh({
        ...draftOf(),
        mode: "weekly",
        days: [1, 4],
        time: "18:30",
      }),
    fr("lib.knowledge.refresh.everyDays", {
      days: fr("lib.knowledge.refresh.and", {
        head: fr("lib.knowledge.day.1"),
        last: fr("lib.knowledge.day.4"),
      }),
      at: fr("lib.knowledge.refresh.at", { time: "18:30" }),
    }),
  ],
  [
    "baseHealth",
    () =>
      baseHealth({
        status: "active",
        documents_by_status: {},
        sources: [],
      } as unknown as Parameters<typeof baseHealth>[0]).title,
    fr("lib.knowledge.health.emptyTitle"),
  ],
  [
    "clientLabel",
    () => clientLabel("rest"),
    fr("lib.integrations.client.rest"),
  ],
  [
    "clientStatusLabel",
    () => clientStatusLabel("needs a public HTTPS address"),
    fr("lib.integrations.status.needsHttps"),
  ],
  [
    "extrait",
    () => extrait("cli", "https://tranibor.example/mcp")!.where,
    fr("lib.integrations.where.cli"),
  ],
  [
    "a2aSnippets",
    () =>
      a2aSnippets({
        origin: "https://tranibor.example",
        org: "acme",
        skill: null,
      })[0]!.where,
    fr("lib.a2a.where.cli"),
  ],
  [
    "trustLabel",
    () => trustLabel({ mode: "none" } as PluginTrust),
    fr("lib.plugins.trust.offline"),
  ],
  [
    "contentKindLabel",
    () => contentKindLabel("skills"),
    fr("lib.plugins.kind.skills"),
  ],
  ["notAdmin", () => notAdmin(), fr("lib.plugins.notAdmin")],
  [
    "instanceNameHint",
    () => instanceNameHint(),
    fr("lib.plugins.instanceNameHint"),
  ],
  [
    "categoryLabel",
    () => categoryLabel("developer-tools"),
    fr("lib.catalogue.category.developer-tools"),
  ],
  [
    "projectsLabel",
    () => projectsLabel("jira", 2),
    fr("lib.catalogue.projectsOf", { connector: "jira" }),
  ],
  [
    "whyNotInstallable",
    () =>
      // An OAuth entry with no route: the deployment cannot carry a person's sign-in (ADR 0261).
      whyNotInstallable({
        install: "needs_oauth",
        install_routes: [],
      } as unknown as McpCatalogueEntry) ?? "",
    fr("lib.mcpCatalogue.needsOAuth"),
  ],
  [
    "authLabel",
    () => authLabel("header:X-Key"),
    fr("lib.mcpCatalogue.auth.header", { header: "X-Key" }),
  ],
  [
    "discoverySummary",
    () =>
      discoverySummary({
        added: ["a", "b"],
        changed: [],
        removed: [],
      } as unknown as ConnectorDiscovery),
    fr("lib.discovery.added.many", { n: 2 }),
  ],
  [
    "presence",
    () => presence({ online: false }).label,
    fr("lib.outposts.neverSeen"),
  ],
  [
    "retryIn",
    () => retryIn(30),
    fr("lib.outposts.retrySeconds.many", { n: 30 }),
  ],
  [
    "familyLabel",
    () => familyLabel("runners"),
    fr("lib.egress.family.runners"),
  ],
  [
    "orgLine",
    () => orgLine({ org: "denied" } as unknown as EgressVerdict),
    fr("lib.egress.org.notAllowed"),
  ],
  [
    "modeLabel",
    () => modeLabel("required"),
    fr("lib.mcpGateway.mode.required.label"),
  ],
  [
    "proxyKindLabel",
    () => proxyKindLabel("web_search"),
    fr("lib.outboundProxy.kind.web_search"),
  ],
  [
    "validatePattern",
    () => {
      const checked = validatePattern("10.0.0.1");
      return checked.ok ? "" : checked.reason;
    },
    fr("lib.network.ipAddress", { raw: "10.0.0.1" }),
  ],
  [
    "problemWith",
    () => problemWith(FIELDS[0]!, "x") ?? "",
    fr("lib.ceiling.number"),
  ],
  [
    "contextView",
    () =>
      contextView({
        prompt_tokens: 10,
        max_input_tokens: 100,
        sections: { system: 10 },
      } as unknown as ContextBreakdown).rows[0]!.label,
    fr("lib.context.system"),
  ],
  [
    "acceptedSentence",
    () => acceptedSentence({ accept: ["pdf"], min: 0, max: 3 }),
    fr("lib.attachments.accepted", {
      types: "pdf",
      bounds: fr("lib.attachments.upTo", { max: 3 }),
    }),
  ],
  [
    "labelOfValue",
    () => labelOfValue("webhook_url:jira"),
    fr("lib.procedures.value.webhook", { argument: "jira" }),
  ],
  [
    "audienceLabel",
    () => audienceLabel("operator"),
    fr("lib.procedures.audience.operator"),
  ],
  [
    "requestLabel",
    () => requestLabel("scope_change"),
    fr("lib.decider.kind.scopeChange"),
  ],
  [
    "connectorState",
    () => connectorState({ required: true })?.label ?? "",
    fr("lib.connectorState.notConnected"),
  ],
  [
    "declaredEnd",
    () => declaredEnd("done", []) ?? "",
    fr("lib.provenance.notVerified"),
  ],
  [
    "remoteReasonText",
    () => remoteReasonText("remote_timeout") ?? "",
    fr("lib.remoteRun.timeout"),
  ],
  [
    "installAction",
    () => installAction({ state: "update" } as SkillCatalogueEntry).label,
    fr("lib.skillCatalogue.update"),
  ],
  [
    "workflowNameError",
    () => workflowNameError("Bad Name") ?? "",
    fr("lib.workflowName.pattern"),
  ],
  [
    "harnessOf",
    () =>
      harnessOf({ runtime: { kind: "voice" } } as Parameters<
        typeof harnessOf
      >[0]).reason ?? "",
    fr("lib.harness.none.voice"),
  ],
  [
    "initiatorInWords",
    () => initiatorInWords("schedule:nightly") ?? "",
    fr("lib.whoWrites.initiator.schedule", { subject: "nightly" }),
  ],
  [
    "kindLabel",
    () => kindLabel("tracker"),
    fr("lib.connectorKinds.label.tracker"),
  ],
  ["groupLabel", () => groupLabel("limits"), fr("lib.agentDiff.group.limits")],
  ["workspaceLabel", () => workspaceLabel("read"), fr("lib.workspace.read")],
  ["noToolLabel", () => noToolLabel(), fr("lib.mcpTools.noTool")],
];

/** Resolves the locale like any screen does, then calls every helper during the same render. */
function Probe() {
  useMessages();
  return (
    <ul>
      {SAMPLES.map(([name, said]) => (
        <li key={name} data-testid={name}>
          {said()}
        </li>
      ))}
    </ul>
  );
}

function rendered(): Record<string, string> {
  const { unmount } = render(<Probe />);
  const out = Object.fromEntries(
    SAMPLES.map(([name]) => [name, screen.getByTestId(name).textContent ?? ""]),
  );
  unmount();
  return out;
}

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
});

describe("the lib helpers' sentences (ADR 0241)", () => {
  it("say the French catalogue's message in a render that resolved French, and English otherwise", () => {
    const english = rendered();
    window.localStorage.setItem(LOCALE_KEY, "fr");
    const french = rendered();
    for (const [name, , expected] of SAMPLES) {
      expect(french[name], name).toBe(expected);
      expect(french[name], name).not.toBe(english[name]);
    }
  });
});
