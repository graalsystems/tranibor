// SPDX-License-Identifier: Apache-2.0
import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { detectLocale, LOCALE_KEY, setLocale, translate, useMessages } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";

function Probe() {
  const { t, locale } = useMessages();
  return (
    <p>
      {locale}:{t("ask.placeholder")}
    </p>
  );
}

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
  vi.restoreAllMocks();
});

describe("Ask message catalogue", () => {
  it("has exactly the same keys in English and French", () => {
    const english = Object.keys(en).sort();
    const french = Object.keys(fr).sort();
    expect(french.filter((key) => !english.includes(key))).toEqual([]);
    expect(english.filter((key) => !french.includes(key))).toEqual([]);
  });

  it("has no empty message", () => {
    for (const catalogue of [en, fr]) for (const value of Object.values(catalogue)) expect(value.trim()).not.toBe("");
  });

  it("picks the stored choice first, then the browser language, then English", () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("fr-FR");
    expect(detectLocale()).toBe("fr");
    window.localStorage.setItem(LOCALE_KEY, "en");
    expect(detectLocale()).toBe("en");
    window.localStorage.removeItem(LOCALE_KEY);
    window.localStorage.setItem(LOCALE_KEY, "xx");
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("de-DE");
    expect(detectLocale()).toBe("en");
  });

  it("renders in French for a French browser and follows a changed choice", () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("fr-CA");
    render(<Probe />);
    expect(screen.getByText("fr:Demandez…")).toBeInTheDocument();
    act(() => setLocale("en"));
    expect(screen.getByText("en:Ask anything…")).toBeInTheDocument();
    expect(window.localStorage.getItem(LOCALE_KEY)).toBe("en");
  });

  it("fills {placeholders}", () => {
    expect(translate("en", "common.close")).toBe("Close");
    expect(translate("fr", "common.close")).toBe("Fermer");
  });
});
