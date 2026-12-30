// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Alert, Button, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { dayAndTime, isPast } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { Action } from "@/lib/types";

/** Whether an approver may give a date: not on a call an agent's run waits for, nor on an imported action. */
export function mayLeaveLater(action: Action): boolean {
  return !action.imported && !(action.origin === "tool" && action.run_id);
}

/** Approved for a date and not gone yet: the state in which an approver may still stop it. */
export function waitsForItsDate(action: Action): boolean {
  return action.status === "approved" && !!action.send_at;
}

/** When it leaves, in the approver's own time, said by name: a date typed on a trip is not read as home's. */
export function SendAt({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { t } = useMessages();
  return (
    <label className="block space-y-1">
      <span className="text-xs text-ink-muted">{t("workflow.action.sendAt")}</span>
      <Input type="datetime-local" value={value} onChange={(event) => onChange(event.target.value)} />
      <span className="block text-xs text-ink-muted">
        {t("workflow.action.sendAtHelp", { zone: Intl.DateTimeFormat().resolvedOptions().timeZone })}
      </span>
    </label>
  );
}

/**
 * An action approved for later (ADR 0398): when it leaves, and how an approver stops it before. Stopping it is a
 * rejection, so it says why; the work item then goes where a refused action takes it.
 */
export function WaitsForItsDate({ projet, action }: { projet: string; action: Action }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!waitsForItsDate(action)) return null;
  const date = String(action.send_at);
  async function stop() {
    setError(null);
    setBusy(true);
    try {
      await api.decideAction(projet, action.id, { decision: "reject", reason });
      await client.invalidateQueries({ queryKey: ["action", projet, action.id] });
      await client.invalidateQueries({ queryKey: ["actions", projet] });
      await client.invalidateQueries({ queryKey: ["org-actions"] });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("workflow.action.refused"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="space-y-2" data-testid="waits-for-its-date">
      <Alert tone="waiting" title={t("workflow.action.leavesOn", { date: dayAndTime(date) })}>
        {t(isPast(date) ? "workflow.action.leavesSoon" : "workflow.action.leavesNote")}
      </Alert>
      <div className="flex flex-wrap items-end gap-2">
        <label className="block flex-1 space-y-1">
          <span className="text-xs text-ink-muted">{t("workflow.action.reasonToStop")}</span>
          <Input className="w-full" value={reason} onChange={(event) => setReason(event.target.value)} />
        </label>
        <Button tone="danger" onClick={() => void stop()} disabled={busy || !reason.trim()}>
          {t("workflow.action.doNotSend")}
        </Button>
      </div>
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
