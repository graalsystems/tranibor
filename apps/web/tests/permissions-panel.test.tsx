import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { AccessBody } from "@/components/agents/access-view";
import { GuardrailsCard } from "@/components/agents/guardrails-view";
import { GuardrailSettings } from "@/components/agents/own-guardrails";
import { RuleBuilder, RuleSentences, TryCall } from "@/components/permissions-panel";
import { shownRules } from "@/components/project-settings/guardrails-section";
import { api } from "@/lib/api";
import { loadCatalogue, LOCALE_KEY, type MessageKey, translate } from "@/lib/i18n";
import { ruleSentence } from "@/lib/permission-rules";
import type { AgentAccess, TryAnswer } from "@/lib/types";

/** S91-25 (ADR 0257 §9): the rules in plain words, built from pickers, tried against the API's decision. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, tryPermissionCall: vi.fn() } };
});

const wrap = (ui: React.ReactNode) => (
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>
);

beforeEach(() => vi.clearAllMocks());

describe("the sentences", () => {
  it("groups by what happens, says the level, and locks the organisation's", () => {
    const { shown, defaults } = shownRules(
      { deny: ["egress(*.example.com)"], default: "ask" },
      { deny: ["mcp:github/delete_*"], ask: ["connector:argocd.sync(application=*-prod)"], allow: ["mcp:github/get_*"] },
    );
    render(<RuleSentences rules={shown} defaults={defaults} />);
    const never = within(screen.getByTestId("group-deny"));
    const [tools, hosts] = never.getAllByTestId("rule-row");
    expect(tools).toHaveTextContent("MCP toolsthe delete tools of the GitHub serverproject");
    expect(hosts).toHaveTextContent("Network hosts*.example.com");
    expect(within(hosts!).getByTestId("level-ceiling").textContent).toContain("locked");
    expect(within(screen.getByTestId("group-ask")).getAllByTestId("rule-row")).toHaveLength(1);
    expect(within(screen.getByTestId("group-allow")).getAllByTestId("rule-row")).toHaveLength(1);
    expect(screen.getByTestId("default-sentence").textContent).toContain("must ask a person");
  });

  it("says seven refusals of one project in two rows, by kind of call, not in seven sentences", () => {
    const written = ["write(.tranibor/**)", "shell(kubectl)", "write(.github/workflows/**)", "shell(terraform apply)", "shell(sudo)"];
    render(<RuleSentences rules={written.map((rule) => ({ effect: "deny", rule, level: "project", legacy: true }))} />);
    const rows = screen.getAllByTestId("rule-row");
    const targets = (row: HTMLElement) => within(row).getAllByTestId("rule-target").map((x) => x.textContent);
    expect(rows).toHaveLength(2);
    expect(targets(rows[0]!)).toEqual(["kubectl", "terraform apply", "sudo"]);
    expect(targets(rows[1]!)).toEqual([".tranibor/", ".github/workflows/"]);
    expect(screen.getAllByTestId("level-project")).toHaveLength(2);
    // The exact words stay one click away, closed at first: the sentence, the rule as written, the older list.
    const exact = screen.getByTestId("rules-written");
    expect(exact).not.toHaveAttribute("open");
    expect(within(exact).getAllByTestId("rule-sentence")).toHaveLength(5);
    expect(within(exact).getByText("write(.github/workflows/**)")).toBeTruthy();
    expect(within(exact).getAllByText(/from an older list/)).toHaveLength(5);
  });

  it("keeps apart the rows of two levels, says a condition, and shows a rule it cannot read as written", () => {
    render(
      <RuleSentences
        rules={[
          { effect: "deny", rule: "shell(sudo)", level: "project" },
          { effect: "deny", rule: "shell(rm*)", level: "ceiling", locked: true },
          { effect: "deny", rule: { match: "mcp:github/merge", when: { type: "object" } }, level: "project" },
          { effect: "deny", rule: "something else", level: "project" },
        ]}
      />,
    );
    const rows = screen.getAllByTestId("rule-row").map((row) => row.textContent);
    expect(rows[0]).toContain("under a condition");
    expect(rows[1]).toMatch(/^Shell commandsrm\*organisation/);
    expect(rows[2]).toBe("Shell commandssudoproject");
    expect(rows[3]).toBe("Other rulesomething elseproject");
  });

  it("says plainly when nothing is written", () => {
    render(<RuleSentences rules={[]} />);
    expect(screen.getByTestId("rules-none")).toBeTruthy();
  });
});

describe("the builder", () => {
  it("shows the sentence as the rule is built and hands the rule over", () => {
    const onAdd = vi.fn();
    render(wrap(<RuleBuilder onAdd={onAdd} />));
    expect(screen.getByTestId("rule-preview").textContent).toContain("the sentence appears here");
    fireEvent.change(screen.getByLabelText(/^Server/), { target: { value: "github" } });
    fireEvent.change(screen.getByLabelText(/^Tool/), { target: { value: "delete_*" } });
    expect(screen.getByTestId("rule-preview").textContent).toContain("may not call the delete tools of the GitHub server.");
    fireEvent.click(screen.getByRole("button", { name: "Add this rule" }));
    expect(onAdd).toHaveBeenCalledWith("deny", "mcp:github/delete_*");
  });

  it("offers `a person decides` only for the kinds that can pause", () => {
    render(wrap(<RuleBuilder onAdd={vi.fn()} />));
    expect(screen.getByRole("option", { name: "A person decides" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Which kind of call"), { target: { value: "egress" } });
    expect(screen.queryByRole("option", { name: "A person decides" })).toBeNull();
  });
});

describe("try a call", () => {
  it("shows the API's answer: the verdict, the rule, the level and what each level said", async () => {
    const answer: TryAnswer = {
      effect: "deny",
      rule: "mcp:github/delete_*",
      level: "project",
      source: "rule",
      sentence: "Refused by mcp:github/delete_* (project).",
      trail: [
        { level: "ceiling", effect: "allow", rule: null },
        { level: "project", effect: "deny", rule: "mcp:github/delete_*" },
      ],
    };
    vi.mocked(api.tryPermissionCall).mockResolvedValue(answer);
    render(wrap(<TryCall org="acme" project="billing" />));
    fireEvent.change(screen.getByLabelText("Server"), { target: { value: "github" } });
    fireEvent.change(screen.getByLabelText("Tool"), { target: { value: "delete_repo" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Try this call" })));
    await waitFor(() => expect(screen.getByTestId("try-answer")).toBeTruthy());
    expect(api.tryPermissionCall).toHaveBeenCalledWith("acme", {
      project: "billing",
      agent: null,
      version: null,
      call: { kind: "mcp", target: "github", name: "delete_repo", arguments: undefined },
    });
    expect(screen.getByText("Refused")).toBeTruthy();
    expect(screen.getByTestId("try-why").textContent).toContain("at the project level");
    expect(screen.getByTestId("trail-ceiling").textContent).toContain("its default");
    expect(screen.getByTestId("trail-project").textContent).toContain("mcp:github/delete_*");
  });
});

describe("the agent's guardrails card", () => {
  const access: AgentAccess = {
    agent: "dev",
    version: 2,
    project: "billing",
    complete: true,
    inherits: [],
    model: { requested: "m", resolved: "m", origin: "agent" },
    tools: [],
    knowledge: [],
    memories: [],
    guardrails: {
      rules: [
        { effect: "deny", rule: "egress(*.evil.example)", level: "ceiling", source: "rule", locked: true },
        { effect: "ask", rule: "mcp:*/search_company", level: "agent", source: "rule", locked: false },
      ],
      defaults: [],
      content: [{ name: "secrets", value: "mask", level: "ceiling", locked: true }],
      limits: [{ name: "tool calls per run", value: "200", level: "platform" }],
    },
  };

  it("lists the rules, the content checks and the limits with where each comes from", () => {
    render(wrap(<GuardrailsCard guardrails={access.guardrails!} access={access} org="acme" />));
    const card = within(screen.getByTestId("access-guardrails"));
    expect(within(screen.getByTestId("guardrails-content")).getByText("Secrets sent to the model")).toBeTruthy();
    expect(card.getByText("Runs in this organisation may not reach any host under evil.example.")).toBeTruthy();
    expect(card.getByText("A person must approve calls of the tool search_company of any MCP server.")).toBeTruthy();
    expect(within(screen.getByTestId("guardrails-content")).getByTestId("level-ceiling").textContent).toContain("locked");
    expect(within(screen.getByTestId("guardrails-limits")).getByTestId("level-platform").textContent).toBe("platform");
    expect(screen.getByTestId("guardrails-content")).toHaveTextContent("Masked");
    expect(screen.getByTestId("guardrails-limits")).toHaveTextContent("Tool calls per run200");
    expect(card.getByRole("button", { name: "Try this call" })).toBeTruthy();
  });
});

describe("the Access tab", () => {
  it("points at the Guardrails tab instead of saying them a second time (OR-1204-01)", () => {
    const access: AgentAccess = {
      agent: "dev",
      version: 2,
      project: "billing",
      complete: true,
      inherits: [],
      model: { requested: "m", resolved: "m", origin: "agent" },
      tools: [],
      knowledge: [],
      memories: [],
      guardrails: { rules: [], defaults: [], content: [], limits: [] },
    };
    render(wrap(<AccessBody access={access} org="acme" />));
    expect(screen.queryByTestId("access-guardrails")).toBeNull();
    expect(within(screen.getByTestId("access-guardrails-link")).getByRole("link")).toHaveAttribute(
      "href",
      "/agents/dev?tab=guardrails&project=billing",
    );
  });
});

describe("in French (F-2714)", () => {
  // The expected texts are read from the French catalogue (no French is written here, ADR 0098), each checked
  // to differ from the English first.
  const french = (key: MessageKey, values?: Record<string, string | number>) => translate("fr", key, values);
  const frenchOf = (key: MessageKey, values?: Record<string, string | number>) => {
    expect(french(key, values)).not.toBe(translate("en", key, values));
    return french(key, values);
  };
  beforeAll(() => loadCatalogue("fr"));
  beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));
  afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

  it("says the groups, the sentences, the levels and the lock in French", async () => {
    const { shown, defaults } = shownRules(
      { deny: ["egress(*.example.com)"], default: "ask" },
      { deny: ["mcp:github/delete_*"], allow: ["mcp:github/get_*"] },
    );
    render(<RuleSentences rules={shown} defaults={defaults} />);
    const never = within(await screen.findByRole("region", { name: frenchOf("agents.rules.group.deny") }));
    const sentence = ruleSentence("deny", "mcp:github/delete_*", "project", french);
    expect(sentence).not.toBe(ruleSentence("deny", "mcp:github/delete_*", "project", (key, values) => translate("en", key, values)));
    expect(within(screen.getByTestId("rules-written")).getByText(sentence)).toBeTruthy();
    expect(never.getByText(frenchOf("agents.rules.name.mcp"))).toBeTruthy();
    expect(never.getByText(frenchOf("agents.rules.group.denyHint"), { exact: false })).toBeTruthy();
    const [project, org] = never.getAllByTestId("rule-row");
    expect(within(org!).getByTestId("level-ceiling").textContent).toContain(frenchOf("agents.rules.locked"));
    expect(within(project!).getByTestId("level-project").textContent).toBe(frenchOf("agents.rules.level.project"));
    expect(screen.getByTestId("default-sentence").textContent).toContain(frenchOf("lib.rules.default.mustAsk.ceiling"));
    expect(screen.getByRole("region", { name: frenchOf("agents.rules.group.allow") })).toBeTruthy();
  });

  it("says the content checks and the limits in French, not in the API's words", async () => {
    render(
      <>
        <GuardrailSettings kind="content" testid="c" rows={[{ name: "pii", value: "mask (email)", level: "project" }, { name: "injection", value: "block", level: "project" }]} />
        <GuardrailSettings kind="limits" testid="l" rows={[{ name: "tool calls per run", value: "no limit", level: "project" }, { name: "budget per ticket (size M)", value: "$25", level: "project" }]} />
      </>,
    );
    expect(await screen.findByText(`${frenchOf("agents.guardrails.mode.mask")} (email)`)).toBeTruthy();
    expect(screen.getByText(frenchOf("agents.guardrails.mode.block"))).toBeTruthy();
    expect(screen.getByText(frenchOf("agents.guardrails.limit.calls"))).toBeTruthy();
    expect(screen.getByText(frenchOf("agents.guardrails.limit.none"))).toBeTruthy();
    expect(screen.getByText(frenchOf("agents.guardrails.limit.ticket", { size: "M" }))).toBeTruthy();
    expect(screen.getByText("$25")).toBeTruthy();
  });

  it("builds and tries a call in French", async () => {
    vi.mocked(api.tryPermissionCall).mockResolvedValue({
      effect: "deny",
      rule: "mcp:github/delete_*",
      level: "project",
      source: "rule",
      sentence: "Refused by mcp:github/delete_* (project).",
      trail: [{ level: "ceiling", effect: "allow", rule: null }],
    });
    render(wrap(<RuleBuilder onAdd={vi.fn()} />));
    expect((await screen.findByTestId("rule-preview")).textContent).toBe(frenchOf("agents.rules.previewEmpty"));
    fireEvent.change(screen.getByLabelText(frenchOf("agents.rules.targetHint.mcp")), { target: { value: "github" } });
    fireEvent.change(screen.getByLabelText(frenchOf("agents.rules.toolHint")), { target: { value: "delete_*" } });
    expect(screen.getByTestId("rule-preview").textContent).toContain(ruleSentence("deny", "mcp:github/delete_*", "project", french));
    expect(screen.getByRole("button", { name: frenchOf("agents.rules.add") })).toBeTruthy();

    render(wrap(<TryCall org="acme" project="billing" />));
    fireEvent.change(screen.getByLabelText(frenchOf("agents.rules.target.mcp")), { target: { value: "github" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: frenchOf("agents.rules.try") })));
    await waitFor(() => expect(screen.getByTestId("try-answer")).toBeTruthy());
    expect(screen.getByText(frenchOf("agents.rules.verdict.deny"))).toBeTruthy();
    expect(screen.getByTestId("try-why").textContent).toContain(frenchOf("agents.rules.atLevel", { level: french("agents.rules.level.project") }));
    expect(screen.getByTestId("trail-ceiling").textContent).toContain(frenchOf("agents.rules.itsDefault"));
  });
});
