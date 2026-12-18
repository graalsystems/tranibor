import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";

/**
 * Sharing an artifact in a real browser (S95-07, ADR 0295 §7 to §11): its owner shares it with a colleague from
 * the viewer, a restricted version is asked for twice, and a reader opens the artifact's own page, from the link
 * of the notice or from what is shared with them. The browser is served its own artifacts, which remember what
 * was asked of them, as in `artifacts-page.spec.ts`: the API's own rules are proven by the API's tests.
 * Run: `pnpm e2e:assistants` (CI).
 */
const MEMO = readFileSync(fileURLToPath(new URL("../tests/fixtures/office/memo.docx", import.meta.url)));
const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const HANDBOOK = { kind: "knowledge", ref: { base: "handbook" }, label: "Handbook", restricted: false };
const MINUTES = { kind: "knowledge", ref: { base: "board" }, label: "Board minutes", restricted: true };
const WEB = { kind: "web", ref: { host: "example.org" }, label: "example.org", restricted: false };

const revision = (name: string, version: number, restricted: boolean) => ({
  name,
  type: "markdown",
  kind: "markdown",
  media_type: "text/markdown",
  version,
  digest: `sha256:${"0".repeat(64)}`,
  size: 42,
  produced_by: { run_id: "assistant:c1" },
  created_at: "2026-12-13T10:00:00Z",
  restricted,
  provenance: { sources: restricted ? [HANDBOOK, MINUTES] : [HANDBOOK, WEB] },
});

interface Grant {
  id: string;
  subject_type: string;
  subject: string;
  display: string;
  role: "viewer";
  created_by: string;
  created_at: string;
}
interface Held {
  id: string;
  title: string;
  version: number;
  restricted: boolean;
  published: number | null;
  grants: Grant[];
}

const head = (held: Held) => ({
  id: held.id,
  name: held.title.toLowerCase(),
  title: held.title,
  layout: "document",
  // Not the organisation the console opens on (the first of the fake API's): its members are the ones offered.
  org: "acme",
  origin: "c1",
  origin_exists: true,
  kept: true,
  kept_at: "2026-12-13T11:00:00Z",
  version: held.version,
  type: "markdown",
  media_type: "text/markdown",
  size: 42,
  restricted: held.restricted,
  shared: held.grants.length > 0,
  published_version: held.grants.length > 0 ? held.published : null,
  published_at: held.grants.length > 0 ? "2026-12-13T12:00:00Z" : null,
  created_at: "2026-12-13T10:00:00Z",
  updated_at: "2026-12-13T10:30:00Z",
});
const grantsOf = (held: Held) => ({
  sharing: "all",
  published_version: held.grants.length > 0 ? held.published : null,
  published_at: held.grants.length > 0 ? "2026-12-13T12:00:00Z" : null,
  grants: held.grants,
});

/** What a colleague shared with the person: they read its published version, and nothing else of it. */
const GUIDE = {
  id: "s1",
  title: "Onboarding guide",
  layout: "document",
  owner: { id: "u2", display_name: "Lea Martin" },
  published_version: 3,
  published_at: "2026-12-10T09:30:00Z",
  type: "markdown",
  media_type: "text/markdown",
  size: 42,
  restricted: true,
};

const problem = (status: number, more: Record<string, unknown>) => ({
  status,
  contentType: "application/problem+json",
  body: JSON.stringify({ title: "Refused", status, ...more }),
});

/** The person's artifacts and what is shared with them, as the API holds them, and what was asked of them. */
async function serve(page: Page) {
  const held: Held[] = [
    { id: "a1", title: "Northwind", version: 2, restricted: false, published: null, grants: [] },
    { id: "a2", title: "Review", version: 1, restricted: true, published: null, grants: [] },
  ];
  const asked: { what: string; body: unknown }[] = [];
  await page.route(
    (url) => url.pathname === "/api/v1/orgs/acme/members",
    (route) =>
      route.fulfill({
        json: {
          items: [
            { user_id: "u1", email: "ada@acme.test", role: "org_admin" },
            { user_id: "u2", email: "lea@acme.test", role: "org_member" },
          ],
          meta: { has_more: false, next_cursor: null },
        },
      }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/artifacts",
    (route) => route.fulfill({ json: { items: held.map(head), meta: { has_more: false, next_cursor: null } } }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/me/artifacts/shared",
    (route) => route.fulfill({ json: { items: [GUIDE], meta: { has_more: false, next_cursor: null } } }),
  );
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/artifacts/"),
    (route) => {
      const url = new URL(route.request().url());
      const method = route.request().method();
      const [id, ...rest] = url.pathname.replace("/api/v1/artifacts/", "").split("/");
      const what = rest.join("/");
      const body: Record<string, unknown> | null = method === "POST" ? route.request().postDataJSON() : null;
      if (method !== "GET") asked.push({ what: `${method} ${id}/${what}`, body });
      // A document is previewed as the Word file it is exported to, and its source is its Markdown.
      const content = () =>
        url.searchParams.get("format") === "md"
          ? route.fulfill({ body: "# Who we are\n\nA trading house.", headers: { "Content-Type": "text/markdown; charset=utf-8" } })
          : route.fulfill({ body: MEMO, headers: { "Content-Type": DOCX } });

      // A reader: the published version, who shared it, and no other route of the artifact.
      if (id === GUIDE.id) {
        if (what === "") return route.fulfill({ json: { ...GUIDE, access: "reader", revision: revision("guide", 3, true) } });
        if (what === "versions/3/export") return content();
        return route.fulfill(problem(404, { detail: "Artifact not found" }));
      }
      const artifact = held.find((each) => each.id === id);
      if (!artifact) return route.fulfill(problem(404, { detail: "Artifact not found" }));
      if (what === "") {
        const versions = Array.from({ length: artifact.version }, (_, index) => revision(artifact.title, artifact.version - index, artifact.restricted));
        return route.fulfill({ json: { ...head(artifact), access: "owner", versions: { items: versions, meta: { has_more: false } } } });
      }
      if (what === "grants" && method === "GET") return route.fulfill({ json: grantsOf(artifact) });
      if (what === "grants" && method === "POST") {
        // Refused in the API's order: a confirmation that names no version, an unknown subject, and last the second
        // confirmation of a restricted version (ADR 0295 §10).
        if (body?.confirm_restricted === true && body.version == null) return route.fulfill(problem(422, { detail: "`confirm_restricted` names the version it confirms", code: "confirmation_names_no_version" }));
        if (body?.subject_type !== "org" && body?.subject !== "u2") return route.fulfill(problem(422, { detail: "unknown subject", code: "unknown_subject" }));
        if (artifact.restricted && body?.confirm_restricted !== true)
          return route.fulfill(problem(409, { detail: "this version is restricted", code: "restricted_confirmation_required", version: artifact.version, restricted_sources: ["Board minutes"] }));
        if (artifact.grants.length === 0) artifact.published = (body?.version as number | undefined) ?? artifact.version;
        const org = body?.subject_type === "org";
        artifact.grants.push({
          id: `g${artifact.grants.length + 1}`,
          subject_type: String(body?.subject_type),
          subject: org ? "acme" : String(body?.subject),
          display: org ? "Acme" : body?.subject === "u2" ? "Lea Martin" : String(body?.subject),
          role: "viewer",
          created_by: "u1",
          created_at: "2026-12-13T12:00:00Z",
        });
        return route.fulfill({ status: 201, json: grantsOf(artifact) });
      }
      if (what.startsWith("grants/") && method === "DELETE") {
        artifact.grants = artifact.grants.filter((grant) => `grants/${grant.id}` !== what);
        return route.fulfill({ status: 204 });
      }
      const version = /^versions\/(\d+)$/.exec(what);
      if (version) return route.fulfill({ json: revision(artifact.title, Number(version[1]), artifact.restricted) });
      return content();
    },
  );
  return { asked };
}

test("the owner shares an artifact with a colleague from its viewer, after reading what it was made from", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { asked } = await serve(page);
  await page.goto("/artifacts");
  await page.getByRole("table", { name: "Artifacts you kept" }).getByRole("button", { name: "Open Northwind" }).click();
  const panel = page.getByRole("complementary", { name: "Preview of Northwind" });
  await expect(panel.getByTestId("artifact-shared-state")).toHaveText("Only you read it.");
  await panel.getByRole("button", { name: "Share" }).click();

  const dialog = page.getByRole("dialog", { name: "Share Northwind" });
  await expect(dialog.getByTestId("share-reads")).toHaveText("The people you share it with will read version 2.");
  await expect(dialog.getByText("A reader gets what the artifact says, whatever their own rights at the sources it was made from.")).toBeVisible();
  // What the version was made from, before anything is shared.
  const from = dialog.getByTestId("made-from");
  await expect(from.getByTestId("made-from-knowledge")).toContainText("Handbook");
  await expect(from.getByTestId("made-from-web")).toContainText("example.org");
  await expect(dialog.getByTestId("share-nobody")).toBeVisible();
  expect(asked).toEqual([]);

  // The list of suggestions is in view, and its Escape is its own.
  const member = dialog.getByRole("combobox", { name: "Member" });
  await member.click();
  await expect(dialog.getByRole("option", { name: "lea@acme.test" })).toBeInViewport({ ratio: 1 });
  await page.keyboard.press("Escape");
  await expect(dialog.getByRole("listbox")).toHaveCount(0);
  await expect(dialog).toBeVisible();
  await member.fill("lea@acme.test");
  await dialog.getByRole("option", { name: "lea@acme.test" }).click();
  await dialog.getByRole("button", { name: "Share", exact: true }).click();
  await expect(dialog.getByTestId("share-grants")).toContainText("Lea Martin");
  await expect(dialog.getByTestId("share-reads")).toContainText("Its readers read version 2, published on");
  // Not restricted: asked once, and the first share names the version in view.
  expect(asked).toEqual([{ what: "POST a1/grants", body: { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "viewer" } }]);

  // Escape closes the dialog and leaves the panel it was opened from, which now says who reads what.
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(panel.getByTestId("artifact-shared-state")).toHaveText("Shared: its readers see this version.");
  // Others read it: it stays kept, and the toggle says what to do first.
  await expect(panel.getByRole("button", { name: "Keep" })).toBeDisabled();
  await expect(panel.getByText("Kept while others read it: stop sharing it before you stop keeping it.")).toBeVisible();

  // The colleague stops reading it.
  await panel.getByRole("button", { name: "Share" }).click();
  await dialog.getByRole("button", { name: "Remove Lea Martin" }).click();
  await expect(dialog.getByTestId("share-nobody")).toBeVisible();
  expect(asked.map((each) => each.what)).toEqual(["POST a1/grants", "DELETE a1/grants/g1"]);
});

test("a restricted version is shared only after a second confirmation that names its restricted sources", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const { asked } = await serve(page);
  await page.goto("/artifacts/a2");
  const owned = page.getByTestId("owned-artifact");
  await owned.getByRole("button", { name: "Share" }).click();
  const dialog = page.getByRole("dialog", { name: "Share Review" });
  // The restricted source is named first, and marked, before the person shares.
  const knowledge = dialog.getByTestId("made-from-knowledge").getByRole("listitem");
  await expect(knowledge.first()).toContainText("Board minutes");
  await expect(knowledge.first()).toContainText("Restricted");

  // An unknown subject is refused before anything is asked to be confirmed.
  await dialog.getByLabel("Share with").selectOption({ label: "a group" });
  await dialog.getByRole("combobox", { name: "Group" }).fill("nobody-s");
  await dialog.getByRole("option", { name: /nobody-s/ }).click();
  await dialog.getByRole("button", { name: "Share", exact: true }).click();
  await expect(dialog.getByText(/^It cannot be shared with that name/)).toBeVisible();
  await expect(dialog.getByTestId("share-confirm")).toHaveCount(0);

  await dialog.getByLabel("Share with").selectOption({ label: "the organisation" });
  await dialog.getByRole("button", { name: "Share", exact: true }).click();
  const confirm = dialog.getByRole("group", { name: "Version 1 is restricted" });
  await expect(confirm).toContainText("It was written after its discussion read restricted content from:");
  await expect(confirm.getByRole("listitem")).toHaveText(["Board minutes"]);
  await expect(confirm).toContainText("Its readers will get what it says, even those who may not read that content themselves.");
  // Nothing is shared by the first request.
  await expect(dialog.getByTestId("share-nobody")).toBeVisible();

  await confirm.getByRole("button", { name: "Share anyway" }).click();
  await expect(dialog.getByTestId("share-grants")).toContainText("Acme");
  await expect(confirm).toHaveCount(0);
  expect(asked).toEqual([
    { what: "POST a2/grants", body: { subject_type: "group", subject: "nobody-s", version: 1, confirm_restricted: false, role: "viewer" } },
    { what: "POST a2/grants", body: { subject_type: "org", version: 1, confirm_restricted: false, role: "viewer" } },
    { what: "POST a2/grants", body: { subject_type: "org", version: 1, confirm_restricted: true, role: "viewer" } },
  ]);
});

test("a reader opens the artifact's page from the link of the notice: the published version, who shared it, what it was made from", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await serve(page);
  // The link an `artifact_shared` notice carries.
  await page.goto("/artifacts/s1");
  await expect(page.getByRole("heading", { level: 1, name: "Onboarding guide" })).toBeVisible();
  const shared = page.getByTestId("shared-artifact");
  await expect(shared.getByTestId("shared-artifact-owner")).toHaveText("Shared by Lea Martin");
  await expect(shared.getByTestId("shared-artifact-version")).toContainText("Version 3, published on");
  await expect(shared.getByTestId("made-from-knowledge")).toContainText("Board minutes");
  await expect(shared.getByTestId("office-docx").getByRole("heading", { name: "Board memo" })).toBeVisible();
  await shared.getByRole("tab", { name: "Source" }).click();
  await expect(shared.getByRole("heading", { name: "Who we are" })).toBeVisible();
  // None of what its owner decides.
  await expect(page.getByLabel("Version")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Keep" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Share" })).toHaveCount(0);

  // The same page from what is shared with the person.
  await page.goto("/artifacts");
  await page.getByRole("tab", { name: "Shared with me" }).click();
  await expect(page).toHaveURL(/\/artifacts\?tab=shared$/);
  const row = page.getByRole("table", { name: "Artifacts shared with you" }).getByTestId("shared-s1");
  await expect(row).toContainText("Lea Martin");
  await expect(row).toContainText("Restricted");
  await row.getByRole("link", { name: "Onboarding guide" }).click();
  await expect(page).toHaveURL(/\/artifacts\/s1$/);
  await expect(page.getByTestId("shared-artifact-owner")).toHaveText("Shared by Lea Martin");
});

test("an artifact that does not exist and one that is not shared with the person are said alike", async ({ page }) => {
  await serve(page);
  await page.goto("/artifacts/nobody-s");
  await expect(page.getByTestId("artifact-missing")).toHaveText("This artifact does not exist or is not shared with you.");
  await page.getByRole("link", { name: "Back to Artifacts" }).click();
  await expect(page).toHaveURL(/\/artifacts$/);
});

test("on a phone, the dialog and the reader's page stay inside the screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await serve(page);
  await page.goto("/artifacts/a2");
  await page.getByTestId("owned-artifact").getByRole("button", { name: "Share" }).click();
  const dialog = page.getByRole("dialog", { name: "Share Review" });
  await expect(dialog.getByTestId("made-from")).toBeVisible();
  const box = (await dialog.boundingBox())!;
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(390);
  expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  // The suggestions hang below the last field of a dialog that scrolls: opened, they are in view.
  await dialog.getByRole("combobox", { name: "Member" }).click();
  await expect(dialog.getByRole("option", { name: "lea@acme.test" })).toBeInViewport({ ratio: 1 });
  expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true);
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();

  await page.goto("/artifacts/s1");
  await expect(page.getByTestId("shared-artifact")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
