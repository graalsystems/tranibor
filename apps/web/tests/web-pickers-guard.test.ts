// @vitest-environment node
/**
 * A project, a group or a person is named through the pickers of `components/pickers/directory` (OR-1213-01).
 *
 * They were typed by hand in a dozen forms: comma-separated slugs, an e-mail recalled from memory, a search box
 * beside a select. A typo in a group is silent (the tool is simply closed to everyone), so no form goes back to
 * that: an `Input`, `Textarea` or `Select` that holds one of those is refused here, and so is a list of
 * checkboxes or options drawn from the projects. The exceptions say why.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

const ROOT = join(import.meta.dirname, "../src");
const FIELDS = new Set(["Input", "Textarea", "Select", "input", "select"]);
const NAMES = /(group|approver|assignee|audience|owner|member|project|e-?mail|people|person)/i;

/** `file: value` → why this field is not a picker. */
const EXCEPTIONS: Record<string, string> = {
  'app/connectors/mcp-servers/page.tsx: availability === "selected_projects"': "every project or chosen ones: a switch",
  'app/connectors/mcp-servers/page.tsx: availability === "all_projects"': "the same switch",
  'components/catalogue/custom-server.tsx: availability === "selected_projects"': "the same switch",
  'components/catalogue/custom-server.tsx: availability === "all_projects"': "the same switch",
  "app/login/page.tsx: email": "nobody is signed in: there is no directory to read",
  "app/me/git-identity/page.tsx: shownEmail": "the address the person signs off with, their own: it may be no account's",
  "components/apps/shell/sign-in.tsx: email": "a person of an app types their own address: there is no directory to read",
  "components/admin/people-accounts.tsx: email": "the new address typed for a person already picked, not a choice of person",
  "components/admin/mcp-gateway.tsx: tokenAudience": "a token's audience, not people",
  "components/admin/mcp-gateway.tsx: audience": "a token's audience, not people",
  "components/knowledge-index-fields.tsx: value.project": "a project of the external index, not of the platform",
  'components/project-operations.tsx: operation.project_policy ?? ""': "a policy, not a project",
  "components/space/spend.tsx: group": "how a space's spend is grouped (day, automation, assistant), not people",
};

function files(folder: string): string[] {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name);
    if (statSync(path).isDirectory()) return files(path);
    return path.endsWith(".tsx") ? [path] : [];
  });
}

/** The fields of a source whose value is named after a project, a group or a person: `file: value`. */
export function handMade(name: string, text: string): string[] {
  const source = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && FIELDS.has(node.tagName.getText(source)))
      for (const a of node.attributes.properties)
        if (ts.isJsxAttribute(a) && ["value", "checked"].includes(a.name.getText(source)) && a.initializer) {
          const value = a.initializer.getText(source).replace(/^\{|\}$/g, "").replace(/\s+/g, " ");
          if (NAMES.test(value)) found.push(`${name}: ${value}`);
        }
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

describe("a form that names a project, a group or a person", () => {
  it("goes through a picker of components/pickers/directory", () => {
    const found = files(ROOT).flatMap((path) => handMade(relative(ROOT, path).split("\\").join("/"), readFileSync(path, "utf8")));
    expect(found.filter((field) => !(field in EXCEPTIONS))).toEqual([]);
    expect(Object.keys(EXCEPTIONS).filter((field) => !found.includes(field)), "an exception nothing needs any more").toEqual([]);
  }, 60_000);

  it("the guard sees the fields it was written for (it does not pass vacuously)", () => {
    const source = `const A = () => (<form>
      <Input value={groups} />
      <Input value={invite.email} />
      <Select value={projectSlug}><option /></Select>
      <input type="checkbox" checked={form.chosenProjects.includes(p.slug)} />
      <Input value={title} />
      <GroupPicker value={groups} />
    </form>);`;
    expect(handMade("a.tsx", source)).toEqual([
      "a.tsx: groups",
      "a.tsx: invite.email",
      "a.tsx: projectSlug",
      "a.tsx: form.chosenProjects.includes(p.slug)",
    ]);
  });
});
