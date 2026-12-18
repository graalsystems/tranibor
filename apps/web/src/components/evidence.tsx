// SPDX-License-Identifier: Apache-2.0
"use client";

import { Provenance } from "@/components/provenance";
import { Card, Empty } from "@/components/ui";
import { toSentenceCase } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import { checkRows } from "@/lib/checks";
import { DELIVERY_FACTS, evidenceValue } from "@/lib/neutral-names";
import { evidenceProvenance } from "@/lib/provenance";
import type { Run } from "@/lib/types";

type Evidence = NonNullable<NonNullable<Run["result"]>["evidence"]>;

/**
 * A step's evidence.
 *
 * A processed file, a profile shortlist or a letter have neither tests nor
 * coverage: showing "tests: ✗ · lint: - · typing: -" for them was wrong, and
 * the mistake was visible on screen before being visible in the contract. The facts
 * the trade has named (`evidence.facts`) therefore come first, and the software's measures
 * (named facts too since ADR 0181 C2) are shown only if they were filled in.
 *
 * Each line says where it comes from (ADR 0045): observed if the platform measured it
 * (`evidence.measured` lists `facts.<name>`), declared if it comes only from the agent's account.
 */
export function EvidencePanel({ evidence }: { evidence?: Evidence }) {
  const { t } = useMessages();
  // [label, value, contract field]: the field says, through `measured`, who established it.
  const facts: [string, string | number | boolean, string][] = Object.entries(
    evidence?.facts ?? {},
  )
    .filter(([nom]) => !DELIVERY_FACTS.has(nom))
    .map(([nom, valeur]) => [nom, valeur, `facts.${nom}`]);
  // The proofs of software delivery, read as named facts (ADR 0181 C2).
  const proof = (name: string) =>
    evidenceValue(evidence as Record<string, unknown> | undefined, name);
  // What the step checked (ADR 0316); a runner's check replaces its former fact row.
  const checks = checkRows(evidence as Record<string, unknown> | undefined, t);
  const software: [string, string, string][] = [];
  const testsRun = proof("tests_run");
  if (testsRun != null && !checks.shown.has("tests")) {
    // Tests the declared command could not run here (ADR 0312 §1): partial, not ✓.
    const notRun = Number(proof("tests_not_run") ?? 0);
    const mark = !proof("tests_passed") ? "✗" : notRun > 0 ? "◐" : "✓";
    software.push([
      "tests",
      notRun > 0
        ? `${mark} ${t("partsA.evidence.testsNotRun", { run: String(testsRun), notRun: String(notRun) })}`
        : `${mark} ${testsRun}`,
      "facts.tests_passed",
    ]);
  }
  const lint = proof("lint");
  if (lint && !checks.shown.has("lint")) software.push(["lint", String(lint), "facts.lint"]);
  const typecheck = proof("typecheck");
  if (typecheck && !checks.shown.has("typecheck"))
    software.push([
      t("partsA.evidence.typing"),
      String(typecheck),
      "facts.typecheck",
    ]);
  const coverage = proof("coverage_delta");
  if (typeof coverage === "number") {
    software.push([
      t("partsA.evidence.coverage"),
      `${coverage > 0 ? "+" : ""}${coverage}`,
      "facts.coverage_delta",
    ]);
  }
  const rows = [...checks.rows, ...facts, ...software];

  return (
    <Card title={t("partsA.evidence.title")}>
      {rows.length === 0 ? (
        <Empty>{t("partsA.evidence.empty")}</Empty>
      ) : (
        <ul className="space-y-1 text-sm">
          {rows.map(([nom, valeur, cle]) => (
            <li key={cle} className="flex items-baseline justify-between gap-2">
              <span>
                {t("partsA.evidence.fact", {
                  name: toSentenceCase(nom.replace(/_/g, " ")),
                  value:
                    typeof valeur === "boolean"
                      ? valeur
                        ? "✓"
                        : "✗"
                      : String(valeur),
                })}
              </span>
              <Provenance de={evidenceProvenance(evidence, cle)} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
