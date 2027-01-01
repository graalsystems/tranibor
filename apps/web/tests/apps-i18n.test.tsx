// SPDX-License-Identifier: Apache-2.0
/**
 * The catalogue of the people of an app (S112-12): its own, apart from the console's, the same keys in both
 * languages, every key used and every used key there, and only the language read is fetched.
 */
import { act, render, screen } from "@testing-library/react";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  AppMessagesProvider,
  loadAppMessages,
  useAppMessages,
} from "@/lib/apps/i18n";
import { appEn } from "@/lib/apps/i18n/en";
import { appFr } from "@/lib/apps/i18n/fr";
import { LOCALE_KEY } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";

const SRC = join(import.meta.dirname, "../src");
const MESSAGES = join(SRC, "lib/i18n/messages");
const AREAS = ["appsShell", "appsBlocks", "appsStart", "appsConversation", "appsPhone", "appsFields", "appsPage"];
/** Read by administrators, in the console. */
const CONSOLE_AREAS = ["appsAdmin", "appsRollouts"];
/** The one message each area was born with (S112-12), until its story draws it or takes it away. */
const NOT_YET_DRAWN = new Set([
  "appsShell.noNetwork",
  "appsBlocks.showMore",
  "appsStart.tryAgain",
  "appsConversation.message",
  "appsPhone.title",
]);
/** Words both languages write alike, on purpose. */
const SAME_IN_FRENCH = new Set<string>();

const keys = Object.keys(appEn) as (keyof typeof appEn)[];

function sources(dir: string): string[] {
  if (!existsSync(dir)) return [];
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    return entry.isDirectory() ? sources(path) : /\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

/** The keys a source writes whole, and the beginnings of those it completes (`appsX.state.${state}`). */
function written(paths: string[]): { whole: Set<string>; heads: string[] } {
  const whole = new Set<string>();
  const heads: string[] = [];
  for (const path of paths) {
    const visit = (node: ts.Node) => {
      if (ts.isStringLiteralLike(node) && /^apps[A-Za-z]+\./.test(node.text)) whole.add(node.text);
      if (ts.isTemplateExpression(node) && /^apps[A-Za-z]+\./.test(node.head.text)) heads.push(node.head.text);
      ts.forEachChild(node, visit);
    };
    visit(ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest, true));
  }
  return { whole, heads };
}

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
  vi.restoreAllMocks();
});

describe("the catalogue of the people of an app", () => {
  it("holds the six areas of those pages, and the console's holds the administrators'", () => {
    const files = readdirSync(MESSAGES).filter((name) => name.startsWith("apps"));
    expect([...new Set(files.map((name) => name.split(".")[0]!))].sort()).toEqual([...AREAS, ...CONSOLE_AREAS].sort());
    const area = (key: string) => key.split(".")[0]!;
    expect([...new Set(keys.map(area))].sort()).toEqual([...AREAS].sort());
    const console_ = new Set(Object.keys(en).map(area).filter((name) => name.startsWith("apps")));
    expect([...console_].sort()).toEqual([...CONSOLE_AREAS].sort());
  });

  it("has the same keys in both languages, each translated, with the same placeholders and none empty", () => {
    expect(Object.keys(appFr).sort()).toEqual([...keys].sort());
    expect(keys.filter((key) => appFr[key] === appEn[key] && !SAME_IN_FRENCH.has(key))).toEqual([]);
    const names = (message: string) => [...message.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();
    expect(keys.filter((key) => names(appFr[key]).join() !== names(appEn[key]).join())).toEqual([]);
    expect(keys.filter((key) => !appFr[key].trim() || !appEn[key].trim())).toEqual([]);
  });

  it("draws every key it holds, and holds every key the pages write", () => {
    const { whole, heads } = written(["components/apps", "lib/apps", "app/a"].flatMap((dir) => sources(join(SRC, dir))));
    expect(keys.filter((key) => !NOT_YET_DRAWN.has(key) && !whole.has(key) && !heads.some((head) => key.startsWith(head)))).toEqual([]);
    expect([...whole].filter((key) => !(key in appEn))).toEqual([]);
    expect(heads.filter((head) => !keys.some((key) => key.startsWith(head)))).toEqual([]);
  });

  it("reads in the language it is given, whatever the browser and the console's choice say", async () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("en-GB");
    window.localStorage.setItem(LOCALE_KEY, "en");
    function Probe() {
      const { t, locale } = useAppMessages();
      return <p>{`${locale}:${t("appsFields.tooLarge", { max: 9 })}`}</p>;
    }
    const tree = (language: "en" | "fr") => (
      <AppMessagesProvider language={language} fallback={<p>wait</p>}>
        <Probe />
      </AppMessagesProvider>
    );
    const { rerender } = render(tree("fr"));
    await act(() => loadAppMessages("fr"));
    expect(screen.getByText(`fr:${appFr["appsFields.tooLarge"].replace("{max}", "9")}`)).toBeInTheDocument();
    await act(() => loadAppMessages("en"));
    rerender(tree("en"));
    expect(screen.getByText(`en:${appEn["appsFields.tooLarge"].replace("{max}", "9")}`)).toBeInTheDocument();
  });

  it("says when it is read with no language given", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    function Probe() {
      useAppMessages();
      return null;
    }
    expect(() => render(<Probe />)).toThrow(/AppMessagesProvider/);
  });

  it("fetches each language on demand, never with the entry", () => {
    const entry = readFileSync(join(SRC, "lib/apps/i18n/index.tsx"), "utf8");
    expect(entry).not.toMatch(/^import (?!type\b)[^;]*"\.\/(en|fr)"/m);
    expect(entry).toContain('import("./en")');
    expect(entry).toContain('import("./fr")');
  });
});
