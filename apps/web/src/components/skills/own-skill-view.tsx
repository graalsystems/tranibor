// SPDX-License-Identifier: Apache-2.0
"use client";

import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { OrgPageHeader } from "@/components/org-page-header";
import { Findings, RiskBadge } from "@/components/skills/gate";
import { Refusal } from "@/components/skills/refusal";
import { useWhere } from "@/components/skills/share-requests";
import { SkillPreview, SkillRaw } from "@/components/skills/skill-contents";
import { ownListHref, ownSkillHref } from "@/components/skills/skill-editor";
import { ProjectPicker } from "@/components/pickers/directory";
import {
  Badge,
  Breadcrumbs,
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  Select,
  Tabs,
  Textarea,
  buttonClasses,
  tabClasses,
} from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { nextCursor, useEveryPage } from "@/lib/paging";
import {
  decideSkillShareRequest,
  deleteScopedSkill,
  getAskSkillSettings,
  getScopedSkill,
  getScopedSkillVersion,
  listSkillShareRequests,
  shareScopedSkill,
  updateScopedSkill,
} from "@/lib/scoped-skills-api";
import { useSession } from "@/lib/session";
import { prepareAsk } from "@/lib/try-skill";
import type { ScopedSkill } from "@tranibor/contracts/api";

/**
 * A skill of a person or of a project: its versions and their files (read only), what the check noted, sharing
 * a copy, archiving and deleting. `may_edit` is the server's: without it, the page is read only.
 */
export function OwnSkillView({ id }: { id: string }) {
  const { t } = useMessages();
  const { org } = useSession();
  const client = useQueryClient();
  const router = useRouter();
  const skill = useQuery({ queryKey: ["own-skill", org, id], queryFn: () => getScopedSkill(org, id), enabled: !!org });
  const settings = useQuery({ queryKey: ["ask-skills", org], queryFn: () => getAskSkillSettings(org), enabled: !!org });
  const off = settings.data?.own_skills === false;
  const [chosen, setChosen] = useState<number | null>(null);
  const number = chosen ?? skill.data?.latest_version ?? null;
  const version = useQuery({
    queryKey: ["own-skill-version", org, id, number],
    queryFn: () => getScopedSkillVersion(org, id, number ?? 1),
    enabled: number !== null,
  });
  const [picked, setPicked] = useState<string | null>(null);
  const [mode, setMode] = useState<"preview" | "raw">("preview");
  const [error, setError] = useState<string | null>(null);
  if (!skill.data)
    return skill.error ? <ErrorNote>{String(skill.error)}</ErrorNote> : <Empty>{t("agents.own.reading")}</Empty>;
  const data = skill.data;
  const owner = { scope: data.scope, project: data.project };
  const archived = data.status === "archived";

  async function reread() {
    await client.invalidateQueries({ queryKey: ["own-skill", org, id] });
    await client.invalidateQueries({ queryKey: ["own-skills", org] });
  }

  async function setStatus(status: "active" | "archived") {
    setError(null);
    try {
      await updateScopedSkill(org, id, status);
      await reread();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }

  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/skills", label: t("agents.composition.skills") },
          {
            href: ownListHref(owner),
            label: data.scope === "personal" ? t("agents.own.mine") : <span data-verbatim>{data.project}</span>,
          },
          { label: <span data-verbatim>{data.name}</span> },
        ]}
      />
      <OrgPageHeader
        title={<span data-verbatim>{data.name}</span>}
        eyebrow={`${t("agents.definition.version")} ${data.latest_version}`}
        description={data.description ? <span data-verbatim>{data.description}</span> : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {!archived && !off && (
              <Button
                onClick={() => {
                  prepareAsk(org, data);
                  router.push("/ask");
                }}
              >
                {t("agents.own.try")}
              </Button>
            )}
            {data.may_edit && (
              <>
                {!off && (
                  <Link href={`${ownSkillHref(id)}/edit`} className={buttonClasses("secondary")}>
                    {t("agents.own.newVersion")}
                  </Link>
                )}
                <Button onClick={() => void setStatus(archived ? "active" : "archived")}>
                  {t(archived ? "agents.own.restore" : "agents.own.archive")}
                </Button>
                <ConfirmedGesture
                  question={t("agents.own.deleteQuestion", { name: data.name })}
                  confirmer={t("agents.own.delete")}
                  tonDuBouton="danger"
                  action={async () => {
                    await deleteScopedSkill(org, id);
                    await client.invalidateQueries({ queryKey: ["own-skills", org] });
                    // Its requests went with it.
                    await client.invalidateQueries({ queryKey: ["skill-shares", org] });
                    router.push(ownListHref(owner));
                  }}
                >
                  {t("agents.own.delete")}
                </ConfirmedGesture>
              </>
            )}
          </div>
        }
      />
      {archived && (
        <p className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
          <Badge tone="neutral" dot={false}>
            {t("agents.own.archived")}
          </Badge>
          {t("agents.own.archivedNote")}
        </p>
      )}
      {off && <p className="text-sm text-ink-muted">{t("agents.own.off")}</p>}
      {!data.may_edit && <p className="text-sm text-ink-muted">{t("agents.own.readOnly")}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
      {version.data && (
        <Card title={t("agents.own.checked")}>
          <div className="space-y-3 text-sm">
            <RiskBadge risk={version.data.risk} />
            <Findings findings={version.data.findings} />
          </div>
        </Card>
      )}
      <Card
        title={t("agents.own.files")}
        action={
          data.latest_version > 1 ? (
            <label className="flex items-center gap-2 text-xs">
              <span className="text-ink-muted">{t("agents.definition.version")}</span>
              <Select
                aria-label={t("agents.skill.versionToSee")}
                className="w-auto"
                value={number ?? ""}
                onChange={(event) => setChosen(Number(event.target.value))}
              >
                {(data.versions ?? []).map((each) => (
                  <option key={each.version} value={each.version}>
                    v{each.version}
                  </option>
                ))}
              </Select>
            </label>
          ) : undefined
        }
      >
        {version.error ? (
          <ErrorNote>{String(version.error)}</ErrorNote>
        ) : !version.data ? (
          <p className="text-sm text-ink-muted">{t("agents.skill.readingFiles")}</p>
        ) : (
          <div className="space-y-3">
            <Tabs aria-label={t("agents.skill.mode")} className="gap-4">
              {(["preview", "raw"] as const).map((each) => (
                <button
                  key={each}
                  type="button"
                  aria-pressed={mode === each}
                  className={tabClasses(mode === each)}
                  onClick={() => setMode(each)}
                >
                  {t(each === "preview" ? "agents.skill.preview" : "agents.skill.raw")}
                </button>
              ))}
            </Tabs>
            {mode === "preview" ? (
              <SkillPreview
                files={version.data.files ?? {}}
                onOpen={(path) => {
                  setPicked(path);
                  setMode("raw");
                }}
              />
            ) : (
              <SkillRaw files={version.data.files ?? {}} selected={picked} onSelect={setPicked} />
            )}
          </div>
        )}
      </Card>
      {data.may_edit && !off && <Sharing skill={data} onChanged={reread} />}
    </div>
  );
}

/** A copy of the latest version for a project or the organisation: done at once, or asked (ADR 0362 §4). */
function Sharing({ skill, onChanged }: { skill: ScopedSkill; onChanged: () => Promise<void> }) {
  const { t } = useMessages();
  const { org } = useSession();
  const client = useQueryClient();
  const where = useWhere();
  const [scope, setScope] = useState<"org" | "project">("org");
  const [project, setProject] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<"accepted" | "pending" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const requests = useInfiniteQuery({
    queryKey: ["skill-shares", org],
    queryFn: ({ pageParam }) => listSkillShareRequests(org, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
  });
  useEveryPage(requests);
  const pending = skill.share_request?.status === "pending" ? skill.share_request : null;
  // The newest first: a refusal is said until another request follows it.
  const last = requests.data?.pages.flatMap((page) => page.items).find((each) => each.skill_id === skill.id);

  async function changed() {
    await client.invalidateQueries({ queryKey: ["skill-shares", org] });
    await onChanged();
  }

  async function share() {
    setError(null);
    setDone(null);
    setBusy(true);
    try {
      const made = await shareScopedSkill(org, skill.id, {
        scope,
        ...(scope === "project" ? { project } : {}),
        ...(message.trim() ? { message: message.trim() } : {}),
      });
      setDone(made.status === "accepted" ? "accepted" : "pending");
      setMessage("");
      await changed();
    } catch (cause) {
      setError(cause);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={t("agents.own.share")}>
      <div className="space-y-3 text-sm">
        {done && <p role="status">{t(done === "accepted" ? "agents.own.shared" : "agents.own.asked")}</p>}
        {pending ? (
          <div className="space-y-2" data-testid="pending-share">
            <p>
              {t("agents.own.pending", {
                who: pending.asked_by ?? t("agents.own.someone"),
                version: pending.version,
                where: where(pending),
              })}
            </p>
            <ConfirmedGesture
              question={t("agents.own.withdrawQuestion", { name: skill.name })}
              confirmer={t("agents.own.withdraw")}
              action={async () => {
                await decideSkillShareRequest(org, pending.id, { status: "withdrawn" });
                setDone(null);
                await changed();
              }}
            >
              {t("agents.own.withdraw")}
            </ConfirmedGesture>
          </div>
        ) : (
          <>
            {last?.status === "refused" && (
              <p className="break-words text-ink-muted">
                {t("agents.own.lastRefused", { where: where(last), reason: last.reason ?? "" })}
              </p>
            )}
            <p className="text-ink-muted">{t("agents.own.shareHint")}</p>
            <Field label={t("agents.own.shareWith")} className="max-w-sm">
              {(props) => (
                <Select {...props} value={scope} onChange={(event) => setScope(event.target.value as "org" | "project")}>
                  <option value="org">{t("agents.own.theOrg")}</option>
                  <option value="project">{t("agents.own.aProject")}</option>
                </Select>
              )}
            </Field>
            {scope === "project" && (
              <Field label={t("agents.own.project")} className="max-w-sm">
                {(props) => <ProjectPicker {...props} org={org} value={project} onChange={setProject} />}
              </Field>
            )}
            <Field label={t("agents.own.message")}>
              {(props) => (
                <Textarea
                  {...props}
                  className="min-h-16"
                  maxLength={2000}
                  value={message}
                  onChange={(event) => setMessage(event.target.value)}
                />
              )}
            </Field>
            {error !== null && <Refusal error={error} title="agents.own.notShared" />}
            <Button tone="primary" disabled={busy || (scope === "project" && !project)} onClick={() => void share()}>
              {t("agents.own.share")}
            </Button>
          </>
        )}
      </div>
    </Card>
  );
}
