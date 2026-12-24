// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

/**
 * A query that reads an organisation's route carries the organisation in its key. A page first renders
 * with the starting organisation, and what it asks then is never sent when the person's is another one
 * (`withOrganisation`): the query must move to a new key when the session names it, or it waits for
 * ever. It is also what keeps one organisation's answer from being shown under another's name.
 */
const SOURCES = join(__dirname, "..", "src");

function files(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return files(path);
    return /\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

function mentionsOrg(node: ts.Node): boolean {
  if (ts.isIdentifier(node) && node.text === "org") return true;
  return ts.forEachChild(node, mentionsOrg) ?? false;
}

describe("query keys carry the organisation", () => {
  it("has `org` in the key of every query whose function takes it", () => {
    const missing: string[] = [];
    for (const path of files(SOURCES)) {
      const text = readFileSync(path, "utf8");
      if (!text.includes("queryFn")) continue;
      const source = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true);
      // A key kept in a `const` is read where it is declared.
      const constants = new Map<string, ts.Expression>();
      const collect = (node: ts.Node) => {
        if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer)
          constants.set(node.name.text, node.initializer);
        ts.forEachChild(node, collect);
      };
      collect(source);
      const written = (key: ts.Expression) => (ts.isIdentifier(key) && constants.get(key.text)) || key;
      const visit = (node: ts.Node) => {
        if (ts.isObjectLiteralExpression(node)) {
          const property = (name: string) =>
            node.properties.find(
              (p): p is ts.PropertyAssignment => ts.isPropertyAssignment(p) && p.name.getText() === name,
            );
          const key = property("queryKey");
          const fn = property("queryFn");
          if (key && fn && mentionsOrg(fn.initializer) && !mentionsOrg(written(key.initializer))) {
            const { line } = source.getLineAndCharacterOfPosition(node.getStart());
            missing.push(`${relative(SOURCES, path)}:${line + 1} ${key.initializer.getText()}`);
          }
        }
        ts.forEachChild(node, visit);
      };
      visit(source);
    }
    expect(missing).toEqual([]);
    // It reads and parses the whole source tree: seconds under coverage on a loaded machine.
  }, 30_000);
});
