import { beforeEach, describe, expect, it } from "vitest";
import { SCRIPT_DES_PREFERENCES, THEME_KEY } from "@/lib/preferences";
import { storedName } from "@/lib/stored-names";

/** A browser that last used the console before 0.30.0 (ADR 0226, R9c): keys under the former prefix only. */
function seed(storage: Storage): void {
  storage.setItem("choregos.theme", "light");
  storage.setItem("choregos.org", "acme");
  storage.setItem("other", "kept");
}

function entries(storage: Storage): Record<string, string | null> {
  return Object.fromEntries(Array.from({ length: storage.length }, (_, i) => storage.key(i)!).sort().map((k) => [k, storage.getItem(k)]));
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.defaultTheme;
});

describe("the console's stored names", () => {
  it("writes the new prefix", () => {
    expect(storedName("theme")).toBe("tranibor.theme");
    expect(THEME_KEY).toBe("tranibor.theme");
  });

  it("since 0.32.0 the head script neither reads nor moves a key under the former prefix", () => {
    seed(window.localStorage);
    seed(window.sessionStorage);
    const before = entries(window.localStorage);
    new Function(SCRIPT_DES_PREFERENCES)();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(entries(window.localStorage)).toEqual(before);
    expect(entries(window.sessionStorage)).toEqual(before);
  });

  it("a theme stored under the new name applies on the first paint", () => {
    window.localStorage.setItem("tranibor.theme", "light");
    new Function(SCRIPT_DES_PREFERENCES)();
    expect(document.documentElement.dataset.mode).toBe("light");
    expect(window.localStorage.getItem("tranibor.theme")).toBe("light");
    expect(window.localStorage.getItem("choregos.theme")).toBeNull();
  });
});
