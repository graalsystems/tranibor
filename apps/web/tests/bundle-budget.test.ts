// SPDX-License-Identifier: Apache-2.0
// @vitest-environment node
/**
 * The bundle budget measures apart what only the pages under `/a/` load (S112-12), on a build's own
 * manifests: here a small made-up build in the layout Next writes.
 */
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";

const SCRIPT = join(import.meta.dirname, "../scripts/bundle-budget.mjs");
const made: string[] = [];

afterEach(() => {
  for (const root of made.splice(0))
    rmSync(root, { recursive: true, force: true });
});

/** A chunk of `kb` kB, which may load others on demand, as Turbopack names them. */
const chunk = (kb: number, loads: string[] = []) =>
  `[${loads.map((name) => `"static/chunks/${name}.js"`).join(",")}]`.padEnd(
    kb * 1024,
    " ",
  );

const references = (route: string, names: string[]) =>
  `(() => { const p = "/_next/static/chunks/"; const m = { entryJSFiles: [${names
    .map((name) => `p + "${name}.js"`)
    .join(",")}] }; (globalThis.__RSC_MANIFEST ??= {})["${route}"] = m; })();`;

function build(files: Record<string, string>) {
  const root = mkdtempSync(join(tmpdir(), "budget-"));
  made.push(root);
  const all = {
    "api/src/tranibor_api/content/libs/kit.js": "x",
    ...files,
  };
  for (const [path, text] of Object.entries(all)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  mkdirSync(join(root, "web"), { recursive: true });
  return join(root, "web");
}

function run(web: string, env: Record<string, string> = {}) {
  const ran = spawnSync(process.execPath, [SCRIPT], {
    cwd: web,
    env: { ...process.env, ...env },
    encoding: "utf8",
  });
  return { code: ran.status, out: ran.stdout + ran.stderr };
}

const CHUNKS = "web/.next/static/chunks";
const SERVER = "web/.next/server/app";
const BUILD = {
  [`${CHUNKS}/shared.js`]: chunk(10),
  [`${CHUNKS}/console.js`]: chunk(20),
  [`${CHUNKS}/console-lazy.js`]: chunk(30),
  [`${CHUNKS}/shell.js`]: chunk(40, ["block"]),
  [`${CHUNKS}/block.js`]: chunk(50, ["shared"]),
  [`${CHUNKS}/page.js`]: chunk(60),
  [`${CHUNKS}/nobody.js`]: chunk(1),
  [`${CHUNKS}/root.js`]: chunk(5),
  "web/.next/build-manifest.json": JSON.stringify({
    polyfillFiles: ["static/chunks/nobody.js"],
    rootMainFiles: ["static/chunks/root.js"],
  }),
  [`${SERVER}/ask/page_client-reference-manifest.js`]: references("/ask/page", [
    "shared",
    "console",
  ]),
  [`${SERVER}/ask/page/react-loadable-manifest.json`]: JSON.stringify({
    1: { files: ["static/chunks/console-lazy.js"] },
  }),
  [`${SERVER}/a/[org]/[app]/s/page_client-reference-manifest.js`]: references(
    "/a/[org]/[app]/s/page",
    ["shared", "shell"],
  ),
  [`${SERVER}/a/[org]/[app]/join/page/react-loadable-manifest.json`]:
    JSON.stringify({ 2: { files: ["static/chunks/page.js"] } }),
};

describe("the bundle budget", () => {
  it("counts what only /a/ loads apart, with what it loads on demand", () => {
    const { code, out } = run(build(BUILD));
    expect(out).toContain("JS chunks: 66 kB in total");
    expect(out).toContain("Only /a/ loads: 150 kB (budget 300), 3 chunks");
    expect(code).toBe(0);
  });

  it("fails when /a/ is over its own budget, and only then for it", () => {
    const over = run(build(BUILD), { BUNDLE_APP_MAX_KB: "149" });
    expect(over.code).toBe(1);
    expect(over.out).toContain("budget of /a/ exceeded: 150 kB > 149 kB");
    // The console's budget does not see them.
    expect(run(build(BUILD), { BUNDLE_TOTAL_MAX_KB: "66" }).code).toBe(0);
    expect(run(build(BUILD), { BUNDLE_TOTAL_MAX_KB: "65" }).code).toBe(1);
  });

  // S112-30: a page under /a/ has a limit on what it loads at once, the framework included.
  it("fails when one page under /a/ loads too much at once", () => {
    const { code, out } = run(build(BUILD), { BUNDLE_APP_PAGE_MAX_KB: "54" });
    expect(code).toBe(1);
    expect(out).toContain("budget of a page under /a/ exceeded: /a/[org]/[app]/s loads 55 kB at once > 54 kB");
    expect(run(build(BUILD), { BUNDLE_APP_PAGE_MAX_KB: "55" }).code).toBe(0);
  });

  // S112-30: the root layout's chunk names the console's tree, loaded on demand and never by an app.
  it("does not count in a page what the root layout's chunks would load for the console", () => {
    const { out } = run(
      build({
        ...BUILD,
        [`${CHUNKS}/loader.js`]: chunk(2, ["console-lazy"]),
        [`${SERVER}/_not-found/page/react-loadable-manifest.json`]: JSON.stringify({
          9: { files: ["static/chunks/console.js"] },
        }),
        [`${SERVER}/a/[org]/[app]/s/page/react-loadable-manifest.json`]: JSON.stringify({
          9: { files: ["static/chunks/console.js"] },
        }),
        [`${SERVER}/_not-found/page_client-reference-manifest.js`]: references("/_not-found/page", ["loader"]),
        [`${SERVER}/a/[org]/[app]/s/page_client-reference-manifest.js`]: references("/a/[org]/[app]/s/page", [
          "loader",
          "shared",
          "shell",
        ]),
      }),
    );
    expect(out).toMatch(/\/a\/\[org\]\/\[app\]\/s: 57 kB at once \(\d+ kB gzip\), 107 kB in all/);
  });

  // What a phone downloads, shared chunks included (S112-12).
  it("says what each page under /a/ loads in all, as written and compressed", () => {
    const { out } = run(build(BUILD));
    // At once: what the framework starts with and the route's entry. In all: with what is asked for later.
    expect(out).toMatch(/\/a\/\[org\]\/\[app\]\/s: 55 kB at once \(\d+ kB gzip\), 105 kB in all \(\d+ kB gzip\)/);
    expect(out).toMatch(/\/a\/\[org\]\/\[app\]\/join: 5 kB at once \(\d+ kB gzip\), 65 kB in all/);
    expect(out).toContain("its biggest chunks: block.js 50 kB");
    expect(out).not.toContain("/ask:");
  });

  it("counts a build without pages under /a/ as before", () => {
    const { code, out } = run(
      build(
        Object.fromEntries(
          Object.entries(BUILD).filter(([path]) => !path.includes("/app/a/")),
        ),
      ),
    );
    expect(out).toContain("JS chunks: 216 kB in total");
    expect(out).toContain("Only /a/ loads: 0 kB");
    expect(code).toBe(0);
  });

  it("refuses a build whose routes it cannot read, rather than measure nothing", () => {
    const { code, out } = run(build({ [`${CHUNKS}/shared.js`]: chunk(1) }));
    expect(code).toBe(1);
    expect(out).toContain("no route manifest");
  });
});
