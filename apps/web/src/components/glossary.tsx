// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useMessages, type MessageKey } from "@/lib/i18n";

/**
 * How agents, skills, connectors and clients fit together: the question of the review of 7 Oct:
 * "it mixes agents, MCPs and API connectors, it is blurry". Four notions, one sentence
 * each, and the path of a request from end to end. Placed on each of the four pages; the notion of
 * the page one is on leads nowhere.
 */
export type NotionDuGlossaire = "agents" | "skills" | "connectors" | "clients";

export const NOTIONS: {
  cle: NotionDuGlossaire;
  terme: MessageKey;
  href: string;
  definition: MessageKey;
}[] = [
  {
    cle: "agents",
    terme: "partsA.glossary.agent.term",
    href: "/agents",
    definition: "partsA.glossary.agent.definition",
  },
  {
    cle: "skills",
    terme: "partsA.glossary.skill.term",
    href: "/skills",
    definition: "partsA.glossary.skill.definition",
  },
  {
    cle: "connectors",
    terme: "partsA.glossary.connector.term",
    href: "/connectors/installed",
    definition: "partsA.glossary.connector.definition",
  },
  {
    cle: "clients",
    terme: "partsA.glossary.client.term",
    href: "/integrations",
    definition: "partsA.glossary.client.definition",
  },
];

export function Glossary({
  ici,
  ouvert = false,
}: {
  ici: NotionDuGlossaire;
  ouvert?: boolean;
}) {
  const { t } = useMessages();
  return (
    <details
      open={ouvert}
      data-testid="glossary"
      className="max-w-3xl rounded border border-line bg-surface px-3 py-2 text-sm"
    >
      <summary className="cursor-pointer text-ink-muted">
        {t("partsA.glossary.summary")}
      </summary>
      <dl className="mt-2 space-y-1.5">
        {NOTIONS.map((notion) => (
          <div key={notion.cle} className="flex gap-2">
            <dt className="w-24 shrink-0 font-medium">
              {notion.cle === ici ? (
                <span aria-current="page">{t(notion.terme)}</span>
              ) : (
                <Link href={notion.href} className="underline">
                  {t(notion.terme)}
                </Link>
              )}
            </dt>
            <dd className="text-ink-muted">{t(notion.definition)}</dd>
          </div>
        ))}
      </dl>
      <ol
        aria-label={t("partsA.glossary.flow")}
        className="mt-3 flex flex-wrap items-center gap-1 text-xs text-ink-muted"
      >
        <li>{t("partsA.glossary.step1")}</li>
        <li aria-hidden="true">→</li>
        <li>{t("partsA.glossary.step2")}</li>
        <li aria-hidden="true">→</li>
        <li>{t("partsA.glossary.step3")}</li>
        <li aria-hidden="true">→</li>
        <li>{t("partsA.glossary.step4")}</li>
      </ol>
      <p className="mt-2 text-xs text-ink-muted">
        {t("partsA.glossary.supplier")}
      </p>
    </details>
  );
}
