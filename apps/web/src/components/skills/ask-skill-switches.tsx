// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Card, ErrorNote } from "@/components/ui";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { getAskSkillSettings, putAskSkillSettings } from "@/lib/scoped-skills-api";
import type { AskSkillSwitches } from "@tranibor/contracts/api";

const SWITCHES = [
  ["own_skills", "askReach.skills.own", "askReach.skills.ownOff"],
  ["automatic", "askReach.skills.auto", "askReach.skills.autoOff"],
] as const satisfies readonly (readonly [keyof AskSkillSwitches, MessageKey, MessageKey])[];

/** The organisation's two switches for skills in discussions (ADR 0362 §7), each with what stops when it is off. */
export function AskSkillSwitchesCard({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const id = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const settings = useQuery({ queryKey: ["ask-skills", org], queryFn: () => getAskSkillSettings(org) });
  const data = settings.data;

  async function change(name: keyof AskSkillSwitches, value: boolean) {
    if (!data) return;
    setError(null);
    setBusy(true);
    try {
      const switches = { own_skills: data.own_skills, automatic: data.automatic, [name]: value };
      client.setQueryData(["ask-skills", org], await putAskSkillSettings(org, switches));
    } catch (cause) {
      setError(t("askReach.skills.refused", { reason: cause instanceof Error ? cause.message : String(cause) }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={t("askReach.skills.title")}>
      <div className="space-y-3 text-sm" data-testid="ask-skill-switches">
        <p className="text-ink-muted">{t("askReach.skills.intro")}</p>
        {settings.error ? <ErrorNote>{String(settings.error)}</ErrorNote> : null}
        {data &&
          SWITCHES.map(([name, label, off]) => (
            <div key={name}>
              <label className="flex min-h-6 items-center gap-2 font-medium pointer-coarse:min-h-11">
                <input
                  type="checkbox"
                  role="switch"
                  aria-describedby={`${id}-${name}`}
                  checked={data[name]}
                  disabled={busy}
                  onChange={(event) => void change(name, event.target.checked)}
                />
                <span>{t(label)}</span>
              </label>
              <p id={`${id}-${name}`} className="text-xs text-ink-muted">
                {t(off)}
              </p>
            </div>
          ))}
        {data && data.personal_count != null && data.project_count != null && (
          <p className="text-ink-muted" data-testid="ask-skill-counts">
            {t("askReach.skills.counts", { personal: data.personal_count, project: data.project_count })}
          </p>
        )}
        {error ? <ErrorNote>{error}</ErrorNote> : null}
      </div>
    </Card>
  );
}
