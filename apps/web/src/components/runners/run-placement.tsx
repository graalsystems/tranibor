// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { Alert, Card } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { executedWhere, MY_RUNNERS_PATH, stoppedForSignIn } from "@/lib/my-runners";

/** Where a run executed and on whose credential, as placement recorded them (ADR 0262 §7, ADR 0264 §1). */
export function RunPlacement({
  executedAt,
  credential,
}: {
  executedAt?: string | null;
  credential?: "gateway" | "subscription" | null;
}) {
  const { t } = useMessages();
  const where = executedWhere(executedAt);
  return (
    <Card title={t("shell.run.where")} data-testid="run-placement">
      <p className="text-sm" data-testid="run-executed-at" data-verbatim>
        {where === "runner"
          ? t("shell.run.whereRunner", { id: executedAt!.slice("outpost:".length) })
          : where === "platform"
            ? t("shell.run.wherePlatform")
            : t("shell.run.whereUnknown")}
      </p>
      {credential && (
        <p className="text-sm text-ink-muted" data-testid="run-credential">
          {t("shell.run.credential")}:{" "}
          {credential === "subscription"
            ? t("shell.run.credentialSubscription")
            : t("shell.run.credentialGateway")}
        </p>
      )}
    </Card>
  );
}

/** The notice of a run stopped for its person's sign-in (S89-23), with the way to My runner. */
export function SignInStopNotice({ result }: { result: { reason?: string | null } | null | undefined }) {
  const { t } = useMessages();
  if (!stoppedForSignIn(result)) return null;
  return (
    <div data-testid="sign-in-stop">
      <Alert tone="warn" title={t("shell.run.signInTitle")}>
        {t("shell.run.signIn")}{" "}
        <Link href={MY_RUNNERS_PATH} className="underline">
          {t("shell.run.signInLink")}
        </Link>
      </Alert>
    </div>
  );
}
