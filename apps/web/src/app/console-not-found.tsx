// SPDX-License-Identifier: Apache-2.0
"use client";

import { Compass } from "lucide-react";
import Link from "next/link";
import { PageHeader } from "@/components/page-header";
import { buttonClasses } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/**
 * An address that names no page, inside the console's frame and in the person's language. Next answers it
 * with a 404, as it did with its own page, which was in English whoever asked.
 */
export default function NotFound() {
  const { t } = useMessages();
  return (
    <PageHeader
      icon={Compass}
      title={t("shell.notFound.title")}
      description={t("shell.notFound.description")}
      actions={
        <Link href="/" className={buttonClasses()}>
          {t("shell.notFound.home")}
        </Link>
      }
    />
  );
}
