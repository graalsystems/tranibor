// SPDX-License-Identifier: Apache-2.0
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useMessages } from "@/lib/i18n";

/** The draft's YAML no longer reads: the map and the process view show the last valid version. */
export function UnreadableText() {
  const { t } = useMessages();
  const pathname = usePathname();
  const yaml = pathname.replace(/\/(map)?$/, "") + "/yaml";
  return (
    <p
      className="rounded border border-warn px-3 py-2 text-sm text-warn"
      role="status"
      data-testid="unreadable-text"
    >
      {t("workflow.unreadable.text")}{" "}
      <Link href={yaml} className="underline">
        {t("workflow.unreadable.fix")}
      </Link>
    </p>
  );
}
