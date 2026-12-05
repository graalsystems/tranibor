// SPDX-License-Identifier: Apache-2.0
"use client";

import { ChangeList } from "@/components/ask/change-list";
import { useMessages } from "@/lib/i18n";

/**
 * What the source says the write would change (the `diff` its `<operation>_preview` returned at the
 * proposal), shown before the person confirms, as label/value rows in plain words (never raw JSON).
 * Nothing when the source serves no preview.
 */
export function ActionDiff({ diff }: { diff?: Record<string, unknown> | null }) {
  const { t } = useMessages();
  return <ChangeList data={diff} label={t("ask.changeWhat")} testId="action-diff" />;
}
