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

/**
 * Where a developer surface's sign-in is approved (ADR 0154 §6, S67-05). `choregos login` (or the editor)
 * shows a code and opens this page; the person, signed in to the console as themselves, sees what is asking
 * and approves or refuses it. The surface then holds a session of its own, the person's, listed under
 * My account and ended there.
 *
 * `fresh=1` (from `choregos login --fresh`) sends the person through their identity provider once more
 * first, so that the sign-in this approves is a recent one.
 *
 * A personal runner's daemon asks here too, on a hosted deployment (ADR 0234 §10): the page then names the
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

const KINDS = {
  cli: "the command line",
  editor: "an editor",
  browser: "a browser",
  runner: "a personal runner",
} as const;

function Device() {
  const params = useSearchParams();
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
          {runner ? "Enrol a personal runner" : "Sign in a developer tool"}
        </Heading>
        <Lead>
          Approve only a code that a tool of yours is showing you right now.
        </Lead>
      </div>
      {runner && !done && (
        <Lead>
          A machine asks to become your personal runner: it will run your runs
          on your own subscription. Approve it only if the fingerprint below is
          exactly the one that machine printed.
        </Lead>
      )}
      {code === "" || missing ? (
        <form
          className="space-y-2 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            setCode(typed.trim());
          }}
        >
          {missing && (
            <ErrorNote>
              This code is unknown, expired or already used. Ask the tool for a
              new one.
            </ErrorNote>
          )}
          <Input
            aria-label="Code"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            placeholder="ABCD-EFGH"
            className="w-full font-mono"
          />
          <Button type="submit" tone="primary">
            Continue
          </Button>
        </form>
      ) : done ? (
        <p role="status" className="text-sm text-ink">
          {done === "approve"
            ? runner
              ? "Approved. The machine enrols itself as your personal runner, then its sign-in ends. Revoke it any time from My runner."
              : "Approved. You can go back to the tool: it is signed in as you. End it any time from My account."
            : runner
              ? "Refused. The machine is not enrolled."
              : "Refused. The tool is not signed in."}
        </p>
      ) : (
        <div className="space-y-4">
          <ReadState lecture={request} quoi="this sign-in request" />
          {request.data && (
            <div className="space-y-4 text-sm">
              <dl className="space-y-1">
                <div className="flex gap-2">
                  <dt className="text-ink-muted">Code</dt>
                  <dd className="font-mono">{request.data.user_code}</dd>
                </div>
                <div className="flex gap-2">
                  <dt className="text-ink-muted">Asking</dt>
                  <dd>
                    {request.data.client_name ?? "A tool"} (
                    {KINDS[request.data.client_kind]})
                  </dd>
                </div>
                {request.data.org && (
                  <div className="flex gap-2">
                    <dt className="text-ink-muted">Organisation</dt>
                    <dd>{request.data.org}</dd>
                  </div>
                )}
                {runner && request.data.fingerprint && (
                  <div className="flex flex-col gap-1">
                    <dt className="text-ink-muted">Machine fingerprint</dt>
                    <dd className="break-all font-mono">
                      {request.data.fingerprint}
                    </dd>
                  </div>
                )}
                <div className="flex gap-2">
                  <dt className="text-ink-muted">Code valid until</dt>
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
                  Approve
                </Button>
                <Button
                  disabled={decide.isPending}
                  onClick={() => decide.mutate("deny")}
                >
                  Refuse
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
