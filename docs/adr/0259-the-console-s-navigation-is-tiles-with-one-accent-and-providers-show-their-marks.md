# 0259 — The console's navigation is tiles with one accent, and providers show their marks

- **Status**: proposed, 2026-12-02, by the product owner's decisions D5 and D7 of that day (plan
  [PLAN-2026-12-02-agents-at-work](../plan/PLAN-2026-12-02-agents-at-work.md), stream S91)
- **Concerns**: `apps/web/src/components/shell/sidebar.tsx`, `components/shell/navigation.tsx`
  (`GROUP_HUES`), `styles/theme.css`, `app/globals.css`, `components/provider-logo.tsx`,
  `lib/model-resolution.ts`, `THIRD_PARTY_NOTICES.md`; amends [ADR 0120](0120-colour-orients.md) (a
  section of the navigation no longer has a hue) and [ADR 0043](0043-the-console-s-look.md) (§6 shapes stay
  square, §8 the shell); keeps the accent and the contrast budget of ADR 0043 §3 and
  [ADR 0064](0064-a-theme-is-data-the-console-applies.md)

## Context

The audit of 2026-12-02 (plan §0, points 4 and 6) found two things on screen that the product owner
reviewed from mock-ups.

**The navigation.** `sidebar.tsx` and `navigation.tsx` draw Lucide icons in a 240 px column, each group in
its own hue (`GROUP_HUES`: Work indigo, Library teal, Organisation orange; ADR 0120, S55-01, S55-11), the
active row on `accent-soft`, a 52 px rail of bare icons when folded. The hues were meant to orient
(ADR 0120 §2), but in the navigation they turn a list into three competing colours, and the one place
that must say "you are here" says it with a tint that the group's hue already uses. The product owner
compared variants on 2026-12-02 and chose **tiles**: each icon in a small neutral tile, the active
row's tile filled with the accent, the menu a rounded panel.

**The providers.** `provider-logo.tsx` draws a letter on a tile, on purpose: the console's content policy
allows no outside image and a mark is a trademark. Only the agent's Composition card uses it; the agent
list shows no provider, the builder's model select, `/admin/models`, the workflow step panel and the run
view show text. The product owner decided on **the real marks**.

## Decision

### The navigation

1. **A panel.** The navigation is a rounded panel (radius 14 px by default, themeable, a 1 px border, 10 px inset) inside the
   sidebar column. The column keeps its darker shade (ADR 0043 §3: "the sidebar darker than the page" still
   holds, measured by the same test); the panel is the raised surface (`--tranibor-raised`). It holds a
   header (a 26 px square carrying the accent and the product's mark, the product's name, a 28 px "new"
   button), the groups, and a footer (the person's avatar, name and organisation).
2. **A row is a tile and a label.** A row is 36 px high with a 9 px radius: a 26 px tile (7 px radius,
   neutral surface, a 1 px inset border, the icon at 15 px and stroke 1.75 in the muted ink) and the
   label at 13.5 px. A group's title is 11 px, uppercase by CSS (ADR 0043 §7), muted.
3. **The active row is the only coloured one.** Its row takes the raised surface, its label turns
   to the body ink in semibold, and its tile is **filled with the accent** with a white icon. A count (the
   inbox) is an accent pill with white text. Nothing else in the navigation is coloured: a hover is the
   raised surface, a focus is the accent ring (ADR 0043 §3).
   *Amended (S91-33, product owner's review of 2026-12-22: "the menu is dense and hard to see")*: a row's
   label at rest is in the **body ink**, not the muted ink: muted labels read as disabled. The current row
   still differs by its semibold label, its raised surface and its filled tile; the tiles' icons and the
   groups' titles stay muted. A label stays on one line and is cut with an ellipsis, never wrapped. The
   person's recent resources are **a section of their own** after the Work group, captioned like the groups,
   three at most, each icon on the tiles' axis; they no longer sit under Ask, inside the group.
   *Amended again (S91-33, the product owner's choice the same day)*: the organisation's menu lists thirteen entries
   instead of seventeen (Models included, S106-16). The memories are a tab of **Knowledge** and the plugins a tab of **Connectors** (each space's
   entry stays current on them, and their headers keep their own icon); **Spend** and **Integrations** are sections
   of the administration, listed after its overview, with their addresses unchanged (`/costs`, `/integrations`), and
   the Organisation group keeps **Admin** alone.
   *Amended again (S91-39, product owner's review of 2026-12-23)*: **Integrations** leaves the administration. Connecting
   one's own assistant is a person's gesture, with their own token, and any member makes it: the page is **Connect my
   assistant**, opened from the menu under the person's name, its address unchanged (`/integrations`). The sidebar stays the
   organisation's on it, with no current entry. A project keeps its own **Integrations** entry, on the project's door.
4. **One accent.** The accent is the theme's (`--tranibor-accent` and its roles in `theme.css`); no hex is written
   in a component. A served theme (ADR 0064) changes **colours only**: it recolours the panel, the tiles
   and the active fill through the same tokens, and can never move, resize or remove a tile. Light mode is
   the same layout on the light tokens: a white-ish panel on the page's shade, the same tile, the same
   fill. The contrast budget of ADR 0043 §3 gains one line, measured in both modes by
   `tests/theme-contraste.test.ts`: the white icon and the white count on the accent at 4.5:1 at rest.
5. **Folded, the tiles stay.** The 52 px rail keeps the panel, the tile of each row (the active one
   filled), the count as a dot on its tile, and each label as the tile's tooltip and accessible name. The
   choice stays in the browser (`SIDEBAR_KEY`), applied before the first paint, as ADR 0043 §8 says.
   Below 1280 px the "menu" drawer shows the same rows with 44 px targets.
6. **Hues leave the navigation, stay in the content.** The navigation no longer tints an icon by its
   group. `GROUP_HUES` stays for what it also feeds, the header of each page of a family (ADR 0120, S55-02
   to S55-11), and ADR 0120's categorical palette stays for a workflow's chip, cards, pills, the workflow
   families and the settings page's groups. ADR 0120 §2 reads "a workflow, a group of settings, the
   header of a page of a family" where it read "a section of the navigation".
7. **Shapes.** ADR 0043 §6 ("shapes stay square, except pills and dots") is amended for **this panel
   only**: its radii (14, 9, 7 px) are the exception, and the rest of the console keeps its 1 px square
   shapes.
   *Amended (S91-31)*: the radii are not literals. They are the tokens `--radius-panel` (14 px),
   `--radius-nav-item` (9 px) and `--radius-tile` (7 px), each derived from the radius scale a served theme
   sets (`radius.surface`), with the values above as the default and the ceiling. A theme that squares the
   surfaces (`radius.surface: 0`) squares the panel, the rows and the tiles too, with no extra field.

### The providers' marks

8. **Real marks, bundled.** `ProviderLogo` draws each provider's official mark as an inline `<svg>`
   whose paths live in the console's code. No image, font or script is fetched, so the CSP stays as it is
   and a test (the content-policy test) fails on any outside URL in the bundle. The mark uses
   `currentColor` where the brand's own is monochrome, so it follows the theme, and its own colours where
   a mark cannot be read without them.
9. **The providers**: OpenAI, Anthropic, Mistral, Google (Gemini, Vertex AI), Azure, AWS (Bedrock,
   SageMaker), Ollama, vLLM and "local", OpenRouter. The string the gateway gives is matched as
   `providerMark` does today, and OpenRouter is added to the known providers (ADR 0258). **An unknown
   provider** keeps the neutral tile of the navigation with its first letter, and its own name beside it:
   nothing is guessed from a name that matches no entry.
10. **Provenance and licence.** A mark enters the console only from a source whose licence allows
    redistribution, taken **per mark** and recorded in `THIRD_PARTY_NOTICES.md` (source, version or commit,
    licence, the mark's file): Simple Icons (CC0 1.0) where the provider is listed, else
    `@lobehub/icons-static-svg` (MIT). A mark that neither source offers falls back to the neutral tile
    and is named in the notices as such. Choosing a licence for the file does not grant the brand: a
    mark is a trademark, and its owners' guidelines apply to its use (a provider's name beside it, never
    an altered or recoloured mark presented as endorsement); a provider's request that its mark be
    removed is honoured by removing it.
11. **Where a model appears, its provider's mark appears.** The agent list, the builder's model select
    (`components/agents/builder.tsx`), `/admin/models` (`components/model-catalogue.tsx`), the
    Composition card, the workflow step panel (`components/workflows/step-details.tsx`) and the run
    view (`components/journey/step-panel.tsx`). The provider comes from the catalogue
    (`lib/model-resolution.ts`); a model the catalogue does not know shows no mark and no tile, never a
    wrong one. A mark is decoration with the provider's name as its label beside it (ADR 0043 §2: never
    colour or shape alone), so a screen reader hears the name once.

## What this does not cover

- **The top bar, the pages' headers and the Home tiles**: unchanged.
- **A second layout for the navigation** (a top bar, a different order): an operator's theme changes
  colours only (ADR 0064).
- **Marks for models' makers when they differ from the provider** (a Llama served by Bedrock shows
  AWS): the provider is what is billed and governed; a model's maker is not a decision here.
- **Marks in the CLI or the docs**: the console only.

## Consequences

- The navigation says where one is with one signal, in one colour, and a brand theme gives the whole
  panel its accent by recolouring one token.
- The navigation loses its three hues; page headers keep theirs. ADR 0120 keeps its palette and its test.
- The console carries a few kilobytes of SVG paths and a licence notice per source; adding a provider
  is a code change with a notice, not a configuration.
- The mark of a provider an organisation declares in the console (ADR 0258) is the mark of its **kind**
  (OpenRouter, Azure, Ollama); a self-named gateway shows the neutral tile.
- S91-09 delivers the navigation, S91-08 the marks; neither waits for the other.

## Alternatives rejected

- **Keep the group hues and add the tiles.** Three hues plus an accent on one column is what the product
  owner's review called noisy; the hues have a better use on content.
- **Fetch the marks from the providers or a CDN.** The CSP forbids it, and a console that cannot reach the
  internet (an air-gapped installation) would show holes.
- **Keep the monograms.** Safe, but a letter does not say which provider at a glance; the product owner
  chose recognisability. The monogram remains the neutral fallback.
- **Draw our own marks.** An imitation is neither the mark nor clearly not the mark.
- **One icon pack for everything.** No single pack lists every provider under a licence that allows it;
  the source is chosen per mark and recorded.
