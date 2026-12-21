// SPDX-License-Identifier: Apache-2.0
"use client";

import { Paperclip } from "lucide-react";
import Link from "next/link";
import { buttonClasses, Empty } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { spaceTabPath } from "@/lib/spaces";

/**
 * The files the person gave their discussions (ADR 0237): each belongs to its discussion and is listed, read and
 * removed there; no route lists them across discussions yet, so this tab leads to them.
 */
export default function SpaceFilesPage() {
  const { t } = useMessages();
  return (
    <Empty
      icon={Paperclip}
      hue={2}
      title={t("shell.space.filesTitle")}
      action={
        <Link href={spaceTabPath("discussions")} className={buttonClasses("secondary", "sm")}>
          {t("shell.space.filesOpen")}
        </Link>
      }
    >
      {t("shell.space.filesBody")}
    </Empty>
  );
}
