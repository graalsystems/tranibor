// SPDX-License-Identifier: Apache-2.0
"use client";

import { useEffect, useRef, useState } from "react";
import { SignInCard } from "@/components/sign-in-frame";
import { ErrorNote } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { pairingCodeIn } from "@/lib/device-pairing";
import { useMessages } from "@/lib/i18n";

/**
 * Where a phone lands when it scans the pairing code the computer shows (ADR 0242 §4).
 *
 * The owner, on the computer, opens My account › Devices and shows a QR code of
 * `https://<relay host>/pair#<code>`: the code is in the fragment, which the browser never sends to a server, so
 * neither the relay nor the edge receives or logs it. This page takes it out of the address bar at once (a reload
 * or the history does not hold it), posts it to `POST /auth/device/session` through the relay, and, once paired,
 * goes to the home page. A pairing lives five minutes and is exchanged once: a refused one is a stale or used
 * link, and the page says to show a new one on the computer.
 */
export default function PairPage() {
  const [state, setState] = useState<"pairing" | "missing" | "refused" | "elsewhere" | "failed">("pairing");
  const [failure, setFailure] = useState("");
  const started = useRef(false);
  const { t } = useMessages();

  useEffect(() => {
    // Once per page: React runs an effect twice in development, and a pairing is exchanged once.
    if (started.current) return;
    started.current = true;
    const { pathname, search, hash } = window.location;
    const code = pairingCodeIn(hash);
    window.history.replaceState(window.history.state, "", pathname + search);
    const exchanged = code ? api.exchangeDevicePairing(code) : Promise.reject(new Error("no code"));
    exchanged.then(
      () => window.location.replace(new URL("/", window.location.origin).toString()),
      (error: unknown) => {
        if (!code) setState("missing");
        else if (error instanceof ApiError && error.status === 401) setState("refused");
        else if (error instanceof ApiError && error.status === 404) setState("elsewhere");
        else {
          setFailure(error instanceof Error ? error.message : String(error));
          setState("failed");
        }
      },
    );
  }, []);

  return (
    <SignInCard
      title={t("shell.pair.title")}
      subtitle={t("shell.pair.subtitle")}
    >
      {state === "pairing" && (
        <p role="status" className="text-sm text-ink-muted">
          {t("shell.pair.checking")}
        </p>
      )}
      {state === "missing" && <ErrorNote>{t("shell.pair.missing")}</ErrorNote>}
      {state === "refused" && <ErrorNote>{t("shell.pair.refused")}</ErrorNote>}
      {state === "elsewhere" && (
        <ErrorNote>{t("shell.pair.elsewhere")}</ErrorNote>
      )}
      {state === "failed" && <ErrorNote>{failure}</ErrorNote>}
    </SignInCard>
  );
}
