// @vitest-environment node
/**
 * The renderer of `tranibor app preview` (S112-42) is made of the console's own components by
 * `node scripts/build-app-preview.mts` and committed inside the CLI, whose binary is built without Node. A change to
 * a component of an app, to the stylesheet or to a bundled package without that command leaves the preview showing
 * another app than the product's.
 */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { beforeAll, expect, it } from "vitest";
import { OUTPUT, plannedPreview } from "../scripts/build-app-preview.mts";

let planned: Map<string, Buffer>;
beforeAll(async () => {
  planned = await plannedPreview();
}, 180_000);

it("every committed file is what the sources make (run `node scripts/build-app-preview.mts`)", () => {
  const stale = [...planned].filter(([file, bytes]) => !existsSync(join(OUTPUT, file)) || !readFileSync(join(OUTPUT, file)).equals(bytes));
  expect(stale.map(([file]) => file)).toEqual([]);
  const written = readdirSync(OUTPUT, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => relative(OUTPUT, join(entry.parentPath, entry.name)).split(sep).join("/"));
  expect(written.sort()).toEqual([...planned.keys()].sort());
});

it("building twice gives the same bytes, and no file holds a path of the machine", async () => {
  const again = await plannedPreview();
  for (const [file, bytes] of planned) expect(again.get(file)!.equals(bytes), file).toBe(true);
  for (const name of ["app.js", "app.css"]) {
    const text = planned.get(name)!.toString("utf-8");
    expect(text, name).not.toContain(join(__dirname, ".."));
    expect(text, name).not.toMatch(/\/home\/[a-z]|\/Users\//);
  }
}, 180_000);

it("the script holds the app and not the console, and the licences of what it bundles", () => {
  const script = planned.get("app.js")!.toString("utf-8");
  expect(script).toContain("/_preview/state");
  expect(script).toContain("/me/apps/");
  // A partner's own page: its frame, the relay it speaks to and the sheet are the console's (S112-48).
  expect(script).toContain("app-page-frame");
  expect(script).toContain("sheet-sent");
  // The console's demonstration data stays out.
  expect(script).not.toContain("mockApi={");
  expect(script.length).toBeLessThan(900_000);
  const licences = planned.get("LICENSES.txt")!.toString("utf-8");
  for (const name of ["react ", "react-dom ", "lucide-react ", "tailwindcss ", "@fontsource-variable/geist "]) {
    expect(licences).toContain(name);
  }
});

it("the page host's files are the platform's own: every script and font of /libs/ and the default colours", () => {
  const content = join(__dirname, "../../api/src/tranibor_api");
  const manifest = JSON.parse(readFileSync(join(content, "content/libs/manifest.json"), "utf-8"));
  expect(manifest.libraries.length).toBeGreaterThan(0);
  for (const { file } of manifest.libraries) {
    expect(planned.get(`libs/${file}`)!.equals(readFileSync(join(content, "content/libs", file))), file).toBe(true);
  }
  expect(planned.get("theme.json")!.equals(readFileSync(join(content, "theme_data/defaults.json")))).toBe(true);
});
