# 0274 — The French message modules ship without their keys

- **Status**: proposed, 2026-12-08
- **Concerns**: the console's bundle (`apps/web/next.config.mjs` `turbopack.rules`,
  `apps/web/scripts/catalogue-loader.mjs`, `apps/web/scripts/bundle-budget.mjs`); the message catalogues of
  [ADR 0241](0241-the-console-speaks-its-person-s-language.md) (`apps/web/src/lib/i18n/messages/*.fr.ts`)

## Context

The bundle budget (`scripts/bundle-budget.mjs`) counts every JavaScript chunk the console serves. Since
ADR 0241 the English catalogue ships with every page and the French one is a chunk of its own; together they
are about a fifth of the total. Every French message module repeats the keys of its English module: about
7,000 keys, 211 kB of the French chunk, which carry nothing the English module does not already carry. The
budget was raised twenty times in two months, most of them by a few kilobytes of new messages; main went over
it again on 2026-12-08 (finding #2717).

Lazy loading does not lower this total (a chunk fetched on demand is counted), and dropping the keys from the
source would cost what makes the catalogues safe to edit: a French module typed as a record of the English
keys, which `tsc` and `tests/i18n-catalogue.test.tsx` check.

## Decision

1. **The source keeps its keys.** `messages/<area>.fr.ts` stays a `Record<keyof typeof english, string>`; the
   types, the tests and the catalogue checks read it as it is written.
2. **The bundler drops them.** A webpack loader, run by Turbopack on `src/lib/i18n/messages/*.fr.ts` only
   (`next.config.mjs`, `turbopack.rules`), writes each message under the position of its key in the sibling
   English module (`12: "…"` for `"agents.x": "…"`) and rebuilds the keyed record from `Object.keys(english)`
   when the module loads. The English module ships with every page, so nothing is downloaded twice.
3. **A module the loader does not recognise fails the build**: a French key the English module lacks, or a
   module without its `import type { <area> as english }` and `export const <area>: Record<…>` lines. A wrong
   catalogue is never shipped quietly.
4. **The English modules and `lib/i18n/fr.ts` are not touched**: the English keys are looked up at run time,
   and `fr.ts` (about 600 keys) mixes its own keys with the spread modules.

**Amended on 2026-12-24**: the same loader also reads `lib/i18n/fr.ts` and the English modules. English
neighbours share the prefix of their keys, put back when the module loads; a French message written like its
English one is not shipped twice. The sources, the types and the rule of point 3 are unchanged. The live build
goes from 4,810 to 4,581 kB (about 43 kB once compressed), the demo's scripted stream left out included.

## Consequences

- The build measures about 170 kB less (with the two other changes of #2717, main at 86a5f054c goes from 3949 kB to
  3746 kB on 2026-12-08), with the budget unchanged.
- `tests/catalogue-loader.test.ts` loads every indexed French module and compares it with its source, checks
  that no key is left in it, and that `next.config.mjs` runs the loader on these files and not on others.
- A French message module must keep the shape the loader reads (one `"key":` per line, as Prettier writes it);
  a new area follows the same two lines. The loader refuses anything else at build time.
- The French chunk now depends on the order of the English module's keys at run time, which JavaScript
  guarantees for string keys (insertion order).
