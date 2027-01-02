// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { OrgPageHeader } from "@/components/org-page-header";
import { Button, ErrorNote, Input } from "@/components/ui";
import { api } from "@/lib/api";
import { putMyGitIdentity } from "@/lib/api/git-identity";
import { useMessages } from "@/lib/i18n";

/** The person's own Git identity (ADR TRANIBOR-3): what signs off the merges they approve. */
export default function GitIdentityPage() {
  const { t } = useMessages();
  const client = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api.me(), retry: false });
  const [name, setName] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const shownName = name ?? me.data?.git_name ?? "";
  const shownEmail = email ?? me.data?.git_email ?? "";

  async function save(next: { git_name: string | null; git_email: string | null }) {
    setError(null);
    setSaved(false);
    try {
      await putMyGitIdentity(next);
      await client.invalidateQueries({ queryKey: ["me"] });
      setName(null);
      setEmail(null);
      setSaved(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "refused");
    }
  }

  return (
    <div className="space-y-4">
      <OrgPageHeader title={t("shell.gitIdentity.title")} />
      <p className="text-sm text-ink-muted">{t("shell.gitIdentity.help")}</p>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-ink-muted">{t("shell.gitIdentity.name")}</span>
        <Input value={shownName} onChange={(event) => setName(event.target.value)} />
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-xs text-ink-muted">{t("shell.gitIdentity.email")}</span>
        <Input value={shownEmail} onChange={(event) => setEmail(event.target.value)} />
      </label>
      <div className="flex gap-2">
        <Button
          tone="primary"
          disabled={!shownName.trim() || !shownEmail.trim()}
          onClick={() => save({ git_name: shownName.trim(), git_email: shownEmail.trim() })}
        >
          {t("shell.gitIdentity.save")}
        </Button>
        <Button onClick={() => save({ git_name: null, git_email: null })}>
          {t("shell.gitIdentity.clear")}
        </Button>
      </div>
      {saved && <p className="text-sm">{t("shell.gitIdentity.saved")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
