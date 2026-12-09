// SPDX-License-Identifier: Apache-2.0
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api";
import { ASK_ERROR_CODES, askErrorCodeOf, askErrorKey } from "@/lib/ask-errors";
import { dispatchEvent, type TurnHandlers } from "@/lib/assistants-api";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import { hardCodedStrings, strip } from "./ask-scan";

const SRC = path.resolve(__dirname, "../src");
// Every Ask screen: the components, the /ask pages and the conversation view (home box, strip, cards).
const SCREEN_DIRS = ["components/ask", "app/ask", "app/ask/[id]"];
const SCREEN_FILES = [
  "components/assistants/conversation-view.tsx",
  // Ask pieces mounted outside components/ask: the top bar (field, S63-55), the effort chip, the change list.
  "app/top-nav.tsx",
  "components/effort-select.tsx",
  "components/assistants/action-diff.tsx",
];
const files = [
  ...SCREEN_DIRS.flatMap((dir) =>
    readdirSync(path.join(SRC, dir))
      .filter((name) => name.endsWith(".tsx") || name.endsWith(".ts"))
      .map((name) => `${dir}/${name}`),
  ),
  ...SCREEN_FILES,
];

/** A file's source with comments and imports removed. */
const code = (name: string): string => strip(readFileSync(path.join(SRC, name), "utf8"));

describe("the Ask screens are in the catalogues (S63-47)", () => {
  it("finds the Ask components", () => {
    expect(files.length).toBeGreaterThan(8);
  });

  it("uses only keys the English and the French catalogues both have", () => {
    const used = new Set<string>();
    for (const name of files) for (const m of code(name).matchAll(/\bt\(\s*"([^"]+)"/g)) used.add(m[1]!);
    expect(used.size).toBeGreaterThan(20);
    for (const key of used) {
      expect(key in en, `${key} missing from en.ts`).toBe(true);
      expect(key in fr, `${key} missing from fr.ts`).toBe(true);
    }
  });

  it("finds every Ask key named anywhere in the console in both catalogues, not only behind t(...)", () => {
    // A key can travel as data (`{ key: "ask.refuseType" }` in lib/discussion-files.ts) before a screen
    // translates it, and an Ask piece can live outside components/ask: read the whole source tree.
    const walk = (dir: string): string[] =>
      readdirSync(path.join(SRC, dir), { withFileTypes: true }).flatMap((entry) => {
        const rel = `${dir}/${entry.name}`;
        if (entry.isDirectory()) return rel === "./lib/i18n" ? [] : walk(rel);
        return /\.tsx?$/.test(entry.name) ? [rel] : [];
      });
    const named = new Set<string>();
    for (const name of walk(".")) for (const m of code(name).matchAll(/"(ask\.[A-Za-z0-9_.]+)"/g)) named.add(m[1]!);
    expect(named.size).toBeGreaterThan(100);
    const missing = [...named].filter((key) => !(key in en) || !(key in fr));
    expect(missing).toEqual([]);
  });

  it("has no hard-coded user-facing string: no JSX text, no literal prop, no literal message", () => {
    const found = files.flatMap((name) => hardCodedStrings(name, readFileSync(path.join(SRC, name), "utf8")));
    expect(found).toEqual([]);
  });

  // The scan reads source text, not the render: say what it cannot see, and prove what it can.
  it("catches what it claims to catch, and its blind spots are written down", () => {
    // Blind spots, on purpose: a string built in a variable or a helper and shown through `{x}`, a template
    // literal (`${a} left`), a string in a .ts module that a screen imports (lib/*), and text produced by a
    // component the scan does not read. Those are covered by the key checks above only when they go through
    // t(...); the English/French pair of tests for a screen renders it in French and compares.
    const scan = (source: string) => hardCodedStrings("x.tsx", source).map((f) => f.replace(/^x\.tsx: /, ""));
    expect(scan("<p>\n  Nothing to do\n  here.\n</p>")).toHaveLength(1); // multi-line text
    expect(scan("<p>Hello {name}</p>")).toEqual(['text next to an expression "Hello"']); // text before an expression
    expect(scan("<p>{count} items</p>")).toEqual(['text next to an expression "items"']); // text after an expression
    expect(scan("<p>{t(KEY)}</p>")).toEqual([]);
    expect(scan('<p>{t("ask.title")}</p>')).toEqual([]); // a key is the catalogue's business
  });

  // The scan used by the real screens is the one tested here (S63-113): a violating snippet is found by it.
  it("finds a violating snippet with the same function the screens are scanned with", () => {
    const snippet = [
      "export function Card() {",
      '  return <section aria-label="Close the panel"><p>Nothing to show</p><Button title="Retry the turn" kind="primary" /></section>;',
      "}",
      'function f() { setError(ok ? "The research could not start" : null); }',
    ].join("\n");
    expect(hardCodedStrings("card.tsx", snippet)).toEqual([
      'card.tsx: text "Nothing to show"',
      'card.tsx: prop aria-label="Close the panel"',
      'card.tsx: prop title="Retry the turn"',
      'card.tsx: message "The research could not start"',
    ]);
    // A .ts module has no JSX: only its literal messages count.
    expect(hardCodedStrings("lib.ts", "<p>Nothing to show</p>")).toEqual([]);
  });
});

describe("plain-language errors (S63-47)", () => {
  it("has an English and a French message for every code, and for the generic one", () => {
    for (const code of [...ASK_ERROR_CODES, "unknown"]) {
      const key = `ask.error.${code}` as keyof typeof en;
      expect(en[key], `${key} in en`).toBeTruthy();
      expect(fr[key], `${key} in fr`).toBeTruthy();
      expect(fr[key]).not.toBe(en[key]);
    }
  });

  it("falls back to the generic message for a code it does not know, never to the server's wording", () => {
    expect(askErrorKey("something_new")).toBe("ask.error.unknown");
    expect(askErrorKey(undefined)).toBe("ask.error.unknown");
    expect(askErrorKey("budget_exceeded")).toBe("ask.error.budget_exceeded");
  });

  it("reads the code of a refusal, and a lost network from a failed fetch", () => {
    expect(askErrorCodeOf(new ApiError(409, { title: "x", code: "turn_limit_reached" }))).toBe("turn_limit_reached");
    expect(askErrorCodeOf(new TypeError("Failed to fetch"))).toBe("network_lost");
    expect(askErrorCodeOf(new Error("boom"))).toBeUndefined();
  });

  it("is a lost network only for a fetch's own failure, not for any TypeError", () => {
    for (const message of ["Failed to fetch", "NetworkError when attempting to fetch resource.", "Load failed", "Network request failed"])
      expect(askErrorCodeOf(new TypeError(message)), message).toBe("network_lost");
    expect(askErrorCodeOf(new TypeError("Cannot read properties of undefined (reading 'x')"))).toBeUndefined();
    expect(askErrorKey(askErrorCodeOf(new TypeError("x is not a function")))).toBe("ask.error.unknown");
  });

  it("says no access for 401 and 403 and not found for 404, unless the code is one it knows", () => {
    expect(askErrorKey(askErrorCodeOf(new ApiError(403, { title: "Forbidden" })))).toBe("ask.error.no_access");
    expect(askErrorKey(askErrorCodeOf(new ApiError(401, { title: "Unauthorized", code: "unauthenticated" })))).toBe("ask.error.no_access");
    expect(askErrorKey(askErrorCodeOf(new ApiError(404, { title: "Not found" })))).toBe("ask.error.not_found");
    expect(askErrorKey(askErrorCodeOf(new ApiError(404, { title: "x", code: "unheard_of" })))).toBe("ask.error.not_found");
    expect(askErrorCodeOf(new ApiError(409, { title: "x", code: "turn_limit_reached" }))).toBe("turn_limit_reached");
    expect(askErrorCodeOf(new ApiError(500, { title: "x" }))).toBeUndefined();
  });

  it("carries the code of the stream's error event to the handler", () => {
    const seen: Array<[string, string | undefined]> = [];
    const handlers = { onError: (message: string, code?: string) => seen.push([message, code]) } as unknown as TurnHandlers;
    dispatchEvent("error", { status: 409, detail: "the budget is spent", code: "budget_exhausted" }, handlers);
    dispatchEvent("error", { status: 500, detail: "the turn failed" }, handlers);
    expect(seen).toEqual([
      ["the budget is spent", "budget_exhausted"],
      ["the turn failed", undefined],
    ]);
  });
});
