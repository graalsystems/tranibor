// SPDX-License-Identifier: Apache-2.0
/**
 * The theme the API serves, as CSS (S39-03, ADR 0064).
 *
 * The API has already validated what it serves (schema and contrast budget). This module is the
 * second wall, and it is the design system's: `sanitizeTheme` keeps only what the console can prove
 * safe (colour roles from `@graalsystems/tokens`' overridable list, a name, a mode, same-origin assets under
 * `/api/v1/`), and `themeCss` is `toCss` of `@graalsystems/theme`, which re-applies the schema's regular
 * expressions to every value and drops the rest. A theme can never put anything but a colour, a name
 * or a same-origin file into the page, whatever the API says.
 *
 * A theme in the former vocabulary (`--tranibor-*` role names, no `schema_version`) is still
 * accepted: `sanitizeTheme` renames its roles to the graal ones (`normaliseLegacy`).
 */
import { normaliseLegacy, toCss, toCssVariables, type ResolvedTheme } from "@graalsystems/theme";
import { OVERRIDABLE_ROLES } from "@graalsystems/tokens";
import type { Theme } from "@tranibor/contracts/api";

/** The id of the `<style>` the layout renders: the organisation swap rewrites its text. */
export const THEME_STYLE_ID = "tranibor-theme";

export type ServedTheme = Theme;

export const DEFAULT_SERVED_THEME: ServedTheme = {
  id: "default",
  product_name: "Tranibor",
  default_mode: "dark",
  tokens: { dark: {}, light: {} },
};

/** The colour roles a theme may override: the design system's, `--g-<role>` (101 of them). */
const OVERRIDABLE = new Set<string>(OVERRIDABLE_ROLES);
const ASSET = /^\/api\/v1\/[A-Za-z0-9/_.-]{1,200}$/;

/** A same-origin asset path, or nothing. `..` passes the character class, so it is refused here. */
export function safeAsset(value: unknown): string | undefined {
  return typeof value === "string" && ASSET.test(value) && !value.split("/").includes("..") ? value : undefined;
}

type Font = NonNullable<NonNullable<ServedTheme["fonts"]>["title"]>;

/** A font whose every face is a same-origin file; the other faces are dropped, none left drops the font. */
function safeFont(font: Font | undefined): Font | undefined {
  if (typeof font !== "object" || font === null || !Array.isArray(font.faces)) return undefined;
  const faces = font.faces.filter((face) => safeAsset(face?.src) !== undefined);
  return faces.length > 0 ? { ...font, faces } : undefined;
}

/** The overridable roles of one mode, whatever the API sent besides. */
function safeTokens(tokens: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  if (typeof tokens !== "object" || tokens === null) return out;
  for (const [role, value] of Object.entries(tokens)) {
    if (OVERRIDABLE.has(role) && typeof value === "string") out[role] = value;
  }
  return out;
}

/**
 * The stylesheet of a theme, under `:root:root` (the doubled `:root` raises the specificity above the
 * preset whatever the order of the stylesheets). Dark overrides sit under `:not([data-mode="light"])`
 * and light ones under `[data-mode="light"]`, so a dark override never leaks into the light mode.
 * An empty string when there is nothing to override (the default theme).
 */
export function themeCss(theme: ServedTheme): string {
  const resolved = theme as unknown as ResolvedTheme;
  const css = toCss(resolved, { selector: ":root:root", minify: true });
  // `toCss` states the whole palette for every theme (so that a theme nested in another starts again from its
  // own values). The console has one theme and its stylesheet already wears the defaults: with nothing
  // overridden, nothing is injected (about 10 kB of inline CSS on every page otherwise).
  const overridden = (["dark", "light", "scales"] as const).some(
    (group) => Object.keys(toCssVariables(resolved, group)).length > 0,
  );
  return overridden || css.includes("@font-face") ? css : "";
}

/**
 * The theme with only what is safe: name, mode, assets, roles. A theme without `schema_version` is in
 * the former vocabulary and its roles are renamed. Colours and radii are checked again by `themeCss`.
 */
export function sanitizeTheme(raw: unknown): ServedTheme {
  if (typeof raw !== "object" || raw === null) return DEFAULT_SERVED_THEME;
  const theme = raw as Partial<ServedTheme>;
  const name = typeof theme.product_name === "string" ? theme.product_name.trim().slice(0, 40) : "";
  if (!name || typeof theme.id !== "string" || typeof theme.tokens !== "object" || theme.tokens === null) {
    return DEFAULT_SERVED_THEME;
  }
  const footer = typeof theme.footer?.text === "string" ? theme.footer.text.slice(0, 200) : undefined;
  const title = safeFont(theme.fonts?.title);
  const sans = safeFont(theme.fonts?.sans);
  const candidate = {
    id: theme.id,
    ...(theme.schema_version === undefined ? {} : { schema_version: theme.schema_version }),
    product_name: name,
    default_mode: theme.default_mode === "light" ? "light" : "dark",
    tokens: { dark: theme.tokens.dark ?? {}, light: theme.tokens.light ?? {} },
    radius: theme.radius,
    ...(title || sans ? { fonts: { ...(title ? { title } : {}), ...(sans ? { sans } : {}) } } : {}),
    logo: safeAsset(theme.logo),
    logo_dark: safeAsset(theme.logo_dark),
    favicon: safeAsset(theme.favicon),
    ...(footer ? { footer: { text: footer } } : {}),
  } as ServedTheme;
  const { theme: current } = normaliseLegacy(candidate as unknown as ResolvedTheme);
  const normalised = current as unknown as ServedTheme;
  return {
    ...normalised,
    tokens: { dark: safeTokens(normalised.tokens.dark), light: safeTokens(normalised.tokens.light) },
  };
}
