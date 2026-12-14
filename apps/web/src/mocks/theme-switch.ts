// SPDX-License-Identifier: Apache-2.0
/**
 * The Enterprise appearance page on the demo build (S91-31b): the `ee-apparence` section, its form with the
 * "use this theme" switch, and the preview of the two themes, served by the mock as the Enterprise edition
 * serves them (the edition is not loaded by the console's own Playwright run).
 *
 * The switch is kept in a cookie, `tranibor_mock_theme_off`: the demo build's server paints the first
 * screen from cookies (`served-theme-server.ts`), so the cookie is what lets a reload show the layer
 * below when the switch is off, as the real console does. The organisation's theme is the sample
 * `square-co` (radius 0), whatever the organisation the session names.
 */
import defaults from "@graalsystems/tokens/defaults.json";
import { SAMPLE_ORG_THEMES } from "./theme-sample";

export const THEME_OFF_COOKIE = "tranibor_mock_theme_off";
const ORGANISATION = SAMPLE_ORG_THEMES["square-co"]!;

/** The roles the preview draws, with the design system's own default colours (`@graalsystems/tokens`). */
const ROLES = ["background", "surface-1", "sidebar", "border", "foreground", "muted-foreground", "primary", "primary-foreground", "primary-subtle"] as const;
const pick = (mode: Record<string, string>) => Object.fromEntries(ROLES.map((role) => [role, mode[role]!]));
const COLOURS = { light: pick(defaults.light), dark: pick(defaults.dark) };

function switchedOff(): boolean {
  return typeof document !== "undefined" && document.cookie.split("; ").includes(`${THEME_OFF_COOKIE}=1`);
}

export const sectionAppearance = {
  id: "ee-apparence",
  title: "Appearance",
  description: "The look of the console for this organisation, over the instance's.",
  scope: "organisation",
  permission: "tools:grant",
  icon: "palette",
  blocks: [
    { kind: "preview", title: "What each theme looks like", description: "The default theme, and this organisation's.", list: "/orgs/{org}/theme/apercu" },
    {
      kind: "form",
      title: "this organisation",
      schema: {
        type: "object",
        properties: {
          enabled: { type: "boolean", title: "use this theme", description: "On: the console shows this theme. Off: it shows the one beneath; the fields are kept." },
          product_name: { type: "string", maxLength: 40, title: "product name" },
          radius_surface: { type: "integer", minimum: 0, maximum: 12, title: "surface radius (px)" },
        },
      },
      read: "/orgs/{org}/theme",
      write: "/orgs/{org}/theme",
    },
  ],
};

export function themeSwitchApi(method: string, path: string, body: unknown): unknown {
  if (!/^\/orgs\/[^/]+\/theme(?:\/apercu)?$/.test(path)) return undefined;
  const on = !switchedOff();
  if (path.endsWith("/apercu") && method === "GET") {
    return {
      items: [
        { key: "default", label: "Default theme", active: !on, product_name: "Tranibor", radius: { control: 6, surface: 8 }, tokens: COLOURS },
        { key: "organisation", label: "Organisation theme", active: on, product_name: ORGANISATION.product_name, radius: ORGANISATION.radius, tokens: { light: { ...COLOURS.light, ...ORGANISATION.tokens.light }, dark: { ...COLOURS.dark, ...ORGANISATION.tokens.dark } } },
      ],
    };
  }
  if (method === "PUT") {
    const enabled = (body as { enabled?: boolean } | undefined)?.enabled !== false;
    document.cookie = `${THEME_OFF_COOKIE}=${enabled ? "0" : "1"}; path=/; max-age=3600; samesite=lax`;
    return { enabled, product_name: ORGANISATION.product_name, radius_surface: 0 };
  }
  if (method === "GET") return { enabled: on, product_name: ORGANISATION.product_name, radius_surface: 0 };
  return undefined;
}
