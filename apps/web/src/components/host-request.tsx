"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { HumanRequest } from "@/lib/types";
import { Button, ErrorNote } from "./ui";

/** The requests of an item's `open_requests` that ask for a host (TRANIBOR-48): an agent's, kept for a person. */
export function hostRequestsOf(
  requests: HumanRequest[] | undefined,
): HumanRequest[] {
  return (requests ?? []).filter(
    (request) =>
      request.kind === "capability" && request.payload?.kind === "host",
  );
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/**
 * One agent's request for a host. The host, the reason (plain text: React escapes it), the step that waits and
 * what approving opens are shown before the buttons. A refusal of the API (403 without `policy:write`, 422 for a
 * layer that would still keep the host out, 409 when the interpreter is down) is shown as it came.
 */
export function HostRequest({
  itemId,
  request,
  onDone,
}: {
  itemId: string;
  request: HumanRequest;
  onDone?: () => void;
}) {
  const { t } = useMessages();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { name, reason, step, opens } = {
    name: text(request.payload?.name),
    reason: text(request.payload?.reason),
    step: text(request.payload?.step),
    opens: text(request.payload?.opens),
  };

  async function send(kind: "approve" | "reject") {
    setBusy(true);
    setError(null);
    try {
      await api.decide(itemId, { request_id: request.id, kind });
      onDone?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "decision refused");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2" data-testid="host-request">
      <p className="text-sm">{t("hostRequest.asks", { host: name })}</p>
      {reason && (
        <p
          className="whitespace-pre-wrap break-words text-sm text-ink-muted"
          data-testid="host-request-reason"
        >
          <span className="font-medium">{t("hostRequest.reason")}</span>{" "}
          {reason}
        </p>
      )}
      {step && (
        <p className="text-sm text-ink-muted" data-testid="host-request-step">
          {t("hostRequest.step", { step })}
        </p>
      )}
      {opens && (
        <p className="text-sm" data-testid="host-request-opens">
          {opens}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex flex-wrap gap-2">
        <Button tone="primary" disabled={busy} onClick={() => send("approve")}>
          {t("hostRequest.approve")}
        </Button>
        <Button disabled={busy} onClick={() => send("reject")}>
          {t("hostRequest.refuse")}
        </Button>
      </div>
    </div>
  );
}
