// SPDX-License-Identifier: Apache-2.0
/**
 * A neutral sample theme for the demo build and the Playwright run (S39-03b). Deliberately not any
 * real brand: the community edition is public, and a brand is a deployment's data.
 */
import type { ServedTheme } from "@/lib/served-theme";

export const SAMPLE_THEME: ServedTheme = {
  id: "sample",
  schema_version: 1,
  product_name: "Sample",
  default_mode: "light",
  tokens: {
    light: {
      background: "#f7f9f8",
      sidebar: "#eef2f0",
      primary: "#0b6e4f",
      "primary-hover": "#095a40",
      "primary-text": "#0b6e4f",
      ring: "#0b6e4f",
    },
    dark: { primary: "#1f7a5a", "primary-hover": "#18654a", "primary-text": "#5fd3a6", ring: "#5fd3a6" },
  },
  radius: { control: 2, surface: 4, pill: 0 },
  fonts: {
    title: {
      family: "Sample Serif",
      weight: 300,
      faces: [{ src: "/api/v1/mock-theme-assets/sample-serif.woff2", weight: 300, style: "normal" }],
    },
  },
  logo: "/api/v1/mock-theme-assets/logo.svg",
  favicon: "/api/v1/mock-theme-assets/favicon.svg",
  footer: { text: "Operated by Sample" },
};

/**
 * Organisation themes of the demo build, keyed by slug: the cookie `tranibor_org` picks one at the
 * first paint (S42-13). Deliberately not any real brand.
 */
export const SAMPLE_ORG_THEMES: Record<string, ServedTheme> = {
  "acme-labs": {
    id: "acme-labs",
    schema_version: 1,
    product_name: "Acme Labs",
    default_mode: "light",
    tokens: { light: { primary: "#7a3b00", "primary-text": "#7a3b00", ring: "#7a3b00" }, dark: {} },
    logo: "/api/v1/mock-theme-assets/logo.svg",
    favicon: "/api/v1/mock-theme-assets/favicon.svg",
    footer: { text: "Operated by Acme Labs" },
  },
  // Square and editorial, with a long name: the tiles menu follows the radii and cuts the name (S91-31).
  "square-co": {
    id: "square-co",
    schema_version: 1,
    product_name: "Square Agentic Platform Company",
    default_mode: "light",
    tokens: { light: { primary: "#1a1a1a", "primary-text": "#1a1a1a", ring: "#1a1a1a" }, dark: {} },
    radius: { control: 0, surface: 0, pill: 0 },
    footer: { text: "Operated by Square" },
  },
};
