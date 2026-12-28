// SPDX-License-Identifier: Apache-2.0
"use client";

import { Lock } from "lucide-react";
import { Badge } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/** A project's name, with the mark of a project kept to its own members beside it (ADR 0372). */
export function ConfidentialName({
  name,
  confidential,
}: {
  name: string;
  confidential: boolean;
}) {
  const { t } = useMessages();
  if (!confidential) return <span data-verbatim>{name}</span>;
  return (
    <span className="inline-flex max-w-full items-center gap-2 align-middle">
      <span className="truncate" data-verbatim>
        {name}
      </span>
      <Badge
        tone="neutral"
        variant="soft"
        dot={false}
        title={t("project.confidential.markTitle")}
        data-testid="confidential-mark"
        className="shrink-0 gap-1 text-xs font-medium tracking-normal"
      >
        <Lock aria-hidden className="size-3" strokeWidth={2} />
        {t("project.confidential.mark")}
      </Badge>
    </span>
  );
}
