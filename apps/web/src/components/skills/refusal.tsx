// SPDX-License-Identifier: Apache-2.0
"use client";

import { sortFindings, useFindingDetail, useFindingLabel } from "@/components/skills/gate";
import { Alert } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";

/** Why a skill was not published (or shared, `title`): the server's sentence, then each finding with its file and line. */
export function Refusal({ error, title = "agents.own.refused" }: { error: unknown; title?: MessageKey }) {
  const { t } = useMessages();
  const label = useFindingLabel();
  const say = useFindingDetail();
  const findings = error instanceof ApiError ? (error.problem.findings ?? []) : [];
  return (
    <Alert tone="danger">
      <p className="font-medium">{t(title)}</p>
      <p data-verbatim className="break-words">
        {error instanceof Error ? error.message : String(error)}
      </p>
      {findings.length > 0 && (
        <ul className="mt-1 space-y-1 text-xs" data-testid="refusal-findings">
          {sortFindings(findings).map((finding, index) => (
            <li key={index} className="break-words">
              <span className="font-medium">{label(finding.code)}</span>
              {": "}
              <span data-verbatim>{say(finding.code, finding.detail)}</span>
              {finding.file && (
                <code className="ml-1 break-all">
                  {finding.file}
                  {finding.line ? `:${finding.line}` : ""}
                </code>
              )}
            </li>
          ))}
        </ul>
      )}
    </Alert>
  );
}
