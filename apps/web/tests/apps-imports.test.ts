// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
/**
 * The pages under `/a/` are opened on a person's phone, on whatever network there is (S112-12). What
 * they import, directly or not, statically or on demand, never reaches the console: not its catalogue (about
 * 740 kB a language), not its session, not its providers. Read from the sources, as a live build resolves
 * them.
 */
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

const WEB = join(import.meta.dirname, "..");
const SRC = join(WEB, "src");
const ROOTS = ["components/apps", "lib/apps", "app/a"];

/** The messages of the people of an app: data only, the one part of `lib/i18n` they may read. */
const OWN_MESSAGES = /^lib\/i18n\/messages\/apps(Shell|Blocks|Start|Conversation|Phone|Fields|Page)\.(en|fr)\.ts$/;

/** What `path` (from `src/`) must not be, or null. */
function forbidden(path: string): string | null {
  if (path.startsWith("lib/i18n/") && !OWN_MESSAGES.test(path)) return "the console's catalogue";
  if (path === "lib/session.tsx") return "the console's session (useSession)";
  if (path === "app/providers.tsx" || path === "lib/theme.tsx") return "the console's providers";
  return null;
}

/** The modules a source loads at run time: `import type` and `export type` are erased. */
function imported(source: string, path: string): string[] {
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isImportDeclaration(node)) {
      const clause = node.importClause;
      const bindings = clause?.namedBindings;
      const onlyTypes =
        clause !== undefined &&
        (clause.isTypeOnly ||
          (!clause.name &&
            bindings !== undefined &&
            ts.isNamedImports(bindings) &&
            bindings.elements.every((element) => element.isTypeOnly)));
      if (!onlyTypes) found.push((node.moduleSpecifier as ts.StringLiteral).text);
    } else if (ts.isExportDeclaration(node) && node.moduleSpecifier && !node.isTypeOnly) {
      found.push((node.moduleSpecifier as ts.StringLiteral).text);
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      const [first] = node.arguments;
      if (first && ts.isStringLiteralLike(first)) found.push(first.text);
    }
    ts.forEachChild(node, visit);
  };
  visit(ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true));
  return found;
}

/** A specifier's file, or null for a package, which this does not follow. */
function file(specifier: string, from: string, alias: Record<string, string>): string | null {
  let base: string;
  if (alias[specifier]) base = join(WEB, alias[specifier]);
  else if (specifier.startsWith("@/")) base = join(SRC, specifier.slice(2));
  else if (specifier.startsWith(".")) base = resolve(dirname(from), specifier);
  else return null;
  const found = ["", ".ts", ".tsx", "/index.ts", "/index.tsx"]
    .map((end) => base + end)
    .find((path) => existsSync(path) && statSync(path).isFile());
  if (!found) throw new Error(`${relative(SRC, from)} imports ${specifier}, which is no file`);
  return found;
}

function sources(dir: string): string[] {
  if (!existsSync(dir)) return [];
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    return entry.isDirectory() ? sources(path) : /\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

/** The first chain of imports from a root to something forbidden, one per forbidden file. */
function chains(
  roots: string[],
  alias: Record<string, string>,
  read: (path: string) => string = (path) => readFileSync(path, "utf8"),
): string[] {
  const from = new Map<string, string | null>(roots.map((root) => [root, null]));
  const left = [...roots];
  const found: string[] = [];
  while (left.length > 0) {
    const path = left.shift()!;
    const why = forbidden(relative(SRC, path));
    if (why) {
      const chain = [];
      for (let at: string | null = path; at; at = from.get(at) ?? null) chain.unshift(relative(SRC, at));
      found.push(`${why}: ${chain.join(" -> ")}`);
      continue;
    }
    if (!/\.tsx?$/.test(path)) continue;
    for (const specifier of imported(read(path), path)) {
      const next = file(specifier, path, alias);
      if (next && !from.has(next)) {
        from.set(next, path);
        left.push(next);
      }
    }
  }
  return found;
}

async function liveAlias(): Promise<Record<string, string>> {
  const config = (await import("../next.config.mjs")).default as {
    turbopack?: { resolveAlias?: Record<string, string> };
  };
  return config.turbopack?.resolveAlias ?? {};
}

describe("what the pages under /a/ import", () => {
  it("never reaches the console's catalogue, session or providers", async () => {
    const roots = ROOTS.flatMap((root) => sources(join(SRC, root)));
    expect(roots.length).toBeGreaterThan(5);
    expect(chains(roots, await liveAlias())).toEqual([]);
  }, 30_000);

  it("names the chain, through static, on-demand and re-exported imports, and skips types", () => {
    const made: Record<string, string> = {
      "components/apps/fields.tsx": 'export * from "@/components/ui-base";\nimport type { Locale } from "@/lib/i18n";',
      "components/ui-base.tsx": 'const later = () => import("@/lib/session");\nimport { type MessageKey } from "@/lib/i18n";',
    };
    const read = (path: string) => made[relative(SRC, path)] ?? "";
    expect(chains([join(SRC, "components/apps/fields.tsx")], {}, read)).toEqual([
      "the console's session (useSession): components/apps/fields.tsx -> components/ui-base.tsx -> lib/session.tsx",
    ]);
  });
});
