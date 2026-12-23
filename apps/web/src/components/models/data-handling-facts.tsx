// SPDX-License-Identifier: Apache-2.0
"use client";

import type { ReactNode } from "react";
import { Badge } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { isWebAddress } from "@/lib/library-models";
import type { Translate } from "@/lib/next-step";
import { FACTS, type FactName, type FactSource } from "@/lib/model-facts";
import type { ModelDataHandling } from "@/lib/types";

/** The sentences are the Library page's own (`partsB.libraryModels.detail.data.*`): one wording for both pages. */
const D = "partsB.libraryModels.detail.";
const key = (name: string) => `${D}${name}` as MessageKey;

const LABEL: Record<FactName, string> = {
  retention_days: "data.retention",
  training_use: "data.training",
  hosting: "data.hosting",
  region: "data.region",
  assurance: "data.assurance",
  terms_ref: "data.terms",
};
const HOSTING = { on_premise: "data.hostingOnPremise", vendor: "data.hostingVendor", aggregator: "data.hostingAggregator" } as const;
const ASSURANCE = { contract: "data.assuranceContract", declared: "data.assuranceDeclared" } as const;

/** One fact: its label, then its value (or "Not stated" in words, never an empty cell). */
function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <>
      <dt className="pt-0.5 text-xs text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </>
  );
}

/** One fact of a model's data handling as words; a fact nobody states says so, never an empty cell. */
export function factValue(t: Translate, fact: FactName, facts: ModelDataHandling | null | undefined): ReactNode {
  const unknown = <span className="text-ink-muted">{t(key("notStatedByProvider"))}</span>;
  switch (fact) {
    case "retention_days": {
      const days = facts?.retention_days;
      if (days == null) return unknown;
      if (days <= 0) return t(key("data.retentionNone"));
      return days === 1 ? t(key("data.retentionOne")) : t(key("data.retentionDays"), { n: days });
    }
    case "training_use":
      return facts?.training_use == null ? unknown : t(key(facts.training_use ? "data.trainingYes" : "data.trainingNo"));
    case "hosting":
      return facts?.hosting ? t(key(HOSTING[facts.hosting])) : unknown;
    case "region":
      return facts?.region ? t(key("data.regionIn"), { region: facts.region }) : unknown;
    case "assurance":
      return t(key(facts?.assurance ? ASSURANCE[facts.assurance] : "data.assuranceNone"));
    case "terms_ref": {
      const ref = facts?.terms_ref?.trim();
      if (!ref) return unknown;
      return isWebAddress(ref) ? (
        <a href={ref} target="_blank" rel="noreferrer noopener" data-verbatim>
          {ref}
        </a>
      ) : (
        <span data-verbatim>{ref}</span>
      );
    }
  }
}

/** "Declared by the provider" or "Attested by an administrator"; nothing for a fact nobody states. */
export function SourceBadge({ source }: { source: FactSource }) {
  const { t } = useMessages();
  if (!source) return null;
  return (
    <Badge tone={source === "administrator" ? "accent" : "neutral"} variant="soft" data-testid={`source-${source}`}>
      {t(source === "administrator" ? "partsB.modelEntry.source.administrator" : "partsB.modelEntry.source.provider")}
    </Badge>
  );
}

/**
 * What a model does with the data it receives, each fact with who says so. `sourceOf` answers per fact: the
 * administrator's page knows it field by field.
 */
export function DataHandlingFacts({
  facts,
  sourceOf,
}: {
  facts: ModelDataHandling | null | undefined;
  sourceOf: (fact: FactName) => FactSource;
}) {
  const { t } = useMessages();
  return (
    <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-6 gap-y-2" data-testid="data-handling">
      {FACTS.map((fact) => (
        <Fact key={fact} label={t(key(LABEL[fact]))}>
          <span className="flex flex-wrap items-center gap-2" data-testid={`fact-${fact}`}>
            <span>{factValue(t, fact, facts)}</span>
            <SourceBadge source={sourceOf(fact)} />
          </span>
        </Fact>
      ))}
    </dl>
  );
}
