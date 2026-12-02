// SPDX-License-Identifier: Apache-2.0
import Link from "next/link";
import { Tabs, tabClasses } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

/**
 * The two views of the skills of an organisation: what it has, and what it can add (ADR 0065). The
 * second one is the library, at `/skills/library` (S55-15: "catalogue" read as French); what the
 * organisation has is therefore "Installed", as for the connectors.
 */
export function SkillTabs({ active }: { active: "installed" | "library" }) {
  const { t } = useMessages();
  return (
    <Tabs aria-label={t("agents.skillTabs.label")}>
      <Link
        href="/skills"
        className={tabClasses(active === "installed")}
        aria-current={active === "installed" ? "page" : undefined}
      >
        {t("agents.skillTabs.installed")}
      </Link>
      <Link
        href="/skills/library"
        className={tabClasses(active === "library")}
        aria-current={active === "library" ? "page" : undefined}
      >
        {t("agents.skillTabs.library")}
      </Link>
    </Tabs>
  );
}
