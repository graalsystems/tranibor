// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ProviderLogo, providerMark } from "@/components/provider-logo";
import { api } from "@/lib/api";
import { resolveModel } from "@/lib/model-resolution";
import { useSession } from "@/lib/session";

/**
 * The provider of a model, from the catalogue the console already caches (`lib/model-resolution.ts`),
 * else from the `provider/` prefix of a gateway name. A model the catalogue does not know and whose
 * name says nothing gives `null`: no mark is better than a wrong one (ADR 0259 §11).
 */
export function useModelProvider(model: string | null | undefined, known?: string | null): string | null {
  const { org } = useSession();
  const name = model?.trim() || null;
  const catalogue = useQuery({
    queryKey: ["model-catalogue", org],
    queryFn: () => api.modelCatalogue(org),
    retry: false,
    enabled: Boolean(name) && !known,
  });
  if (known) return known;
  if (!name) return null;
  const resolved = resolveModel(name, catalogue.data)[0]?.provider ?? null;
  if (resolved) return resolved;
  const prefix = name.includes("/") ? name.split("/", 1)[0]! : null;
  return prefix && providerMark(prefix)?.mark ? prefix : null;
}

/** The mark of the provider that serves a model, where a model is named; nothing when the provider is not known. */
export function ModelMark({
  model,
  provider,
  size = "sm",
  className,
}: {
  model: string | null | undefined;
  /** The provider when the caller already holds it (a usable model, a catalogue entry). */
  provider?: string | null;
  size?: "sm" | "md";
  className?: string;
}) {
  const found = useModelProvider(model, provider);
  return found ? <ProviderLogo provider={found} size={size} className={className} /> : null;
}
