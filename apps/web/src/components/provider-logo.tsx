// SPDX-License-Identifier: Apache-2.0
import { HardDrive } from "lucide-react";
import { cn } from "@/lib/cn";
import { MARK_PATHS, type MarkId } from "./provider-marks";

/**
 * The mark of a model provider (ADR 0259): its real mark, drawn inline from bundled path data
 * (`provider-marks.ts`, source and licence in THIRD_PARTY_NOTICES.md), on a neutral tile. Nothing is
 * fetched: the console's CSP allows no outside image. A mark is its owner's trademark, so it always
 * sits with the provider's name (the accessible label) and says who serves a model, never who endorses
 * the console. A provider with no mark keeps a neutral tile with its first letter.
 */

export interface ProviderMark {
  /** The name shown beside the mark. */
  label: string;
  /** One or two letters: what an unknown provider's tile shows. */
  monogram: string;
  /** The bundled mark; `null` for a provider that has none (the tile shows the monogram). */
  mark: MarkId | "local" | null;
}

const KNOWN: Array<{ match: RegExp; mark: ProviderMark }> = [
  { match: /^openai$/, mark: { label: "OpenAI", monogram: "O", mark: "openai" } },
  { match: /^azure(_ai|_text)?$|^azure[-/]/, mark: { label: "Azure OpenAI", monogram: "Az", mark: "azure" } },
  { match: /^anthropic$/, mark: { label: "Anthropic", monogram: "A", mark: "anthropic" } },
  { match: /^mistral(ai)?$|^codestral$/, mark: { label: "Mistral AI", monogram: "M", mark: "mistral" } },
  { match: /^(google|gemini|vertex_ai|vertex_ai-[a-z-]+|vertex)$/, mark: { label: "Google", monogram: "G", mark: "google" } },
  { match: /^(bedrock|sagemaker)$/, mark: { label: "AWS Bedrock", monogram: "Bd", mark: "bedrock" } },
  { match: /^ollama(_chat)?$/, mark: { label: "Ollama", monogram: "Ol", mark: "ollama" } },
  { match: /^(vllm|hosted_vllm)$/, mark: { label: "vLLM", monogram: "V", mark: "vllm" } },
  { match: /^openrouter$/, mark: { label: "OpenRouter", monogram: "OR", mark: "openrouter" } },
  // The vendors a catalogue names (S106-20); an OpenRouter-style id's first segment is one of them.
  { match: /^nvidia$/, mark: { label: "NVIDIA", monogram: "N", mark: "nvidia" } },
  { match: /^meta(-llama)?$/, mark: { label: "Meta", monogram: "M", mark: "meta" } },
  { match: /^deepseek(-ai)?$/, mark: { label: "DeepSeek", monogram: "D", mark: "deepseek" } },
  { match: /^qwen$/, mark: { label: "Qwen", monogram: "Q", mark: "qwen" } },
  { match: /^alibaba$/, mark: { label: "Alibaba", monogram: "A", mark: "qwen" } },
  { match: /^x-?ai$/, mark: { label: "xAI", monogram: "x", mark: "xai" } },
  { match: /^z-?ai$/, mark: { label: "Z.ai", monogram: "Z", mark: "zai" } },
  { match: /^moonshot(ai)?$/, mark: { label: "Moonshot AI", monogram: "Mo", mark: "moonshot" } },
  { match: /^cohere$/, mark: { label: "Cohere", monogram: "C", mark: "cohere" } },
  { match: /^perplexity$/, mark: { label: "Perplexity", monogram: "P", mark: "perplexity" } },
  { match: /^microsoft$/, mark: { label: "Microsoft", monogram: "Mi", mark: "microsoft" } },
  { match: /^local$/, mark: { label: "Local", monogram: "Lo", mark: "local" } },
];

/** The mark for a provider string the gateway gave; an unknown provider keeps its own name and first letter. */
export function providerMark(provider: string | null | undefined): ProviderMark | null {
  const name = provider?.trim();
  if (!name) return null;
  const key = name.toLowerCase();
  // `openrouter/<vendor>/<model>`: the vendor's mark when it has one (who made it); the provider that serves
  // it stays a separate fact, said by "Served by".
  const routed = /^openrouter\/([^/]+)\//.exec(key);
  if (routed) {
    const vendor = providerMark(routed[1]);
    if (vendor?.mark) return vendor;
    // A vendor with no mark: the aggregator's own, so a person still sees who serves it.
    return providerMark("openrouter");
  }
  const known = KNOWN.find((k) => k.match.test(key));
  return known?.mark ?? { label: name, monogram: name.charAt(0).toUpperCase(), mark: null };
}

export function ProviderLogo({
  provider,
  className,
  size = "md",
}: {
  provider: string | null | undefined;
  className?: string;
  size?: "sm" | "md";
}) {
  const mark = providerMark(provider);
  if (!mark) return null;
  const glyph = size === "sm" ? "size-3" : "size-4";
  return (
    <span
      role="img"
      aria-label={mark.label}
      title={mark.label}
      data-provider={mark.label}
      data-mark={mark.mark ?? "none"}
      className={cn(
        "inline-flex shrink-0 select-none items-center justify-center rounded-md border border-line bg-surface-muted font-mono font-semibold leading-none text-ink",
        size === "sm" ? "size-5 text-[10px]" : "size-6 text-[11px]",
        className,
      )}
    >
      {mark.mark === "local" ? (
        <HardDrive aria-hidden className={glyph} strokeWidth={1.75} />
      ) : mark.mark ? (
        <svg aria-hidden viewBox="0 0 24 24" className={glyph} fill="currentColor" fillRule="evenodd">
          {MARK_PATHS[mark.mark].map((d) => (
            <path key={d} d={d} />
          ))}
        </svg>
      ) : (
        mark.monogram
      )}
    </span>
  );
}
