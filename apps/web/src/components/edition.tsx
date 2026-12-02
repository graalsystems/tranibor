// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { Info } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useDocsUrl } from "@/components/docs-link";
import { useServedTheme } from "@/components/served-theme";
import { buttonClasses, Card, Drawer, ReadState } from "@/components/ui";
import { api } from "@/lib/api";
import { translate, useMessages, type MessageKey } from "@/lib/i18n";
import { SOURCE_REPOSITORY as PUBLISHED_SOURCE } from "@/lib/publishing";
import type { Edition } from "@/lib/types";

/**
 * What the enterprise edition adds, said in plain words (ADR 0024).
 *
 * The keys are those the enterprise edition announces in `GET /edition`; an unknown key
 * is shown as it is rather than disappearing. In the community edition, the same list says what
 * the enterprise edition would bring, with no fake screen or button that would lead nowhere.
 */
export const ENTERPRISE_FEATURES: ReadonlyArray<readonly [string, MessageKey]> =
  [
    ["multi_org", "partsA.edition.feature.multiOrg"],
    ["saml", "partsA.edition.feature.saml"],
    ["scim", "partsA.edition.feature.scim"],
    ["revocation_de_session", "partsA.edition.feature.sessionRevocation"],
    ["authentification_fraiche", "partsA.edition.feature.freshAuthentication"],
    ["plafonds", "partsA.edition.feature.caps"],
    ["quota", "partsA.edition.feature.quota"],
    ["suspension", "partsA.edition.feature.suspension"],
    ["export", "partsA.edition.feature.export"],
    ["suppression", "partsA.edition.feature.deletion"],
    ["admins_plateforme", "partsA.edition.feature.platformAdmins"],
    ["theme", "partsA.edition.feature.theme"],
  ];

const LIBELLES = new Map(ENTERPRISE_FEATURES);

/** A translator, `useMessages().t` in a component (ADR 0241); English when none is given. */
type Translate = (
  key: MessageKey,
  values?: Record<string, string | number>,
) => string;
const english: Translate = (key, values) => translate("en", key, values);

export function functionLabel(key: string, t: Translate = english): string {
  const label = LIBELLES.get(key);
  return label ? t(label) : key;
}

/** The top bar's badge: which edition the platform runs. */
export function EditionBadge({
  edition,
  publisher,
}: {
  edition: Edition["edition"];
  publisher?: string | null;
}) {
  const { t } = useMessages();
  return (
    <span
      className="rounded-pill border border-line px-2 py-0.5 text-[11px] text-ink-muted"
      title={
        edition === "enterprise" && publisher
          ? t("partsA.edition.publishedByTitle", { publisher })
          : t("partsA.edition.communityTitle")
      }
      data-testid="edition-badge"
    >
      {edition === "enterprise"
        ? t("partsA.edition.enterprise")
        : t("partsA.edition.community")}
    </span>
  );
}

/** The administration card: the edition, its version, and what it allows itself. */
export function EditionCard({ edition }: { edition: Edition | undefined }) {
  const { t } = useMessages();
  if (!edition) return null;
  const isEnterprise = edition.edition === "enterprise";
  return (
    <Card title={t("partsA.edition.edition")}>
      <p className="text-sm">
        {isEnterprise
          ? t("partsA.edition.enterprise")
          : t("partsA.edition.community")}{" "}
        <span className="text-xs text-ink-muted">
          {isEnterprise && edition.edition_version ? (
            <>
              <span className="font-mono">{edition.edition_version}</span>
              {edition.publisher
                ? ` · ${t("partsA.edition.publishedBy", { publisher: edition.publisher })}`
                : null}
              {` · ${t("partsA.edition.core")} `}
            </>
          ) : (
            `${t("partsA.edition.version")} `
          )}
          <span className="font-mono">{edition.version}</span>
        </span>
      </p>
      {isEnterprise ? (
        <ul
          className="mt-2 space-y-1 text-xs"
          aria-label={t("partsA.edition.enterpriseFeatures")}
        >
          {edition.features.map((key) => (
            <li key={key}>{functionLabel(key, t)}</li>
          ))}
        </ul>
      ) : (
        <>
          <p className="mt-2 text-xs text-ink-muted">
            {t("partsA.edition.communityCore")}
          </p>
          <ul
            className="mt-1 space-y-1 text-xs"
            aria-label={t("partsA.edition.whatItAdds")}
          >
            {ENTERPRISE_FEATURES.map(([key, libelle]) => (
              <li key={key}>{t(libelle)}</li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

/**
 * The footer's attribution line. The community text is the publisher's (ADR 0048) and never
 * changes; an enterprise edition that announces a publisher is named next to it, and the line says
 * it is built on the community core.
 */
export function EditionFooterLine({ productName }: { productName?: string }) {
  // The name follows the theme the client holds, the organisation's once it is swapped in (S42-13).
  const served = useServedTheme().product_name;
  productName = productName ?? served;
  const edition = useQuery({
    queryKey: ["edition"],
    queryFn: () => api.edition(),
    staleTime: Infinity,
    retry: false,
  });
  const publisher =
    edition.data?.edition === "enterprise" ? edition.data.publisher : null;
  // The publisher is named here, and only here (ADR 0048). A theme cannot remove this line; a renamed
  // instance says what it is built on (ADR 0064), an enterprise edition who publishes it (ADR 0024).
  const product = productName === "Tranibor" ? "" : `${productName} · `;
  return (
    <span data-testid="footer-foundation">
      {publisher
        ? `${product}Enterprise edition by ${publisher} · built on Tranibor by GRAAL.SYSTEMS SAS (Apache 2.0)`
        : `${productName === "Tranibor" ? "Tranibor" : `${productName}, built on Tranibor`} by GRAAL.SYSTEMS SAS · Apache 2.0`}
    </span>
  );
}

/** The footer's own sentence: the theme's, which follows the organisation once it is swapped in (S42-13). */
export const DEFAULT_FOOTER_TEXT =
  "A ticket goes in, a controlled production release comes out.";

export function FooterText() {
  const { t } = useMessages();
  const text = useServedTheme().footer?.text;
  // The default sentence is the console's, so it follows the person's language; a theme's own is shown as written.
  return (
    <span data-testid="footer-text">
      {text === undefined || text === DEFAULT_FOOTER_TEXT
        ? t("partsA.edition.footerText")
        : text}
    </span>
  );
}

/**
 * Where the core's source lives: the publisher's repository (ADR 0048), as the publishing identity
 * names it (ADR 0156). The documentation is the instance's (`docs_url`, S62-11), no longer the
 * repository's `docs/` tree.
 */
export const SOURCE_REPOSITORY = PUBLISHED_SOURCE;

/** The plain text "Copy for support" puts on the clipboard: what a support request needs, nothing more. */
export function aboutSupportText(
  productName: string,
  edition: Edition,
): string {
  const enterprise = edition.edition === "enterprise";
  return [
    `Product: ${productName}`,
    `Core version: ${edition.version}`,
    `Edition: ${enterprise ? "enterprise" : "community"}`,
    ...(enterprise && edition.edition_version
      ? [`Edition version: ${edition.edition_version}`]
      : []),
    `Revision: ${edition.build?.revision ?? "unknown"}`,
  ].join("\n");
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_1fr] gap-3 py-2 text-sm">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

/**
 * The About panel: what is deployed (product, core version and licence, edition, who publishes it,
 * the build revision) and where to read more. Everything comes from `GET /edition` and the served
 * theme; nothing here names an edition or a publisher itself, the extension announces them.
 */
export function AboutPanel() {
  const productName = useServedTheme().product_name;
  const edition = useQuery({
    queryKey: ["edition"],
    queryFn: () => api.edition(),
    staleTime: Infinity,
    retry: false,
  });
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  const documentation = useDocsUrl("");
  const { t } = useMessages();
  const data = edition.data;
  if (!data)
    return (
      <ReadState
        lecture={edition}
        quoi={t("partsA.edition.versionInformation")}
      />
    );
  const enterprise = data.edition === "enterprise";

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  }

  return (
    <div className="space-y-4">
      <dl
        className="divide-y divide-line"
        aria-label={t("partsA.edition.deployedVersion")}
      >
        <Row label={t("partsA.edition.product")}>{productName}</Row>
        <Row label={t("partsA.edition.coreRow")}>
          Tranibor <span className="font-mono">{data.version}</span>
          {" · "}
          <span data-testid="about-core-licence">
            {data.licence ?? "Apache-2.0"}
          </span>{" "}
          {t("partsA.edition.licence")}
        </Row>
        <Row label={t("partsA.edition.edition")}>
          {enterprise
            ? t("partsA.edition.enterprise")
            : t("partsA.edition.community")}
        </Row>
        {enterprise && data.edition_version ? (
          <Row label={t("partsA.edition.editionVersion")}>
            <span className="font-mono">{data.edition_version}</span>
          </Row>
        ) : null}
        {enterprise && data.publisher ? (
          <Row label={t("partsA.edition.publisher")}>{data.publisher}</Row>
        ) : null}
        {enterprise && data.edition_licence ? (
          <Row label={t("partsA.edition.editionLicence")}>
            {data.edition_licence}
          </Row>
        ) : null}
        <Row label={t("partsA.edition.buildRevision")}>
          {data.build?.revision ? (
            <span className="font-mono">{data.build.revision}</span>
          ) : (
            <span className="text-ink-muted">
              {t("partsA.edition.notRecorded")}
            </span>
          )}
        </Row>
      </dl>
      <ul className="space-y-1 text-sm" aria-label={t("partsA.edition.links")}>
        <li>
          <a
            href={SOURCE_REPOSITORY}
            target="_blank"
            rel="noreferrer"
            className="underline"
          >
            {t("partsA.edition.sourceRepository")}
          </a>
        </li>
        <li>
          <a
            href={documentation}
            target="_blank"
            rel="noreferrer"
            className="underline"
          >
            {t("partsA.edition.documentation")}
          </a>
        </li>
      </ul>
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={() => void copy(aboutSupportText(productName, data))}
          className={buttonClasses("secondary", "sm")}
        >
          {t("partsA.edition.copyForSupport")}
        </button>
        <span role="status" className="text-xs text-ink-muted">
          {copied === "yes"
            ? t("partsA.edition.copied")
            : copied === "no"
              ? t("partsA.edition.copyFailed")
              : ""}
        </span>
      </div>
    </div>
  );
}

/**
 * The "About" entry of the sidebar and of the mobile menu: a button that opens the panel in a drawer.
 * `rail` folds the sidebar variant to its icon (the label stays for a screen reader and a tooltip).
 */
export function AboutEntry({
  className = "",
  rail = false,
}: {
  className?: string;
  rail?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { t } = useMessages();
  return (
    <>
      <button
        type="button"
        aria-label={t("partsA.edition.about")}
        aria-haspopup="dialog"
        title={t("partsA.edition.about")}
        onClick={() => {
          setOpen(true);
        }}
        className={className}
      >
        <Info aria-hidden className="size-4 shrink-0" strokeWidth={1.75} />
        <span className={rail ? "rail:hidden" : undefined}>
          {t("partsA.edition.about")}
        </span>
      </button>
      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        title={t("partsA.edition.about")}
      >
        <AboutPanel />
      </Drawer>
    </>
  );
}
