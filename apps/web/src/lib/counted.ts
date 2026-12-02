// SPDX-License-Identifier: Apache-2.0
/** A count said in words in the rendered locale (ADR 0241): the singular or the plural message. */
import { renderedLocale, tl, type MessageKey } from "./i18n";

/**
 * `one` for a single thing, else `many`, with `{n}` and `values` filled in. French also says the singular
 * for zero ("0 document"), English the plural ("0 documents").
 */
export function counted(
  n: number,
  one: MessageKey,
  many: MessageKey,
  values: Record<string, string | number> = {},
): string {
  const single = n === 1 || (n === 0 && renderedLocale() === "fr");
  return tl(single ? one : many, { n, ...values });
}
