// SPDX-License-Identifier: Apache-2.0
import Link from "next/link";
import { useMessages, type MessageKey } from "@/lib/i18n";

/**
 * "What this catalogue is for", on the two catalogues that look alike and are not (owner review of
 * 2026-10-28: "is the ticket moved by API or by MCP, and with whose account?"). Connector types are the
 * platform's own integrations, called through each system's API; MCP servers are tools an agent calls
 * during its step. Each block says who calls, with which account, and points to the other catalogue.
 */
export type CatalogueKind = "connectors" | "mcp-servers";

const PURPOSE: Record<
  CatalogueKind,
  {
    title: MessageKey;
    who: MessageKey;
    account: MessageKey;
    not: MessageKey;
    other: { href: string; label: MessageKey };
  }
> = {
  connectors: {
    title: "assistants.catalogue.connectorsTitle",
    who: "assistants.catalogue.connectorsWho",
    account: "assistants.catalogue.connectorsAccount",
    not: "assistants.catalogue.connectorsNot",
    other: {
      href: "/connectors/mcp-servers",
      label: "assistants.catalogue.connectorsOther",
    },
  },
  "mcp-servers": {
    title: "assistants.catalogue.mcpTitle",
    who: "assistants.catalogue.mcpWho",
    account: "assistants.catalogue.mcpAccount",
    not: "assistants.catalogue.mcpNot",
    other: {
      href: "/connectors/types",
      label: "assistants.catalogue.mcpOther",
    },
  },
};

export function CataloguePurpose({ kind }: { kind: CatalogueKind }) {
  const { t } = useMessages();
  const purpose = PURPOSE[kind];
  const id = `catalogue-purpose-${kind}`;
  return (
    <aside
      aria-labelledby={id}
      data-testid="catalogue-purpose"
      className="max-w-3xl space-y-1.5 rounded-md border border-accent-line bg-accent-soft px-4 py-3 text-sm"
    >
      <p id={id} className="font-semibold text-accent-strong">
        {t(purpose.title)}
      </p>
      <p>{t(purpose.who)}</p>
      <p>
        <span className="font-medium">
          {t("assistants.catalogue.withAccount")}
        </span>
        {t(purpose.account)}
      </p>
      <p>
        <span className="font-medium">{t("assistants.catalogue.whatNot")}</span>
        {t(purpose.not)}{" "}
        <Link href={purpose.other.href} className="underline">
          {t(purpose.other.label)}
        </Link>
        .
      </p>
    </aside>
  );
}
