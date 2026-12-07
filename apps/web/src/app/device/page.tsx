// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  Button,
  ErrorNote,
  Heading,
  Input,
  Lead,
  ReadState,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";

/**
 * Where a developer surface's sign-in is approved (ADR 0154 §6, S67-05). `tranibor login` (or the editor)
 * shows a code and opens this page; the person, signed in to the console as themselves, sees what is asking
 * and approves or refuses it. The surface then holds a session of its own, the person's, listed under
 * My account and ended there.
 *
 * `fresh=1` (from `tranibor login --fresh`) sends the person through their identity provider once more
 * first, so that the sign-in this approves is a recent one.
 *
 * A personal runner's daemon asks here too, on a hosted deployment (ADR 0248 §10): the page then names the
 * machine and shows the fingerprint of the key it made, which the person compares with what their machine
 * printed before approving. Approving one needs a recent sign-in: the API answers `step_up_required` to an
 * older one, and the console sends the person through their identity provider and back here.
 */
export default function DevicePage() {
  return (
    <Suspense>
      <Device />
    </Suspense>
  );
}

const KINDS: Record<"cli" | "editor" | "browser" | "runner", MessageKey> = {
  cli: "shell.device.kindCli",
  editor: "shell.device.kindEditor",
  browser: "shell.device.kindBrowser",
  runner: "shell.device.kindRunner",
};

function Device() {
  const params = useSearchParams();
  const { t } = useMessages();
  const fromLink = params.get("user_code") ?? "";
  const fresh = params.get("fresh") === "1" && params.get("reauthed") !== "1";
  const [typed, setTyped] = useState(fromLink);
  const [code, setCode] = useState(fromLink);

  // A surface that asked for a recent sign-in: through the identity provider again, then back here.
  useEffect(() => {
    if (!fresh || !fromLink) return;
    const back = `/device?user_code=${encodeURIComponent(fromLink)}&reauthed=1`;
    window.location.assign(api.loginUrl(back, undefined, true));
  }, [fresh, fromLink]);

  const request = useQuery({
    queryKey: ["device-request", code],
    queryFn: () => api.deviceRequest(code),
    enabled: code !== "" && !fresh,
    retry: false,
  });
  const decide = useMutation({
    mutationFn: (decision: "approve" | "deny") =>
      api.decideDeviceRequest(code, decision),
  });
  const done = decide.isSuccess ? decide.variables : undefined;
  const missing =
    request.error instanceof ApiError && request.error.status === 404;
  const runner = request.data?.client_kind === "runner";

  return (
    <div className="mx-auto max-w-md space-y-6 py-12">
      <div className="space-y-3">
        <Heading as="h1" size="xl">
          {runner ? t("shell.device.titleRunner") : t("shell.device.title")}
        </Heading>
        <Lead>{t("shell.device.lead")}</Lead>
      </div>
      {runner && !done && <Lead>{t("shell.device.runnerLead")}</Lead>}
      {code === "" || missing ? (
        <form
          className="space-y-2 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            setCode(typed.trim());
          }}
        >
          {missing && <ErrorNote>{t("shell.device.unknownCode")}</ErrorNote>}
          <Input
            aria-label={t("shell.device.code")}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            placeholder="ABCD-EFGH"
            className="w-full font-mono"
          />
          <Button type="submit" tone="primary">
            {t("shell.device.continue")}
          </Button>
        </form>
      ) : done ? (
        <p role="status" className="text-sm text-ink">
          {done === "approve"
            ? runner
              ? t("shell.device.approvedRunner")
              : t("shell.device.approved")
            : runner
              ? t("shell.device.refusedRunner")
              : t("shell.device.refused")}
        </p>
      ) : (
        <div className="space-y-4">
          <ReadState lecture={request} quoi={t("shell.device.read")} />
          {request.data && (
            <div className="space-y-4 text-sm">
              <dl className="space-y-1">
                <div className="flex gap-2">
                  <dt className="text-ink-muted">{t("shell.device.code")}</dt>
                  <dd className="font-mono">{request.data.user_code}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="text-ink-muted">{t("shell.device.asking")}</dt>
                  <dd>
                    {request.data.client_name ?? t("shell.device.aTool")} (
                    {t(KINDS[request.data.client_kind])})
                  </dd>
                </div>
                {request.data.org && (
                  <div className="flex gap-2">
                    <dt className="text-ink-muted">
                      {t("shell.common.organisation")}
                    </dt>
                    <dd>{request.data.org}</dd>
                  </div>
                )}
                {runner && request.data.fingerprint && (
                  <div className="flex flex-col gap-1">
                    <dt className="text-ink-muted">
                      {t("shell.device.fingerprint")}
                    </dt>
                    <dd className="break-all font-mono">
                      {request.data.fingerprint}
                    </dd>
                  </div>
                )}
                <div className="flex gap-2">
                  <dt className="text-ink-muted">
                    {t("shell.device.validUntil")}
                  </dt>
                  <dd>{shortDate(request.data.expires_at)}</dd>
                </div>
              </dl>
              {decide.error && <ErrorNote>{decide.error.message}</ErrorNote>}
              <div className="flex gap-2">
                <Button
                  tone="primary"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate("approve")}
                >
                  {t("shell.device.approve")}
                </Button>
                <Button
                  disabled={decide.isPending}
                  onClick={() => decide.mutate("deny")}
                >
                  {t("shell.device.refuse")}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
