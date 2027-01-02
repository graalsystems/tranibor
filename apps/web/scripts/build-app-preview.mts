/**
 * The renderer of `tranibor app preview` (S112-42): the frame and the blocks of an app, the product's own
 * components (S112-30 to S112-32), built into static files that the CLI ships and its local server serves. The job
 * that makes the CLI's binary has no Node: the output is committed, `packages/cli/src/tranibor_cli/app_preview/`.
 *
 * `app.js` is `page-app-preview/` bundled by esbuild; `app.css` is the console's own stylesheet through Tailwind's
 * PostCSS plugin, with the classes of the bundled files and no other; `geist.woff2` is the interface font;
 * `LICENSES.txt` carries the licence of everything bundled. The same sources give the same bytes: no date, no path
 * of the machine.
 *
 * A screen's own page (S112-48) is drawn by the console's `app-page.tsx`, with its relay and its sheet. The page
 * itself is served by the CLI as the content host serves it, so the platform's libraries of `/libs/` are copied to
 * `libs/`, with their manifest and licences, and the design system's default colours to `theme.json`.
 *
 * Run `node scripts/build-app-preview.mts` and commit. The drift test (`tests/app-preview-drift.test.ts`) fails
 * when the committed files differ from what this makes.
 */
import tailwind from "@tailwindcss/postcss";
import { build, type Plugin } from "esbuild";
import { existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, relative, resolve, sep } from "node:path";
import postcss from "postcss";

const WEB = resolve(import.meta.dirname, "..");
export const OUTPUT = resolve(WEB, "../../packages/cli/src/tranibor_cli/app_preview");
const SOURCE = join(WEB, "page-app-preview");
const STYLES = join(WEB, "src/app/globals.css");
const API = resolve(WEB, "../api/src/tranibor_api");

/** What Next and the console give that the preview replaces. */
const stands: Plugin = {
  name: "preview",
  setup({ onLoad, onResolve }) {
    // Nothing of an app's screens says who publishes the platform (ADR 0156), but the console's modules read it: the
    // preview carries the names of these values and none of them, so that moving the publication never touches it.
    onLoad({ filter: /publishing\.json$/ }, ({ path }) => {
      const names = Object.keys(JSON.parse(readFileSync(path, "utf-8"))).filter((name) => name !== "$comment");
      return { contents: JSON.stringify(Object.fromEntries(names.map((name) => [name, ""]))), loader: "json" };
    });
    const own = (file: string) => () => ({ path: join(SOURCE, file) });
    onResolve({ filter: /^next\/link$/ }, own("link.tsx"));
    onResolve({ filter: /^next\/navigation$/ }, own("navigation.ts"));
    onResolve({ filter: /^next\/dynamic$/ }, own("dynamic.tsx"));
    onResolve({ filter: /^@\/mocks\// }, own("nothing.ts"));
  },
};

async function script(): Promise<{ bytes: Buffer; inputs: string[] }> {
  const made = await build({
    entryPoints: [join(SOURCE, "entry.tsx")],
    absWorkingDir: WEB,
    bundle: true,
    minify: true,
    format: "iife",
    target: "es2022",
    platform: "browser",
    charset: "utf8",
    jsx: "automatic",
    legalComments: "none",
    plugins: [stands],
    define: {
      "process.env.NODE_ENV": '"production"',
      "process.env.NEXT_PUBLIC_API_MODE": '"live"',
      "process.env": "{}",
    },
    // A demonstration fixture imports what it names; the empty module in its place names nothing.
    logOverride: { "import-is-undefined": "silent" },
    metafile: true,
    write: false,
    logLevel: "silent",
  });
  const output = Object.values(made.metafile.outputs)[0]!;
  const inputs = Object.entries(output.inputs)
    .filter(([, input]) => input.bytesInOutput > 0)
    .map(([file]) => file)
    .sort();
  return { bytes: Buffer.from(made.outputFiles[0]!.contents), inputs };
}

/** The console's stylesheet, scanning the bundled files only, with the one font the preview carries. */
async function stylesheet(inputs: string[]): Promise<Buffer> {
  const from = dirname(STYLES);
  const sources = inputs
    .filter((file) => file.startsWith("src/") || file.startsWith("page-app-preview/"))
    .map((file) => `@source "${relative(from, join(WEB, file)).split(sep).join("/")}";`);
  const font = `@font-face { font-family: "Geist Variable"; font-style: normal; font-weight: 100 900; font-display: swap; src: url("/_preview/geist.woff2") format("woff2"); }`;
  const written = readFileSync(STYLES, "utf-8");
  for (const needed of ['@import "tailwindcss";', '@import "@graalsystems/fonts/fonts.css";']) {
    if (!written.includes(needed)) throw new Error(`globals.css no longer holds ${needed}`);
  }
  const css = written
    .replace('@import "tailwindcss";', `@import "tailwindcss" source(none);\n${sources.join("\n")}`)
    .replace('@import "@graalsystems/fonts/fonts.css";', font);
  const made = await postcss([tailwind({ base: WEB, optimize: { minify: true } })]).process(css, { from: STYLES, map: false });
  return Buffer.from(made.css);
}

/** The directory of an installed package, as Node would find it from `from`. */
function packageDir(name: string, from: string = WEB): string {
  for (const modules of createRequire(join(realpathSync(from), "package.json")).resolve.paths(name) ?? []) {
    if (existsSync(join(modules, name, "package.json"))) return realpathSync(join(modules, name));
  }
  throw new Error(`${name} is not installed: run pnpm install`);
}

/** The packages whose code or styles the files hold. */
function bundled(inputs: string[]): string[] {
  const found = new Set<string>();
  for (const file of inputs) {
    const parts = file.split("node_modules/");
    if (parts.length === 1) continue;
    const [first, second] = parts.at(-1)!.split("/");
    const name = first!.startsWith("@") ? `${first}/${second}` : first!;
    found.add(join(WEB, file.slice(0, file.lastIndexOf("node_modules/") + "node_modules/".length), name));
  }
  // The stylesheet's own.
  for (const name of ["tailwindcss", "@graalsystems/tailwind", "@graalsystems/tokens", "@graalsystems/react"]) {
    found.add(packageDir(name));
  }
  found.add(packageDir("@fontsource-variable/geist", packageDir("@graalsystems/fonts")));
  return [...found];
}

function licences(inputs: string[]): Buffer {
  const said = new Map<string, string>();
  for (const directory of bundled(inputs)) {
    const manifest = JSON.parse(readFileSync(join(directory, "package.json"), "utf-8"));
    const texts = readdirSync(directory)
      .filter((file) => /^(licen[cs]e|notice)/i.test(file))
      .sort()
      .map((file) => readFileSync(join(directory, file), "utf-8").replaceAll("\r\n", "\n").trim());
    const head = `${manifest.name} ${manifest.version} (${manifest.license})`;
    said.set(head, ["=".repeat(80), head, "=".repeat(80), ...texts].join("\n"));
  }
  const all = [...said.keys()].sort().map((head) => said.get(head)!);
  return Buffer.from(`What the files beside this one bundle, each under its licence.\n\n${all.join("\n\n")}\n`);
}

/** What the CLI's page host serves, the files the content host does, unchanged. */
function served(): [string, Buffer][] {
  const libs = join(API, "content/libs");
  const manifest = readFileSync(join(libs, "manifest.json"));
  const files = (JSON.parse(manifest.toString("utf-8")) as { libraries: { file: string }[] }).libraries.map((each) => each.file);
  const stems = files.map((file) => file.replace(/(\.min)?\.[a-z0-9]+$/, ""));
  return [
    ["libs/manifest.json", manifest],
    ...[...files, ...stems.map((stem) => `${stem}.LICENSE.txt`)].map((file): [string, Buffer] => [`libs/${file}`, readFileSync(join(libs, file))]),
    ["theme.json", readFileSync(join(API, "theme_data/defaults.json"))],
  ];
}

export async function plannedPreview(): Promise<Map<string, Buffer>> {
  const made = await script();
  const fonts = packageDir("@fontsource-variable/geist", packageDir("@graalsystems/fonts"));
  return new Map([
    ["app.js", made.bytes],
    ["app.css", await stylesheet(made.inputs)],
    ["geist.woff2", readFileSync(join(fonts, "files/geist-latin-wght-normal.woff2"))],
    ["LICENSES.txt", licences(made.inputs)],
    ...served(),
  ]);
}

if (process.argv[1] && resolve(process.argv[1]) === import.meta.filename) {
  const planned = await plannedPreview();
  rmSync(OUTPUT, { recursive: true, force: true });
  for (const [file, bytes] of planned) {
    mkdirSync(dirname(join(OUTPUT, file)), { recursive: true });
    writeFileSync(join(OUTPUT, file), bytes);
    console.log(`${file}: ${bytes.length} bytes`);
  }
}
