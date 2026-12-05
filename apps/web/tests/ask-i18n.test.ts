// SPDX-License-Identifier: Apache-2.0
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api";
import { ASK_ERROR_CODES, askErrorCodeOf, askErrorKey } from "@/lib/ask-errors";
import { dispatchEvent, type TurnHandlers } from "@/lib/assistants-api";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";

const SRC = path.resolve(__dirname, "../src");
// Every Ask screen: the components, the /ask pages and the conversation view (home box, strip, cards).
const SCREEN_DIRS = ["components/ask", "app/ask", "app/ask/[id]"];
const SCREEN_FILES = [
  "components/assistants/conversation-view.tsx",
  // Ask pieces mounted outside components/ask: the top bar (field, S63-55), the effort chip, the change list.
  "app/top-nav.tsx",
  "components/effort-select.tsx",
  "components/assistants/action-diff.tsx",
  "app/page.tsx",
];
const files = [
  ...SCREEN_DIRS.flatMap((dir) =>
    readdirSync(path.join(SRC, dir))
      .filter((name) => name.endsWith(".tsx") || name.endsWith(".ts"))
      .map((name) => `${dir}/${name}`),
  ),
  ...SCREEN_FILES,
];

/** Source with comments and imports removed, so that only what a person could read is left. */
function code(name: string): string {
  return readFileSync(path.join(SRC, name), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "")
    .replace(/^import .*$/gm, "")
    // Type arguments (`Promise<unknown>`) are not text.
    .replace(/\b[A-Z]\w*<[^<>()]*>/g, "T");
}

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

  it("has no hard-coded user-facing string: no JSX text, no literal label, no literal message", () => {
    const found: string[] = [];
    for (const name of files) {
      // A key given to `t(...)` is the catalogue's business, checked above.
      const source = code(name).replace(/\bt\(\s*"[^"]+"/g, "t(KEY");
      if (name.endsWith(".tsx"))
        for (const m of source.matchAll(/>\s*([A-Za-z][^<>{}=;]*[A-Za-z.!?…])\s*</g)) found.push(`${name}: text "${m[1]}"`);
      for (const m of source.matchAll(/\b(?:aria-label|placeholder|title|alt)="([^"{}]+)"/g)) found.push(`${name}: attribute "${m[1]}"`);
      for (const m of source.matchAll(/\bsetError\([^;\n]*[(:?]\s*"([A-Za-z][A-Za-z ,.'-]{5,})"/g)) found.push(`${name}: message "${m[1]}"`);
    }
    expect(found).toEqual([]);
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
