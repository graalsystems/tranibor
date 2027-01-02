/**
 * The page kit (S97-03, ADR 0309 §4): what dresses a page, a report and a diagram the content host serves, made out
 * of the console's own dependencies and copied beside the API's page libraries
 * (`apps/api/src/tranibor_api/content/libs/`, listed in its `manifest.json`).
 *
 * - `kit-<KIT_VERSION>.js`: React, `react-dom/client` and `htm` bundled by esbuild into one script, which a page
 *   loads from `/libs/` and reads as `Kit` (`Kit.React`, `Kit.createRoot`, `Kit.html`, `Kit.version`). Pages name
 *   it by its file and are kept for years: a version once served is never rewritten nor removed. When React, `htm`
 *   or esbuild change, the bytes change, so KIT_VERSION goes up and the former file stays.
 * - Geist and Geist Mono (the latin files of `@fontsource-variable/*`, as `@graalsystems/fonts` ships them), which
 *   the content host's style names in `@font-face` rules pointing at `/libs/`.
 * - The design system's standalone stylesheet (`@graalsystems/outputs`), which the content host writes in every page
 *   after its doctype (a page's policy cannot link one). It is listed under `stylesheets`, not served.
 * - `report-<REPORT_VERSION>.js`: the report's renderer (S97-06, ADR 0309 §3), the platform's own code of
 *   `page-report/`, bundled by esbuild and NOT minified, so that the file a reviewer reads is the file a browser runs.
 *   A report's page loads it and no other script; like the kit, a version once served is never rewritten.
 * - `records-<RECORDS_VERSION>.js` (S97-09d, ADR 0314 §4): the platform's own script, `scripts/page-libs/records.js`,
 *   which a page loads to reach its records through the console (`Records.list`, `get`, `put`, `delete`, `can`).
 *   Versioned as the kit is: other bytes need a higher RECORDS_VERSION, and a file once served stays.
 * - `interface-<INTERFACE_VERSION>.js` (ADR 0353): the relay of an MCP server's own interface,
 *   `scripts/page-libs/interface.js`, which the shell of its frame loads. No page names it.
 * - `app-<APP_VERSION>.js` (S112-41, ADR 0391): `scripts/page-libs/app.js`, which a partner's page of an app loads
 *   to ask the shell that framed it (`App.block`, `App.decide`...). Versioned as the kit is.
 *
 * Nothing is copied by hand: bump the packages, run `pnpm page:kit`, commit. The drift test
 * (`tests/page-kit-drift.test.ts`) fails when the committed files differ from what this makes.
 */
import { build } from "esbuild";
import { createHash } from "node:crypto";
import { existsSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";

/** The kit's own version: what a page names (`/libs/kit-<version>.js`) and the assistant is told. */
export const KIT_VERSION = "1.0.0";
export const KIT = "kit";
/** The report renderer's own version, and its name in the manifest (`libraries.REPORT`). */
export const REPORT_VERSION = "1.0.0";
export const REPORT = "report";
/** The records library's own version (S97-09d): what a page names (`/libs/records-<version>.js`). */
export const RECORDS_VERSION = "1.0.0";
export const RECORDS = "records";
/** The interface relay's own version (ADR 0353), and its name in the manifest (`libraries.INTERFACE`). */
export const INTERFACE_VERSION = "1.0.0";
export const INTERFACE = "interface";
/** The app pages' library (S112-41): what a partner's page names (`/libs/app-<version>.js`). */
export const APP_VERSION = "1.0.0";
export const APP = "app";
/** The scripts named by version: a former one stays listed when a new one is added (a page or a revision may name it). */
const VERSIONED: ReadonlySet<string> = new Set([KIT, REPORT, RECORDS, INTERFACE, APP]);
const WEB = resolve(import.meta.dirname, "..");
export const LIBS = resolve(WEB, "../api/src/tranibor_api/content/libs");
export const MANIFEST = join(LIBS, "manifest.json");

/** The directory of an installed package, resolved from `from` (another package's directory) or from the console. */
function packageDir(name: string, from: string = WEB): string {
  // Node's own search path, read without the package's `exports`, which need not expose `package.json`.
  for (const modules of createRequire(join(realpathSync(from), "package.json")).resolve.paths(name) ?? []) {
    if (existsSync(join(modules, name, "package.json"))) return realpathSync(join(modules, name));
  }
  throw new Error(`${name} is not installed where ${from} would find it: run pnpm install`);
}
const versionOf = (directory: string): string => JSON.parse(readFileSync(join(directory, "package.json"), "utf-8")).version;

export interface Entry {
  name: string;
  version: string;
  file: string;
  sha256: string;
  licence: string;
}
export interface Manifest {
  libraries: Entry[];
  stylesheets: Entry[];
}
/** What this script makes: the files by name, and the entries of the manifest they need. */
export interface Planned {
  files: Map<string, Buffer>;
  libraries: Entry[];
  stylesheets: Entry[];
}

const sha256 = (bytes: Buffer): string => createHash("sha256").update(bytes).digest("hex");
const licenceFile = (file: string): string => file.replace(/\.(m?js|woff2|css)$/, ".LICENSE.txt");

/** The kit's entry point. `Kit` is frozen: a page cannot replace a part another script of it relies on. */
const ENTRY = `
import * as React from "react";
import { createRoot } from "react-dom/client";
import htm from "htm";
const html = htm.bind(React.createElement);
globalThis.Kit = Object.freeze({ version: ${JSON.stringify(KIT_VERSION)}, React, createRoot, html });
`;

async function kit(): Promise<{ script: Buffer; licence: Buffer; versions: Record<string, string> }> {
  const versions = {
    react: versionOf(packageDir("react")),
    "react-dom": versionOf(packageDir("react-dom")),
    scheduler: versionOf(packageDir("scheduler", packageDir("react-dom"))),
    htm: versionOf(packageDir("htm")),
    esbuild: versionOf(packageDir("esbuild")),
  };
  const made = await build({
    stdin: { contents: ENTRY, resolveDir: WEB, sourcefile: "kit-entry.js", loader: "js" },
    absWorkingDir: WEB,
    bundle: true,
    minify: true,
    format: "iife",
    target: "es2020",
    platform: "browser",
    charset: "utf8",
    // The licences are in the file beside it, whole; a path of the machine that built it is in neither.
    legalComments: "none",
    define: { "process.env.NODE_ENV": '"production"' },
    write: false,
    logLevel: "silent",
  });
  const said = Object.entries(versions)
    .map(([name, version]) => `${name} ${version}`)
    .join(", ");
  const banner = `/*! Tranibor page kit ${KIT_VERSION} (${said}). Licences: ${licenceFile(`${KIT}-${KIT_VERSION}.js`)} */\n`;
  const script = Buffer.concat([Buffer.from(banner), Buffer.from(made.outputFiles[0]!.contents)]);
  const parts = [
    `The Tranibor page kit ${KIT_VERSION} bundles, minified and otherwise unchanged:`,
    `- react ${versions.react}, react-dom ${versions["react-dom"]} and scheduler ${versions.scheduler}, under the MIT licence below;`,
    `- htm ${versions.htm}, under the Apache License 2.0 below.`,
    "",
    "=".repeat(80),
    `react, react-dom, scheduler`,
    "=".repeat(80),
    readFileSync(join(packageDir("react"), "LICENSE"), "utf-8").trim(),
    "",
    "=".repeat(80),
    "htm",
    "=".repeat(80),
    readFileSync(join(packageDir("htm"), "LICENSE"), "utf-8").trim(),
    "",
  ];
  return { script, licence: Buffer.from(parts.join("\n")), versions };
}

/** The renderer of a report's page: `page-report/`, bundled with nothing else, its licence the repository's. */
async function reportRenderer(): Promise<{ script: Buffer; licence: Buffer }> {
  const made = await build({
    entryPoints: [join(WEB, "page-report/entry.ts")],
    absWorkingDir: WEB,
    bundle: true,
    minify: false,
    format: "iife",
    target: "es2020",
    platform: "browser",
    charset: "utf8",
    legalComments: "none",
    write: false,
    logLevel: "silent",
  });
  const esbuild = versionOf(packageDir("esbuild"));
  const banner = `/*! Tranibor report renderer ${REPORT_VERSION} (page-report/, esbuild ${esbuild}). Licence: ${licenceFile(`${REPORT}-${REPORT_VERSION}.js`)} */\n`;
  const script = Buffer.concat([Buffer.from(banner), Buffer.from(made.outputFiles[0]!.contents)]);
  return { script, licence: readFileSync(resolve(WEB, "../../LICENSE")) };
}

/** The records library: the platform's own source, bundled as the kit is, its version written in. */
async function records(): Promise<{ script: Buffer; licence: Buffer }> {
  const source = join(WEB, "scripts/page-libs/records.js");
  const made = await build({
    entryPoints: [source],
    absWorkingDir: WEB,
    bundle: true,
    minify: true,
    format: "iife",
    target: "es2020",
    platform: "browser",
    charset: "utf8",
    legalComments: "none",
    define: { __RECORDS_VERSION__: JSON.stringify(RECORDS_VERSION) },
    write: false,
    logLevel: "silent",
  });
  const banner = `/*! Tranibor page records ${RECORDS_VERSION} (S97-09d, ADR 0314). Licence: ${licenceFile(`${RECORDS}-${RECORDS_VERSION}.js`)} */\n`;
  const script = Buffer.concat([Buffer.from(banner), Buffer.from(made.outputFiles[0]!.contents)]);
  const licence = [
    `The Tranibor page records library ${RECORDS_VERSION} is the platform's own code, built from apps/web/scripts/page-libs/records.js.`,
    "Copyright GRAAL.SYSTEMS SAS. Licensed under the Apache License, Version 2.0: https://www.apache.org/licenses/LICENSE-2.0",
    "",
  ].join("\n");
  return { script, licence: Buffer.from(licence) };
}

/** The relay of an MCP server's interface: the platform's own source, built like the records library. */
async function interfaceRelay(): Promise<{ script: Buffer; licence: Buffer }> {
  const made = await build({
    entryPoints: [join(WEB, "scripts/page-libs/interface.js")],
    absWorkingDir: WEB,
    bundle: true,
    minify: false,
    format: "iife",
    target: "es2020",
    platform: "browser",
    charset: "utf8",
    legalComments: "none",
    write: false,
    logLevel: "silent",
  });
  const banner = `/*! Tranibor interface relay ${INTERFACE_VERSION} (ADR 0353). Licence: ${licenceFile(`${INTERFACE}-${INTERFACE_VERSION}.js`)} */\n`;
  const script = Buffer.concat([Buffer.from(banner), Buffer.from(made.outputFiles[0]!.contents)]);
  const licence = [
    `The Tranibor interface relay ${INTERFACE_VERSION} is the platform's own code, built from apps/web/scripts/page-libs/interface.js.`,
    "Copyright GRAAL.SYSTEMS SAS. Licensed under the Apache License, Version 2.0: https://www.apache.org/licenses/LICENSE-2.0",
    "",
  ].join("\n");
  return { script, licence: Buffer.from(licence) };
}

/** The library of a partner's page of an app: the platform's own source, built like the records library. */
async function appPages(): Promise<{ script: Buffer; licence: Buffer }> {
  const made = await build({
    entryPoints: [join(WEB, "scripts/page-libs/app.js")],
    absWorkingDir: WEB,
    bundle: true,
    minify: true,
    format: "iife",
    target: "es2020",
    platform: "browser",
    charset: "utf8",
    legalComments: "none",
    define: { __APP_VERSION__: JSON.stringify(APP_VERSION) },
    write: false,
    logLevel: "silent",
  });
  const banner = `/*! Tranibor app pages ${APP_VERSION} (S112-41, ADR 0391). Licence: ${licenceFile(`${APP}-${APP_VERSION}.js`)} */\n`;
  const script = Buffer.concat([Buffer.from(banner), Buffer.from(made.outputFiles[0]!.contents)]);
  const licence = [
    `The Tranibor app pages library ${APP_VERSION} is the platform's own code, built from apps/web/scripts/page-libs/app.js.`,
    "Copyright GRAAL.SYSTEMS SAS. Licensed under the Apache License, Version 2.0: https://www.apache.org/licenses/LICENSE-2.0",
    "",
  ].join("\n");
  return { script, licence: Buffer.from(licence) };
}

/** Geist and Geist Mono: the variable latin files, as `@graalsystems/fonts` ships them. */
const FONTS = [
  { name: "@fontsource-variable/geist", source: "geist-latin-wght-normal.woff2", stem: "geist-latin-wght" },
  { name: "@fontsource-variable/geist-mono", source: "geist-mono-latin-wght-normal.woff2", stem: "geist-mono-latin-wght" },
] as const;

export async function plannedKit(): Promise<Planned> {
  const files = new Map<string, Buffer>();
  const libraries: Entry[] = [];
  const stylesheets: Entry[] = [];

  const made = await kit();
  const script = `${KIT}-${KIT_VERSION}.js`;
  files.set(script, made.script);
  files.set(licenceFile(script), made.licence);
  libraries.push({ name: KIT, version: KIT_VERSION, file: script, sha256: sha256(made.script), licence: "MIT AND Apache-2.0" });

  const renderer = await reportRenderer();
  const rendererFile = `${REPORT}-${REPORT_VERSION}.js`;
  files.set(rendererFile, renderer.script);
  files.set(licenceFile(rendererFile), renderer.licence);
  libraries.push({ name: REPORT, version: REPORT_VERSION, file: rendererFile, sha256: sha256(renderer.script), licence: "Apache-2.0" });

  const own = await records();
  const recordsFile = `${RECORDS}-${RECORDS_VERSION}.js`;
  files.set(recordsFile, own.script);
  files.set(licenceFile(recordsFile), own.licence);
  libraries.push({ name: RECORDS, version: RECORDS_VERSION, file: recordsFile, sha256: sha256(own.script), licence: "Apache-2.0" });

  const relay = await interfaceRelay();
  const relayFile = `${INTERFACE}-${INTERFACE_VERSION}.js`;
  files.set(relayFile, relay.script);
  files.set(licenceFile(relayFile), relay.licence);
  libraries.push({ name: INTERFACE, version: INTERFACE_VERSION, file: relayFile, sha256: sha256(relay.script), licence: "Apache-2.0" });

  const pages = await appPages();
  const pagesFile = `${APP}-${APP_VERSION}.js`;
  files.set(pagesFile, pages.script);
  files.set(licenceFile(pagesFile), pages.licence);
  libraries.push({ name: APP, version: APP_VERSION, file: pagesFile, sha256: sha256(pages.script), licence: "Apache-2.0" });

  const fonts = packageDir("@graalsystems/fonts");
  for (const font of FONTS) {
    const directory = packageDir(font.name, fonts);
    const version = versionOf(directory);
    const bytes = readFileSync(join(directory, "files", font.source));
    const shipped = readFileSync(join(fonts, "files", font.source));
    if (!bytes.equals(shipped)) throw new Error(`${font.source}: @graalsystems/fonts no longer ships ${font.name}'s file`);
    const file = `${font.stem}-${version}.woff2`;
    files.set(file, bytes);
    files.set(licenceFile(file), readFileSync(join(directory, "LICENSE")));
    libraries.push({ name: font.name, version, file, sha256: sha256(bytes), licence: "OFL-1.1" });
  }

  const outputs = packageDir("@graalsystems/outputs");
  const version = versionOf(outputs);
  const css = readFileSync(join(outputs, "dist/standalone.css"));
  const file = `standalone-${version}.css`;
  files.set(file, css);
  files.set(licenceFile(file), readFileSync(join(outputs, "LICENSE")));
  stylesheets.push({ name: "@graalsystems/outputs", version, file, sha256: sha256(css), licence: "Apache-2.0" });
  return { files, libraries, stylesheets };
}

/** `current` with the planned entries in: a kit or a renderer version is put before the former ones of its name, which
 * stay; a font or a stylesheet replaces the former version of its name (no page names one: the content host's style
 * does). */
export function merged(current: Manifest, planned: Planned): { manifest: Manifest; removed: string[] } {
  const removed: string[] = [];
  const replaced = (entries: Entry[], made: Entry[]): Entry[] => {
    const names = new Set(made.map((entry) => entry.name));
    const files = new Set(made.map((entry) => entry.file));
    const kept: Entry[] = [];
    for (const entry of entries) {
      if (files.has(entry.file)) continue;
      if (names.has(entry.name) && !VERSIONED.has(entry.name)) {
        removed.push(entry.file, licenceFile(entry.file));
        continue;
      }
      kept.push(entry);
    }
    // A versioned library goes before its former versions, or at the end when it is new.
    for (const name of VERSIONED) {
      const versions = made.filter((entry) => entry.name === name);
      const first = kept.findIndex((entry) => entry.name === name);
      if (first === -1) kept.push(...versions);
      else kept.splice(first, 0, ...versions);
    }
    return [...kept, ...made.filter((entry) => !VERSIONED.has(entry.name))];
  };
  return {
    manifest: { libraries: replaced(current.libraries, planned.libraries), stylesheets: replaced(current.stylesheets ?? [], planned.stylesheets) },
    removed,
  };
}

export const manifestText = (manifest: Manifest): string => `${JSON.stringify(manifest, null, 2)}\n`;
export const readManifest = (): Manifest => JSON.parse(readFileSync(MANIFEST, "utf-8")) as Manifest;

if (process.argv[1] && resolve(process.argv[1]) === import.meta.filename) {
  const planned = await plannedKit();
  for (const [file, constant] of [
    [`${KIT}-${KIT_VERSION}.js`, "KIT_VERSION"],
    [`${REPORT}-${REPORT_VERSION}.js`, "REPORT_VERSION"],
    [`${RECORDS}-${RECORDS_VERSION}.js`, "RECORDS_VERSION"],
    [`${INTERFACE}-${INTERFACE_VERSION}.js`, "INTERFACE_VERSION"],
    [`${APP}-${APP_VERSION}.js`, "APP_VERSION"],
  ] as const) {
    const committed = join(LIBS, file);
    if (existsSync(committed) && !readFileSync(committed).equals(planned.files.get(file)!)) {
      console.error(`${file} is already served with other bytes: raise ${constant} in scripts/page-kit.mts`);
      process.exit(1);
    }
  }
  const { manifest, removed } = merged(readManifest(), planned);
  for (const file of removed) rmSync(join(LIBS, file), { force: true });
  for (const [file, bytes] of planned.files) writeFileSync(join(LIBS, file), bytes);
  writeFileSync(MANIFEST, manifestText(manifest));
  console.log(`wrote ${planned.files.size} files and the manifest in ${LIBS}`);
}
