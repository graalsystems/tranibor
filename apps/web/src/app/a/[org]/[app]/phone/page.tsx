// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The phone application of an app (S112-57), for anybody who has the address: what it adds, how to install it
 * and where this server's file is (`PublicApp.phone`), or that this server offers none.
 */
import { useParams } from "next/navigation";
import type { PublicApp } from "@tranibor/contracts/api";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";
import { Door } from "@/components/apps/shell/door";
import { TOUCH_BUTTON } from "@/components/apps/shell/parts";

const ADDS: AppMessageKey[] = ["appsPhone.addsSignedIn", "appsPhone.addsNotify", "appsPhone.addsMessages"];
const STEPS: AppMessageKey[] = ["appsPhone.stepOpen", "appsPhone.stepAllow"];
const RESTRICTED: AppMessageKey[] = [
  "appsPhone.restrictedRefused",
  "appsPhone.restrictedOpen",
  "appsPhone.restrictedMenu",
  "appsPhone.restrictedBack",
];

export default function PhonePage() {
  const { org, app } = useParams<{ org: string; app: string }>();
  return (
    <Door org={org} app={app}>
      {(read) => <Application file={read.phone} />}
    </Door>
  );
}

function Items({ keys, numbered = false }: { keys: AppMessageKey[]; numbered?: boolean }) {
  const { t } = useAppMessages();
  const List = numbered ? "ol" : "ul";
  return (
    <List className={`flex min-w-0 flex-col gap-1 pl-5 ${numbered ? "list-decimal" : "list-disc"}`}>
      {keys.map((key) => (
        <li key={key}>{t(key)}</li>
      ))}
    </List>
  );
}

function Application({ file }: { file: PublicApp["phone"] }) {
  const { t } = useAppMessages();
  if (!file)
    return (
      <>
        <p>{t("appsPhone.none")}</p>
        <p className="text-sm text-ink-muted">{t("appsPhone.noneHint")}</p>
      </>
    );
  return (
    <>
      <p className="text-lg text-ink">{t("appsPhone.pageTitle")}</p>
      <h2 className="text-lg text-ink">{t("appsPhone.addsTitle")}</h2>
      <Items keys={ADDS} />
      <h2 className="text-lg text-ink">{t("appsPhone.installTitle")}</h2>
      <p className="text-sm text-ink-muted">{t("appsPhone.installNeeds")}</p>
      <a href={file.url} className={TOUCH_BUTTON()} rel="noreferrer">
        {t("appsPhone.download", { version: file.version })}
      </a>
      <Items keys={STEPS} numbered />
      <h3 className="text-base font-semibold text-ink">{t("appsPhone.restrictedTitle")}</h3>
      <p>{t("appsPhone.restrictedWhy")}</p>
      <Items keys={RESTRICTED} numbered />
      <h2 className="text-lg text-ink">{t("appsPhone.managedTitle")}</h2>
      <p>{t("appsPhone.managed")}</p>
      <h2 className="text-lg text-ink">{t("appsPhone.digestTitle")}</h2>
      <p>{t("appsPhone.digest")}</p>
      <code className="min-w-0 text-sm break-all">{file.sha256}</code>
    </>
  );
}
