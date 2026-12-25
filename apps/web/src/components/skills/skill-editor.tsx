// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Refusal } from "@/components/skills/refusal";
import { Button, Card, Field, Input, Textarea, buttonClasses } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { createScopedSkill, importScopedSkill, publishScopedSkillVersion, type Owner } from "@/lib/scoped-skills-api";
import { useSession } from "@/lib/session";
import { composeSkillMd, EMPTY_DRAFT, readSkillMd, SKILL_NAME, type SkillDraft } from "@/lib/skill-md";

export const ownSkillHref = (id: string) => `/skills/own/${encodeURIComponent(id)}`;

/**
 * Writes a skill of a person or of a project (ADR 0362 §12): three fields that make its `SKILL.md`, the file
 * itself for whoever prefers it, or a zip. With `skill`, what is published is its next version, its other files
 * kept. What was typed stays on a refusal.
 */
export function SkillEditor({
  owner,
  skill,
  files,
}: {
  owner: Owner;
  skill?: { id: string; name: string };
  files?: Record<string, string>;
}) {
  const { t } = useMessages();
  const { org } = useSession();
  const router = useRouter();
  const client = useQueryClient();
  const [draft, setDraft] = useState<SkillDraft>(() =>
    files?.["SKILL.md"] ? readSkillMd(files["SKILL.md"]) : EMPTY_DRAFT,
  );
  // The file itself while it is written by hand; null while the fields are used.
  const [raw, setRaw] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<unknown>(null);
  const name = skill?.name ?? draft.name;
  const nameBad = !skill && !SKILL_NAME.test(draft.name);
  const whenBad = !draft.when.trim();
  const set = (change: Partial<SkillDraft>) => setDraft((now) => ({ ...now, ...change }));

  async function send(publish: () => Promise<string>) {
    setRefused(null);
    setBusy(true);
    try {
      const id = await publish();
      await client.invalidateQueries({ queryKey: ["own-skills", org] });
      await client.invalidateQueries({ queryKey: ["own-skill", org, id] });
      router.push(ownSkillHref(id));
    } catch (cause) {
      setRefused(cause);
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (raw === null && (nameBad || whenBad)) return;
    const written = { ...(files ?? {}), "SKILL.md": raw ?? composeSkillMd({ ...draft, name }) };
    void send(async () => {
      if (skill) {
        await publishScopedSkillVersion(org, skill.id, { files: written });
        return skill.id;
      }
      const made = await createScopedSkill(org, {
        scope: owner.scope,
        ...(owner.scope === "project" ? { project: owner.project } : {}),
        files: written,
      });
      return made.id;
    });
  }

  return (
    <div className="space-y-6">
      <Card>
        <form onSubmit={submit} className="space-y-4 text-sm" noValidate>
          <label className="flex min-h-6 items-center gap-2 pointer-coarse:min-h-11">
            <input
              type="checkbox"
              role="switch"
              checked={raw !== null}
              onChange={(event) => {
                if (event.target.checked) setRaw(composeSkillMd({ ...draft, name }));
                else {
                  setDraft(readSkillMd(raw ?? ""));
                  setRaw(null);
                }
              }}
            />
            <span>{t("agents.own.raw")}</span>
          </label>
          {raw !== null ? (
            <Field label="SKILL.md">
              {(props) => (
                <Textarea
                  {...props}
                  className="min-h-80 font-mono"
                  spellCheck={false}
                  value={raw}
                  onChange={(event) => setRaw(event.target.value)}
                />
              )}
            </Field>
          ) : (
            <>
              <Field
                label={t("agents.own.name")}
                hint={t(skill ? "agents.own.nameKept" : "agents.own.nameRule")}
                error={tried && nameBad ? t("agents.own.nameBad") : undefined}
              >
                {(props) => (
                  <Input
                    {...props}
                    value={name}
                    readOnly={!!skill}
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    maxLength={63}
                    onChange={(event) => set({ name: event.target.value })}
                  />
                )}
              </Field>
              <Field
                label={t("agents.own.when")}
                hint={t("agents.own.whenHint")}
                error={tried && whenBad ? t("agents.own.whenBad") : undefined}
              >
                {(props) => (
                  <Textarea
                    {...props}
                    className="min-h-16"
                    value={draft.when}
                    onChange={(event) => set({ when: event.target.value })}
                  />
                )}
              </Field>
              <Field label={t("agents.own.instructions")} hint={t("agents.own.instructionsHint")}>
                {(props) => (
                  <Textarea
                    {...props}
                    className="min-h-64"
                    value={draft.body}
                    onChange={(event) => set({ body: event.target.value })}
                  />
                )}
              </Field>
            </>
          )}
          {Object.keys(files ?? {}).length > 1 && <p className="text-xs text-ink-muted">{t("agents.own.otherFiles")}</p>}
          {refused !== null && <Refusal error={refused} />}
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" tone="primary" disabled={busy}>
              {busy ? t("agents.own.publishing") : t(skill ? "agents.own.publish" : "agents.own.create")}
            </Button>
            <Link href={skill ? ownSkillHref(skill.id) : ownListHref(owner)} className={buttonClasses("secondary")}>
              {t("agents.own.cancel")}
            </Link>
          </div>
        </form>
      </Card>
      <Card title={t("agents.own.zipTitle")}>
        <div className="space-y-2 text-sm">
          <p className="text-ink-muted">{t(skill ? "agents.own.zipSameName" : "agents.own.zipHint")}</p>
          <label className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-ink-muted">{t("agents.own.zip")}</span>
            <input
              className="min-w-0 max-w-full pointer-coarse:min-h-11"
              type="file"
              accept=".zip,application/zip"
              disabled={busy}
              onChange={(event) => {
                const input = event.target;
                const archive = input.files?.[0];
                // Emptied, so that the same file corrected on disk can be picked again.
                if (archive) void send(async () => (await importScopedSkill(org, owner, archive, skill?.id)).id).then(() => (input.value = ""));
              }}
            />
          </label>
        </div>
      </Card>
    </div>
  );
}

/** The list a skill of `owner` is in. */
export function ownListHref(owner: Owner): string {
  return owner.scope === "personal"
    ? "/skills?scope=mine"
    : `/skills?scope=project&project=${encodeURIComponent(owner.project ?? "")}`;
}
