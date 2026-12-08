import { beforeAll, describe, expect, it } from "vitest";
import { loadCatalogue, type MessageKey, translate } from "@/lib/i18n";
import { addRuleToYaml, defaultSentence, draftRule, EMPTY_DRAFT, globPhrase, parseRule, ruleSentence } from "@/lib/permission-rules";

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

// The French sentences below are the point of the test (F-2714): each line carries the escape of ADR 0098.
describe("a rule said in French, one per form (F-2714)", () => {
  const fr = (key: MessageKey, values?: Record<string, string | number>) => translate("fr", key, values);
  beforeAll(() => loadCatalogue("fr"));

  it.each([
    ["deny", "mcp:github/delete_*", "Interdit aux agents de ce projet : appeler les outils delete du serveur GitHub."], // lang: fr-ok
    ["deny", "mcp:*/lookup", "Interdit aux agents de ce projet : appeler l'outil lookup de n'importe quel serveur MCP."], // lang: fr-ok
    ["deny", "mcp:slack/*", "Interdit aux agents de ce projet : appeler tous les outils du serveur Slack."], // lang: fr-ok
    [
      "ask",
      "connector:argocd.sync(application=*-prod)",
      "Une personne doit approuver tout appel visant l'opération sync du connecteur Argo CD quand application se termine par -prod.", // lang: fr-ok
    ],
    [
      "deny",
      "connector:*.delete(env!=dev,name=app-*)",
      "Interdit aux agents de ce projet : appeler l'opération delete de n'importe quel connecteur quand env ne correspond pas à : dev et name commence par app-.", // lang: fr-ok
    ],
    ["deny", "shell(terraform apply*)", "Interdit aux agents de ce projet : exécuter les commandes shell qui commencent par `terraform apply`."], // lang: fr-ok
    ["deny", "read(secrets/**)", "Interdit aux agents de ce projet : lire les fichiers sous secrets/."], // lang: fr-ok
    ["deny", "write(.env)", "Interdit aux agents de ce projet : écrire dans les fichiers nommés .env."], // lang: fr-ok
    ["ask", "write(dist/**)", "Une personne doit approuver toute écriture dans les fichiers sous dist/."], // lang: fr-ok
    ["deny", "egress(*.example.com)", "Interdit aux exécutions de ce projet : joindre n'importe quel hôte sous example.com."], // lang: fr-ok
    ["deny", "model(openai/*)", "Interdit aux agents de ce projet : utiliser n'importe quel modèle OpenAI."], // lang: fr-ok
    ["allow", "model(anthropic/claude)", "Les agents de ce projet peuvent utiliser le modèle anthropic/claude."], // lang: fr-ok
    ["allow", "mcp:github/get_*", "Les agents de ce projet peuvent appeler les outils get du serveur GitHub."], // lang: fr-ok
  ] as const)("%s %s", (effect, rule, sentence) => {
    expect(ruleSentence(effect, rule, "project", fr)).toBe(sentence);
  });

  it("agrees the verb with the level that wrote it", () => {
    expect(ruleSentence("deny", "egress(*)", "ceiling", fr)).toBe("Interdit aux exécutions de cette organisation : joindre n'importe quel hôte."); // lang: fr-ok
    expect(ruleSentence("deny", "shell(rm*)", "agent", fr)).toBe("Interdit à cet agent : exécuter les commandes shell qui commencent par `rm`."); // lang: fr-ok
    expect(ruleSentence("allow", "egress(api.example.com)", "agent", fr)).toBe("Les exécutions de cet agent peuvent joindre l'hôte api.example.com."); // lang: fr-ok
  });

  it("says a condition written beside the rule, an unreadable rule and the defaults", () => {
    expect(ruleSentence("deny", { match: "mcp:github/merge", when: { type: "object" } }, "project", fr)).toBe(
      "Interdit aux agents de ce projet : appeler l'outil merge du serveur GitHub, quand les arguments de l'appel satisfont la condition écrite à côté.", // lang: fr-ok
    );
    expect(ruleSentence("deny", "nonsense", "project", fr)).toBe("Refuser : nonsense"); // lang: fr-ok
    expect(defaultSentence("deny", "agent", fr)).toBe("Cet agent ne peut faire que ce que les règles ci-dessous autorisent."); // lang: fr-ok
    expect(defaultSentence("ask", "ceiling", fr)).toBe(
      "Les agents de cette organisation doivent demander à une personne avant tout ce que les règles ci-dessous n'autorisent pas.", // lang: fr-ok
    );
    expect(defaultSentence("allow", "project", fr)).toBeNull();
  });

  it("says each glob in both languages", () => {
    expect(globPhrase("*", fr)).toBe("n'importe quoi"); // lang: fr-ok
    expect(globPhrase("prod", fr)).toBe("vaut prod"); // lang: fr-ok
    expect(globPhrase("*prod*", fr)).toBe("contient prod"); // lang: fr-ok
    expect(globPhrase("a*b*c", fr)).toBe("correspond à a*b*c"); // lang: fr-ok
    expect(globPhrase("*prod*")).toBe("contains prod");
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
