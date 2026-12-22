# 0299 — The console's look comes from the graal design system

- **Status**: accepted, 2026-12-12
- **Concerns**: the console's colour roles, fonts and theme contract (`apps/web`, `GET /api/v1/theme`,
  `packages/contracts`), the Python theme validation (`tranibor_api.theme`), the desktop app's
  stylesheet; supersedes [ADR 0048](0048-the-console-owns-its-primitives.md) §1 (as far as the colour
  roles and fonts go), §5 and §6; amends [ADR 0043](0043-the-console-s-look.md) §3 (two thresholds),
  [ADR 0064](0064-a-theme-is-data-the-console-applies.md) §4 (the defaults) and
  [ADR 0120](0120-colour-orients.md) (the `cat-*` roles are renamed, not removed) and
  [ADR 0079](0079-choregos-and-graal-are-autonomous-products.md) §5 (the guard allows the design system's
  name in the files that consume it); the ESLint rule that refuses `@varga/*` stays

## Context

The console's look was its own: 52 colour roles (87 with ADR 0120's hues), `--tranibor-*`, declared in
`apps/web/src/styles/theme.css` on top of Radix Colors, with a contrast budget copied by hand into
`tranibor_api.theme` and a `theme_defaults.json` generated from the stylesheet. Two sister products
(the lacydon console and the graal site) each kept another copy of the same palette and the same budget.
A customer theme was therefore written three times, in three vocabularies, and a fix to the budget had to
be made three times.

The graal design system (`@graalsystems/*`, Apache-2.0) is that single source: 101 overridable colour roles
(`--g-<role>`), the derivation formulas of the tinted roles, a theme contract (a source and a resolved JSON
Schema), a contrast budget as data (`budget.json`), and a conformance suite that the JavaScript
implementation generates and any other implementation must reproduce.

## Decision

1. **The console's roles are the design system's.** `Theme.tokens` names the 101 roles of `@graalsystems/tokens`
   (`primary`, `primary-text`, `surface-1`, `foreground`, `cat-3-subtle`…); `ThemeColour` accepts `#rrggbb`
   or the strict `oklch(L C H)`; `Theme` carries `schema_version: 1`. The contract change is a
   `contract-change` (ADR 0001) already merged on this branch. The console's own stylesheet stops declaring
   roles (point 9).
2. **The API validates with the design system's data, not its own.** `tranibor_api.theme` is driven by
   `apps/api/src/tranibor_api/theme_data/`, copied from `@graalsystems/theme` by `pnpm theme:defaults`
   (`apps/web/scripts/export-theme-defaults.mts`): the two JSON Schemas, `budget.json`, `roles.json`,
   `defaults.json`, `derivations.json`, `shipped-themes.json`. A theme is judged in this order: legacy names
   renamed, a source theme (`extends`) flattened onto its shipped parent, the resolved-form schema
   (`jsonschema`, Draft 2020-12), the product's file constraint (`/api/v1/`, plus no `..`), then the budget
   on the EFFECTIVE colours (`theme_color.py`: OKLCH, OKLab mixing, WCAG, Machado 2009). The drift test
   `apps/web/tests/theme-defaults-drift.test.ts` fails when a copy differs from the installed package.
3. **Parity is measured, not promised.** `apps/api/tests/test_theme_conformance.py` runs every conformance
   case of `@graalsystems/theme` and requires the same set of violation ids and the same resolved theme (SHA-256 of
   its canonical JSON) as the JavaScript implementation. A disagreement is a bug in one of the two, found in
   the tranibor CI, with no PyPI package.
4. **The budget moves in two places (amends ADR 0043 §3).** The ink ceiling is **18.5:1** (was 17), because
   the Graphite palette measures 17.2 to 18.1; the hairline floor is **1.2:1** (was 1.3), because it measures
   1.26 and 1.27; the placeholder floor is **3:1** (was 4.5:1, the secondary-text floor), as lacydon reserves
   `subtle-foreground` to placeholders. Everything else is kept, and the budget gains chart series (3:1), the
   ANSI palette (4.5:1) and a colour-vision-deficiency check that is a warning at run time. These are the
   design system's decisions D-1 and D-2; a tranibor theme that passed the former budget passes the new one,
   not the other way round.
5. **Defaults are generated from `@graalsystems/theme` (amends ADR 0064 §4).** `load_defaults()` reads
   `defaults.json`; `themable_roles()` reads `roles.json`. The console's own `theme.css` is no longer the
   source of what the API measures.
6. **The former names were read until 0.35.0, and are refused since** (0.34.0 when this was decided; moved
   by one minor at the 0.34.0 release, 2026-12-21: 0.34.0 already closed the former product name's window,
   ADR 0226). Since 0.35.0 the API turns `legacy.renamed` and `legacy.conflict` into errors, so a theme in the
   former names falls back to the default, and `LEGACY_ROLES` is private: the enterprise edition, which used
   it to tell the vocabularies apart, keeps its own table for the layers it stored. Until 0.35.0: a theme without `schema_version` is read with the
   `--tranibor-*` vocabulary (`roles.json`, `legacy.tranibor`: 87 names): the API renames each token
   (`accent` to `primary`, `accent-strong` to `primary-text`, `ink` to `foreground`…), lower-cases colours,
   reports `legacy.renamed` / `legacy.conflict` as warnings and serves the theme in the new names with
   `schema_version: 1`. A theme without `schema_version` is legacy only if it holds a name that exists only in the legacy
   table (`danger` and `info` are both legacy text names and graal solid roles), so normalising twice never
   moves a colour; a graal name set explicitly beats its legacy alias. (The design system's JavaScript did
   rename every such theme unconditionally; it now reads a document without `schema_version` as legacy only
   on that same condition, and the conformance suite has the cases for it, so the two agree.) A theme that carries
   `schema_version` is never renamed: `accent` is then an unknown role. At 0.35.0 the vocabulary is refused;
   `tests/test_theme_contract.py::test_the_legacy_names_are_removed_with_0_35_0` turns red when the API
   reaches that version, until the shim is deleted. Stored themes of the enterprise edition are normalised
   by it on read.
7. **ADR 0120's hues keep their meaning.** `cat-1..8` become `cat-N`, `cat-N-text`, `cat-N-subtle`,
   `cat-N-line` (formerly `-solid`, `-ink`, `-soft`, `-line`); the accent stays one and stays for actions
   (`primary`).
8. **Provenance.** The Radix Colors scales the hues derive from are carried by the design system's own
   notices; `NOTICE` names the design system and the attributions it carries.

9. **The console wears the design system (`apps/web`).** `globals.css` imports `@graalsystems/tailwind/preset.css`,
   the compatibility layer `@graalsystems/tailwind/compat/tranibor.css` (the console's former utility names and
   `--tranibor-*` aliases resolve to `--g-*` roles) and `@graalsystems/react/styles.css`; `styles/theme.css` keeps
   only what is the console's own. The Radix-derived palette and the `geist` package are gone
   (`@graalsystems/fonts` carries Geist). The mode is `data-mode="dark|light"` on `<html>` (head script,
   preferences, the `dark:` variant); `data-theme` is the design system's word for the brand and the
   console does not set it. A served theme is applied by `lib/served-theme.ts`: `themeCss` is `toCss` of
   `@graalsystems/theme` under `:root:root` (`sanitizeTheme` runs `normaliseLegacy` first, for a theme in the former names); `toCss`
   writes the whole palette of every theme, so `themeCss` returns an empty string when the theme overrides
   nothing and the page carries no inline stylesheet for the default look. The look changes on purpose
   (Graphite indigo, 6 px controls, 8 px surfaces). The console's bundle ceiling
   (`apps/web/scripts/bundle-budget.mjs`) moves from 4000 to 4050 kB: running `toCss` and `normaliseLegacy`
   in the browser brings the colour science of `@graalsystems/tokens` (about 100 kB in one chunk); the build
   measures 4028 kB.
10. **The desktop windows and the documentation site.** The three desktop windows link `graal.css`
    (`@graalsystems/outputs`' `standalone-auto.css`, copied to `apps/desktop/ui/graal.css` by `pnpm theme:defaults`
    and checked by the drift test) and use its `.g-*` classes; `style.css` keeps only layout. The
    Docusaurus site (`website/`) maps Infima's variables onto the `--g-*` roles in `custom.css`, imports
    `@graalsystems/tokens` and `@graalsystems/fonts`, and mirrors its colour mode onto `data-mode`.
11. **The design system is not the data platform.** ADR 0079 keeps Tranibor free of any dependency on
    graal, the data platform, and its test refuses the name in what ships. The design system carries the
    same name because the same publisher ships it (`@graalsystems/*`, theme ids `graal` and `graal-night`); it is
    a library of styles resolved at build time, it reaches no runtime, and Tranibor still installs and
    runs with no graal deployed. `tests/licences/test_independent_products.py` therefore allows a fourth
    thing: the name in the files that consume the design system, listed one by one
    (`DESIGN_SYSTEM_FILES`) plus the two trees of copied data. Those files still may not hold the name in
    the shape of a dependency (a `GRAAL_*` setting, a host, a port, a client), and an entry that no longer
    names the design system is refused, so the list only shrinks unless a new file consumes it.

## Consequences

- A customer theme is written once, in one vocabulary, for the console, the site and the sign-in pages.
- The API's tests stop copying the console's budget by hand; a change to a threshold is a change to
  `budget.json` upstream, a `pnpm theme:defaults`, and the conformance suite says whether Python agrees.
- `jsonschema` becomes a declared dependency of `apps/api` (it was locked through the core).
- A plugin that provides a theme in the former names keeps working for the window, with warnings in the log
  of the validation, and sees its theme served in the new names.
- In the API: no import crosses a boundary it did not, no router imports a private name, no organisation
  lookup and no API path is added.
- The `@graalsystems/*` packages are consumed from npm at the exact version 0.1.0, locked in `apps/web` and
  `website`. Their scope is the name of the publisher's organisation, which ADR 0156 keeps in one definition:
  `tools/publishing_identity.py` leaves these packages' full names alone (`DESIGN_SYSTEM_PACKAGES`), because a
  dependency does not move when the publication does. Any other `@graalsystems/…` is still the identity's.
- The one ceiling that moves is the console's bundle budget (point 9), and the one allowlist that moves is
  the licence guard's list of design system files (point 11); no other ratchet or allowlist of ADR 0099
  moves for the console, the desktop or the site.

## Not decided here

The enterprise edition's reading of stored layers and the Android app are separate changes.
