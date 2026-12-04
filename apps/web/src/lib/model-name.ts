// SPDX-License-Identifier: Apache-2.0
/**
 * A provider's model id in the words its maker uses (OR-1204-03): `anthropic/claude-sonnet-5-5` is
 * "Claude Sonnet 5.5", `openai/gpt-6-luna` is "GPT-6 Luna", `gemini-2.5-pro` is "Gemini 2.5 Pro". An id no
 * rule knows keeps its own spelling, without the provider's prefix. A pure function, so a test pins it.
 *
 * `versioned` says whether the id carried a version: an alias such as `tranibor-claude-sonnet` names a
 * family ("Claude Sonnet") and not the model behind it, and the page says so rather than guessing one.
 */

export interface ModelName {
  name: string;
  versioned: boolean;
}

const TIERS = "opus|sonnet|haiku";
const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1);
/** `5-5` or `5.5` → `5.5`; a trailing date (`-20250929`) is not a version. */
const version = (major: string, minor?: string) => (minor ? `${major}.${minor}` : major);

export function prettyModelName(id: string | null | undefined): ModelName | null {
  const raw = id?.trim();
  if (!raw) return null;
  const bare = raw.includes("/") ? raw.slice(raw.lastIndexOf("/") + 1) : raw;
  const lower = bare.toLowerCase();
  // Claude, current naming: claude-sonnet-5-5, claude-opus-4-1-20250805, claude-haiku-4.5.
  let m = new RegExp(`claude-(${TIERS})-(\\d+)(?:[-.](\\d{1,2}))?(?![0-9])`).exec(lower);
  if (m) return { name: `Claude ${capital(m[1]!)} ${version(m[2]!, m[3])}`, versioned: true };
  // Claude, older naming: claude-3-5-sonnet-20241022, claude-3-opus.
  m = new RegExp(`claude-(\\d+)(?:[-.](\\d{1,2}))?-(${TIERS})`).exec(lower);
  if (m) return { name: `Claude ${version(m[1]!, m[2])} ${capital(m[3]!)}`, versioned: true };
  // An alias that only names the family: tranibor-claude-sonnet.
  m = new RegExp(`claude-(${TIERS})(?![a-z0-9])`).exec(lower);
  if (m) return { name: `Claude ${capital(m[1]!)}`, versioned: false };
  // GPT: gpt-6-luna, gpt-5.4-mini, gpt-4o.
  m = /(?:^|[-_])gpt-(\d[\w.]*)((?:-[a-z][a-z0-9]*)*)$/.exec(lower);
  if (m) {
    const rest = m[2]!
      .split("-")
      .filter(Boolean)
      .map((w) => (w === "mini" || w === "nano" ? w : capital(w)));
    return { name: [`GPT-${m[1]}`, ...rest].join(" "), versioned: true };
  }
  // Gemini: gemini-2.5-pro, gemini-3-flash.
  m = /gemini-(\d+(?:\.\d+)?)((?:-[a-z][a-z0-9]*)*)$/.exec(lower);
  if (m) {
    const rest = m[2]!.split("-").filter(Boolean).map(capital);
    return { name: [`Gemini ${m[1]}`, ...rest].join(" "), versioned: true };
  }
  return { name: bare, versioned: /\d/.test(bare) };
}
