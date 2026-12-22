// SPDX-License-Identifier: Apache-2.0
"use client";

import { CommandLine } from "@/components/code/command-line";
import { Card } from "@/components/ui";
import { itemCommand, useCodeSessionsSetting } from "@/lib/code-sessions";
import { useMessages } from "@/lib/i18n";

/**
 * On a work item's page: how to take it over in the person's own coding CLI (ADR 0344). Shown while the organisation
 * has opened code sessions and the item can still move (`state_outcome` is null while it can).
 */
export function WorkLocally({
  itemKey,
  closed,
}: {
  itemKey: string;
  closed: boolean;
}) {
  const { t } = useMessages();
  const { on } = useCodeSessionsSetting();
  if (!on || closed || !itemKey) return null;
  return (
    <Card title={t("shell.code.local.title")} data-testid="work-locally">
      <div className="space-y-2 text-sm">
        <p className="text-ink-muted">{t("shell.code.local.body")}</p>
        <CommandLine
          command={itemCommand(itemKey)}
          what={t("shell.code.local.title")}
          testId="work-locally-command"
        />
      </div>
    </Card>
  );
}
