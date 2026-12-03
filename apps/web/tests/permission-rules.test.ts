import { describe, expect, it } from "vitest";
import { addRuleToYaml, defaultSentence, draftRule, EMPTY_DRAFT, parseRule, ruleSentence } from "@/lib/permission-rules";

describe("a rule said as a sentence, one per form (ADR 0257 §9)", () => {
  it.each([
    ["deny", "mcp:github/delete_*", "Agents in this project may not call the delete tools of the GitHub server."],
    ["deny", "mcp:*/lookup", "Agents in this project may not call the tool lookup of any MCP server."],
    ["ask", "connector:argocd.sync(application=*-prod)", "A person must approve calls of the sync operation of the Argo CD connector when application ends in -prod."],
    ["deny", "shell(terraform apply*)", "Agents in this project may not run shell commands that start with `terraform apply`."],
    ["deny", "read(secrets/**)", "Agents in this project may not read files under secrets/."],
    ["deny", "write(.env)", "Agents in this project may not write files named .env."],
    ["deny", "egress(*.example.com)", "Runs in this project may not reach any host under example.com."],
    ["deny", "model(openai/*)", "Agents in this project may not use any model of OpenAI."],
    ["allow", "mcp:github/get_*", "Agents in this project may call the get tools of the GitHub server."],
  ] as const)("%s %s", (effect, rule, sentence) => {
    expect(ruleSentence(effect, rule)).toBe(sentence);
  });

  it("names the level that wrote it", () => {
    expect(ruleSentence("deny", "egress(*)", "ceiling")).toBe("Runs in this organisation may not reach any host.");
    expect(ruleSentence("deny", "shell(rm*)", "agent")).toContain("This agent may not run");
  });

  it("says a rule the grammar cannot read as written", () => {
    expect(parseRule("nonsense")).toBeNull();
    expect(ruleSentence("deny", "nonsense")).toBe("Deny: nonsense");
  });

  it("says the defaults", () => {
    expect(defaultSentence("deny")).toBe("Agents in this project may only do what the rules below allow.");
    expect(defaultSentence("allow")).toBeNull();
    expect(defaultSentence("ask")).toContain("must ask a person");
  });
});

describe("the builder", () => {
  it("builds the rule text from pickers and nothing while incomplete", () => {
    expect(draftRule(EMPTY_DRAFT)).toBeNull();
    expect(draftRule({ ...EMPTY_DRAFT, target: "github", name: "delete_*" })).toBe("mcp:github/delete_*");
    expect(draftRule({ ...EMPTY_DRAFT, kind: "connector", target: "argocd", name: "sync", argument: "application", pattern: "*-prod" })).toBe(
      "connector:argocd.sync(application=*-prod)",
    );
    expect(draftRule({ ...EMPTY_DRAFT, kind: "egress", target: "*.example.com" })).toBe("egress(*.example.com)");
  });

  it("round-trips through the parser", () => {
    const text = "connector:argocd.sync(application=*-prod)";
    expect(parseRule(text)?.conditions[0]).toEqual({ argument: "application", negated: false, pattern: "*-prod" });
  });

  it("adds a rule to the YAML, keeping what is there", () => {
    const base = "kind: Policy\n# keep me\nscope: {}\n";
    expect(addRuleToYaml(base, "deny", "egress(*)")).toBe(`${base}permissions:\n  deny:\n    - "egress(*)"\n`);
    const withBlock = "kind: Policy\npermissions:\n  deny:\n    - \"a\"\n  default: ask\n";
    expect(addRuleToYaml(withBlock, "deny", "shell(x)")).toContain('    - "a"\n    - "shell(x)"\n  default: ask');
    expect(addRuleToYaml(withBlock, "ask", "mcp:*/t")).toContain('  ask:\n    - "mcp:*/t"');
    expect(addRuleToYaml("permissions: {deny: []}\n", "deny", "x")).toBeNull();
  });
});
