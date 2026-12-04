// SPDX-License-Identifier: Apache-2.0
"use client";

import { ProviderLogo } from "@/components/provider-logo";
import { useMessages } from "@/lib/i18n";
import { prettyModelName } from "@/lib/model-name";
import type { ResolvedModel } from "@/lib/model-resolution";

/**
 * A model as a person names it (OR-1204-03, owner review of 2026-12-04: "I want to see the model behind it:
 * <provider logo> <model name and version at the provider> (alias <alias>)"). The name is the provider's
 * model when the gateway's operator states it, else the gateway's upstream model when it carries a version,
 * else the organisation's own name for it; the alias is the profile the agent asked for, or the gateway
 * name. The whole route (profile → gateway name → upstream → provider's model) is the tooltip.
 */
export function modelLabelParts(row: ResolvedModel): {
  name: string;
  alias: string | null;
  route: string[];
  versioned: boolean;
} {
  const fromProvider = prettyModelName(row.providerModel);
  const fromUpstream = prettyModelName(row.upstream);
  const renamed = row.displayName !== row.modelName ? row.displayName : null;
  const chosen =
    fromProvider ??
    (fromUpstream?.versioned ? fromUpstream : null) ??
    (renamed ? { name: renamed, versioned: true } : null) ??
    fromUpstream ?? { name: row.modelName, versioned: false };
  const alias = row.profile ?? (chosen.name !== row.modelName ? row.modelName : null);
  const route = [
    row.profile ? `profile:${row.profile}` : null,
    row.modelName,
    row.upstream,
    row.providerModel,
  ].filter((step, i, all): step is string => step != null && all.indexOf(step) === i);
  return { name: chosen.name, alias, route, versioned: chosen.versioned };
}

export function ModelLabel({ row }: { row: ResolvedModel }) {
  const { t } = useMessages();
  const { name, alias, route, versioned } = modelLabelParts(row);
  const said = route.join(" → ");
  const note = !row.providerModel && !versioned ? t("agents.model.unversioned") : null;
  return (
    <span
      className="inline-flex flex-wrap items-center gap-x-1.5"
      title={note ? `${said}\n${note}` : said}
      data-testid="model-label"
    >
      <ProviderLogo provider={row.vendor} size="sm" />
      <span className="font-medium" data-verbatim>
        {name}
      </span>
      {alias && (
        <span className="text-xs text-ink-muted">
          ({t("agents.model.alias", { alias })})
        </span>
      )}
      <span className="sr-only">
        {t("agents.model.route", { route: said })}
        {note ? `. ${note}` : ""}
      </span>
    </span>
  );
}
