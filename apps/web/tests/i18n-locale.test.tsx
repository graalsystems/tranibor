import { act, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { duration, intlLocale, shortDate, someOf } from "@/lib/format";
import { LOCALE_KEY, LocaleProvider, localeFromCookie, renderedLocale, setLocale, translate, useMessages } from "@/lib/i18n";

/**
 * The person's language from the first paint (ADR 0241): `setLocale` keeps the choice in a cookie the root
 * layout reads, `LocaleProvider` renders the server and the hydrating pass in it, and the formatting helpers
 * follow the locale the render resolved, staying English through hydration so both passes agree.
 */
const AT = "2026-11-10T14:05:00Z";

function Probe() {
  const { t } = useMessages();
  return (
    <p data-testid="probe">
      {t("common.close")}|{shortDate(AT)}|{someOf(["a", "b", "c", "d"])}|{duration(90_000)}
    </p>
  );
}

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
  document.cookie = `${LOCALE_KEY}=; path=/; max-age=0`;
  document.documentElement.lang = "en";
});

describe("the chosen language, from the first paint", () => {
  it("setLocale keeps the choice in a cookie and on the page's lang", () => {
    act(() => setLocale("fr"));
    expect(document.cookie).toContain(`${LOCALE_KEY}=fr`);
    expect(document.documentElement.lang).toBe("fr");
    expect(window.localStorage.getItem(LOCALE_KEY)).toBe("fr");
  });

  it("the layout reads only a known locale from the cookie", () => {
    expect(localeFromCookie("fr")).toBe("fr");
    expect(localeFromCookie("de")).toBe("en");
    expect(localeFromCookie(undefined)).toBe("en");
  });

  it("the server renders the cookie's language, dates and numbers in English until hydration", () => {
    const html = renderToString(
      <LocaleProvider initial="fr">
        <Probe />
      </LocaleProvider>,
    );
    expect(html).toContain(translate("fr", "common.close"));
    expect(html).toContain(new Intl.DateTimeFormat("en-GB", { dateStyle: "short", timeStyle: "short" }).format(new Date(AT)));
    expect(html).toContain(translate("en", "lib.format.andMore", { names: "a, b", n: 2 }));
  });

  it("after hydration, dates, numbers and the helpers' words follow the person's language", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    await act(async () => {
      render(
        <LocaleProvider initial="fr">
          <Probe />
        </LocaleProvider>,
      );
    });
    const text = screen.getByTestId("probe").textContent ?? "";
    expect(renderedLocale()).toBe("fr");
    expect(intlLocale()).toBe("fr-FR");
    expect(text).toContain(new Intl.DateTimeFormat("fr-FR", { dateStyle: "short", timeStyle: "short" }).format(new Date(AT)));
    expect(text).toContain(translate("fr", "lib.format.andMore", { names: "a, b", n: 2 }));
    expect(text).toContain(translate("fr", "lib.format.days", { days: 1, hours: 1 }));
  });

  it("in English, the helpers say what they always said", () => {
    render(<Probe />);
    expect(screen.getByTestId("probe")).toHaveTextContent("a, b and 2 more");
    expect(screen.getByTestId("probe")).toHaveTextContent("1 d 1 h");
  });
});

describe("a language is a chunk of its own", () => {
  it("English ships with the console; French is imported only on demand", () => {
    const core = readFileSync(join(__dirname, "..", "src", "lib", "i18n", "core.ts"), "utf8");
    expect(core).not.toMatch(/^import[^;]*from "\.\/fr";/m);
    expect(core).toMatch(/import\("\.\/fr"\)/);
    const index = readFileSync(join(__dirname, "..", "src", "lib", "i18n", "index.ts"), "utf8");
    expect(index).not.toMatch(/from "\.\/fr"/);
  });
});

