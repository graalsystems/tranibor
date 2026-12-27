// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import {
  Badge,
  Button,
  ErrorNote,
  Field,
  Input,
  type Tone,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { toneOfRisk } from "@/lib/levels";
import { groupFindings } from "@/lib/skill-contents";
import { skillSlugError } from "@/lib/skill-slug";
import type {
  Skill,
  SkillCandidate,
  SkillFinding,
  SkillGitPreview,
  SkillUpdate,
  SkillVersion,
} from "@/lib/types";

/**
 * The supply-chain gate of a skill, as the console shows it (S32-06, ADR 0050): a risk tier, what
 * the scan found, and whether the version waits for a second person.
 */

export type Risk = "low" | "medium" | "high";

export { toneOfRisk };

/** The badge of a version: its risk, and `pending review` while a high-risk version waits. */
/** The words of each risk tier; a tier this console does not know is said as `<Tier> risk`. */
const RISK: Record<string, MessageKey> = {
  low: "agents.gate.risk.low",
  medium: "agents.gate.risk.medium",
  high: "agents.gate.risk.high",
};

export function RiskBadge({
  risk,
  reviewStatus,
}: {
  risk?: string | null;
  reviewStatus?: string | null;
}) {
  const { t } = useMessages();
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Badge tone={toneOfRisk(risk)} data-testid="risk">
        {risk
          ? risk in RISK
            ? t(RISK[risk]!)
            : t("agents.gate.risk.other", {
                tier: `${risk[0]!.toUpperCase()}${risk.slice(1)}`,
              })
          : t("agents.gate.notAssessed")}
      </Badge>
      {reviewStatus === "pending_review" && (
        <Badge tone="waiting" data-testid="review">
          {t("agents.gate.pendingReview")}
        </Badge>
      )}
    </span>
  );
}

/** A code shown as words starts with a capital, like everything the console writes (ADR 0048). */
function sentence(text: string): string {
  return text ? `${text[0]!.toUpperCase()}${text.slice(1)}` : text;
}

/** The words of each thing the gate looks for; one this console does not know is said as its code. */
const FINDING: Record<string, MessageKey> = {
  script: "agents.gate.code.script",
  executable: "agents.gate.code.executable",
  outbound_url: "agents.gate.code.outbound_url",
  credential: "agents.gate.code.credential",
  mcp_reference: "agents.gate.code.mcp_reference",
  prompt_injection: "agents.gate.code.prompt_injection",
  hidden_unicode: "agents.gate.code.hidden_unicode",
  obfuscated: "agents.gate.code.obfuscated",
  pipe_to_shell: "agents.gate.code.pipe_to_shell",
  licence_missing: "agents.gate.code.licence_missing",
  licence_not_open: "agents.gate.code.licence_not_open",
  scanner_failed: "agents.gate.code.scanner_failed",
  scanner_incomplete: "agents.gate.code.scanner_incomplete",
  osv_mirror_missing: "agents.gate.code.osv_mirror_missing",
};

export function useFindingLabel(): (code: string) => string {
  const { t } = useMessages();
  return (code) =>
    code in FINDING ? t(FINDING[code]!) : sentence(code.replaceAll("_", " "));
}

/**
 * The gate's own sentences (`services/skill_gate.py`), each with what it names, if anything. The scan answers them
 * in English and keeps them with the version; any other sentence, a scanner's report say, is shown as sent.
 */
const DETAIL: Record<string, [RegExp, MessageKey]> = {
  script: [/^an executable script ships with the skill$/, "agents.gate.detail.script"],
  executable: [/^a file with an executable bit$/, "agents.gate.detail.executable"],
  outbound_url: [/^an outbound URL to (.+)$/, "agents.gate.detail.outbound_url"],
  mcp_reference: [/^an MCP reference: `(.+)`$/, "agents.gate.detail.mcp_reference"],
  prompt_injection: [/^a prompt-injection phrase: “([^]+)”$/, "agents.gate.detail.prompt_injection"],
  hidden_unicode: [/^an invisible or bidirectional character (U\+[0-9A-F]+)$/, "agents.gate.detail.hidden_unicode"],
  obfuscated: [/^an encoded blob, or code that decodes then runs it$/, "agents.gate.detail.obfuscated"],
  pipe_to_shell: [/^a download piped into a shell$/, "agents.gate.detail.pipe_to_shell"],
  licence_missing: [/^no licence found: the right to use it is unknown$/, "agents.gate.detail.licence_missing"],
  licence_not_open: [/^`(.+)` is not an open-source licence$/, "agents.gate.detail.licence_not_open"],
};

export function useFindingDetail(): (code: string, detail: string) => string {
  const { t } = useMessages();
  return (code, detail) => {
    const [sentence, key] = DETAIL[code] ?? [];
    const read = sentence?.exec(detail);
    return read && key ? t(key, { value: read[1] ?? "" }) : detail;
  };
}

const SEVERITY_TONE: Record<string, Tone> = {
  critical: "danger",
  warning: "warn",
  info: "neutral",
};

/** What the scan found, the most severe first. */
export function sortFindings(findings: SkillFinding[]): SkillFinding[] {
  const rank: Record<string, number> = { critical: 0, warning: 1, info: 2 };
  return [...findings].sort(
    (a, b) => (rank[a.severity] ?? 3) - (rank[b.severity] ?? 3),
  );
}

function where(place: { file: string | null; line: number | null }): string {
  return `${place.file ?? ""}${place.line ? `:${place.line}` : ""}`;
}

/**
 * What the scan found, one line per kind with its count, the most severe first (OR-1204-09): a kind
 * found once reads in full; a kind found several times folds its details — each distinct one (an
 * outbound URL's host) with how many files say it, and where.
 */
export function Findings({
  findings,
}: {
  findings: SkillFinding[] | null | undefined;
}) {
  const { t } = useMessages();
  const label = useFindingLabel();
  const say = useFindingDetail();
  if (!findings || findings.length === 0)
    return (
      <p className="text-xs text-ink-muted">{t("agents.gate.nothingFound")}</p>
    );
  return (
    <ul className="space-y-1 text-xs" data-testid="findings">
      {groupFindings(findings).map((group) => {
        const badge = (
          <Badge tone={SEVERITY_TONE[group.severity] ?? "neutral"} dot={false}>
            {label(group.code)}
          </Badge>
        );
        if (group.count === 1) {
          const only = group.details[0]!;
          const place = only.places[0]!;
          return (
            <li
              key={group.code}
              className="flex flex-wrap items-baseline gap-2"
              data-testid="finding-group"
            >
              {badge}
              <span>{say(group.code, only.detail)}</span>
              {place.file && (
                <code className="text-ink-muted">{where(place)}</code>
              )}
            </li>
          );
        }
        return (
          <li key={group.code} data-testid="finding-group">
            <details className="group">
              <summary className="flex cursor-pointer list-none flex-wrap items-baseline gap-2 marker:hidden [&::-webkit-details-marker]:hidden">
                <span
                  aria-hidden
                  className="text-ink-muted transition-transform group-open:rotate-90"
                >
                  ›
                </span>
                {badge}
                <span className="font-medium">×{group.count}</span>
                <span className="text-ink-muted">
                  {group.details.length === 1
                    ? say(group.code, group.details[0]!.detail)
                    : t("agents.gate.distinct", {
                        count: group.details.length,
                      })}
                </span>
              </summary>
              <ul className="mt-1 ml-5 space-y-1">
                {group.details.map((entry) => (
                  <li key={entry.detail}>
                    <span>{say(group.code, entry.detail)}</span>
                    <span className="text-ink-muted">
                      {" · "}
                      {entry.places.length === 1
                        ? t("agents.gate.timesOne")
                        : t("agents.gate.timesMany", {
                            count: entry.places.length,
                          })}
                    </span>
                    {entry.places.some((p) => p.file) && (
                      <span className="block break-all text-ink-muted">
                        {entry.places
                          .filter((p) => p.file)
                          .map((p, index) => (
                            <code key={index} className="mr-2">
                              {where(p)}
                            </code>
                          ))}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </details>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * Why a candidate cannot be imported: the API's problem, or a new skill's reserved slug (S55-17) — a
 * skill the organisation already has under that slug keeps taking its next versions.
 */
export function candidateProblem(
  candidate: SkillCandidate,
): string | undefined {
  if (candidate.problem) return candidate.problem;
  if (candidate.name && !candidate.existing_version)
    return skillSlugError(candidate.name);
  return undefined;
}

/** A candidate can be picked when it passed the checks and has a name. */
export function importable(candidate: SkillCandidate): boolean {
  return !candidateProblem(candidate) && !!candidate.name;
}

/**
 * Import from a repository: the preview resolves the reference to a commit and lists the skills
 * found there, each with its risk; the import pins THAT commit, never the branch typed.
 */
export function GitImport({
  org,
  onImported,
}: {
  org: string;
  onImported?: (skills: Skill[]) => void;
}) {
  const { t } = useMessages();
  const [repo, setRepo] = useState("https://github.com/anthropics/skills");
  const [ref, setRef] = useState("main");
  const [path, setPath] = useState("skills");
  const [preview, setPreview] = useState<SkillGitPreview | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const guard = useEgressGuard();

  async function look() {
    setError(null);
    setDone(null);
    setBusy(true);
    try {
      setPreview(
        await guard(
          (allow) =>
            api.previewSkillsFromGit(org, {
              repo_url: repo,
              ref,
              path,
              ...egressFlag(allow),
            }),
          {
            gesture: `Import skills from ${repo}`,
            origin: `skill-import:${repo.replace(/^https:\/\//, "").replace(/\.git$/, "")}`,
            reason: `importing skills from ${repo}`,
          },
        ),
      );
      setChosen([]);
    } catch (cause) {
      setPreview(null);
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.gate.previewRefused"),
      );
    } finally {
      setBusy(false);
    }
  }

  async function bring() {
    if (!preview) return;
    setError(null);
    setBusy(true);
    try {
      const skills = await guard(
        (allow) =>
          api.importSkillsFromGit(org, {
            repo_url: preview.repo,
            sha: preview.sha,
            path: preview.path,
            skills: chosen,
            ...egressFlag(allow),
          }),
        {
          gesture: `Import ${chosen.join(", ")} from ${preview.repo}`,
          origin: `skill-import:${preview.repo.replace(/^https:\/\//, "")}`,
          reason: `importing skills from ${preview.repo}`,
        },
      );
      const pending = skills
        .filter((s) => s.review_status === "pending_review")
        .map((s) => s.slug);
      setDone(
        t("agents.gate.imported", {
          skills: skills
            .map((s) => `${s.slug} v${s.latest_version}`)
            .join(", "),
          sha: preview.sha.slice(0, 12),
        }) +
          (pending.length
            ? t("agents.gate.waits", { skills: pending.join(", ") })
            : ""),
      );
      setChosen([]);
      onImported?.(skills);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.skills.importRefused"),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <p className="text-ink-muted">{t("agents.gate.gitIntro")}</p>
      <div className="grid gap-3 md:grid-cols-[2fr_1fr_1fr]">
        <Field label={t("agents.gate.repository")}>
          {(props) => (
            <Input
              {...props}
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("agents.gate.ref")}>
          {(props) => (
            <Input
              {...props}
              value={ref}
              onChange={(e) => setRef(e.target.value)}
            />
          )}
        </Field>
        <Field label={t("agents.gate.folder")}>
          {(props) => (
            <Input
              {...props}
              value={path}
              onChange={(e) => setPath(e.target.value)}
            />
          )}
        </Field>
      </div>
      <Button onClick={() => void look()} disabled={busy || !repo || !ref}>
        {t("agents.gate.preview")}
      </Button>
      {preview && (
        <div className="space-y-2" data-testid="preview">
          <p className="text-xs text-ink-muted">
            <code>{preview.repo}</code> {t("agents.gate.at")}{" "}
            <code>{preview.sha}</code>
            {preview.allowed
              ? t("agents.gate.allowed")
              : t("agents.gate.notAllowed")}
          </p>
          {preview.skills.length === 0 ? (
            <p className="text-ink-muted">{t("agents.gate.noFolder")}</p>
          ) : (
            <ul className="space-y-2">
              {preview.skills.map((candidate) => (
                <li
                  key={candidate.path}
                  className="space-y-1 border-t border-line pt-2"
                >
                  <label className="flex flex-wrap items-center gap-2">
                    <input
                      type="checkbox"
                      disabled={!importable(candidate)}
                      checked={
                        !!candidate.name && chosen.includes(candidate.name)
                      }
                      onChange={(e) => {
                        const name = candidate.name ?? "";
                        setChosen((now) =>
                          e.target.checked
                            ? [...now, name]
                            : now.filter((n) => n !== name),
                        );
                      }}
                    />
                    <span className="font-medium">
                      {candidate.name ?? candidate.path}
                    </span>
                    <RiskBadge risk={candidate.risk} />
                    <span className="text-xs text-ink-muted">
                      {t("agents.runtimeForm.filesMany", {
                        count: candidate.files ?? 0,
                      })}{" "}
                      · {candidate.licence ?? t("agents.gate.noLicence")}
                      {candidate.existing_version
                        ? t("agents.gate.nextVersion", {
                            version: candidate.existing_version,
                          })
                        : ""}
                    </span>
                  </label>
                  {candidateProblem(candidate) ? (
                    <p className="text-xs text-danger-text">
                      {candidateProblem(candidate)}
                    </p>
                  ) : (
                    <Findings findings={candidate.findings} />
                  )}
                </li>
              ))}
            </ul>
          )}
          <Button
            tone="accent"
            onClick={() => void bring()}
            disabled={busy || chosen.length === 0}
          >
            {t("agents.gate.importAt", {
              count: chosen.length || "",
              sha: preview.sha.slice(0, 12),
            })}
          </Button>
        </div>
      )}
      {done && <p role="status">{done}</p>}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/** Who may approve: an administrator — the API decides — who is not the importer. */
export function canApprove(
  version: Pick<SkillVersion, "review_status" | "created_by">,
  me: string | null | undefined,
): boolean {
  return (
    version.review_status === "pending_review" &&
    !!me &&
    me.toLowerCase() !== (version.created_by ?? "").toLowerCase()
  );
}

/** A version's gate: its risk, where it comes from, what the scan found, and the second reviewer. */
export function VersionGate({
  org,
  slug,
  version,
  me,
  onChanged,
}: {
  org: string;
  slug: string;
  version: SkillVersion;
  me?: string | null;
  onChanged?: () => void;
}) {
  const { t } = useMessages();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  async function approve(force = false) {
    setError(null);
    setBusy(true);
    try {
      await api.approveSkillVersion(
        org,
        slug,
        version.version,
        force ? { reason: reason.trim() } : undefined,
      );
      onChanged?.();
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.gate.approvalRefused"),
      );
    } finally {
      setBusy(false);
    }
  }
  const mine =
    version.review_status === "pending_review" && !canApprove(version, me);
  return (
    <div className="space-y-3 text-sm" data-testid="gate">
      <div className="flex flex-wrap items-center gap-2">
        <RiskBadge risk={version.risk} reviewStatus={version.review_status} />
        {version.reviewed_by && (
          <span className="text-xs text-ink-muted">
            {t("agents.gate.approvedBy", { who: version.reviewed_by })}
          </span>
        )}
      </div>
      {version.source && (
        <p className="text-xs text-ink-muted">
          {t("agents.gate.from")} <code>{version.source.repo}</code>{" "}
          {t("agents.gate.at")} <code>{version.source.sha.slice(0, 12)}</code>
          {version.source.path ? (
            <>
              {" "}
              {t("agents.gate.in")} <code>{version.source.path}</code>
            </>
          ) : null}{" "}
          · {version.source.licence ?? t("agents.gate.noLicenceFound")}
        </p>
      )}
      <Findings findings={version.findings} />
      {version.review_status === "pending_review" && (
        <div className="space-y-1">
          <p className="text-xs text-ink-muted">
            {t("agents.gate.noAgentUntil", {
              who: version.created_by ?? t("agents.gate.importer"),
            })}
          </p>
          <Button
            tone="primary"
            onClick={() => void approve()}
            disabled={busy || mine}
          >
            {t("agents.gate.approve", { version: version.version })}
          </Button>
          {mine && (
            <div className="space-y-1" data-testid="force-approval">
              <p className="text-xs text-ink-muted">
                {t("agents.gate.youImported")}
              </p>
              <Input
                aria-label={t("agents.gate.forceReason")}
                placeholder={t("agents.gate.forcePlaceholder")}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              <Button
                onClick={() => void approve(true)}
                disabled={busy || reason.trim().length < 10}
              >
                {t("agents.gate.force", { version: version.version })}
              </Button>
            </div>
          )}
        </div>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/** Whether the repository moved: a proposal — importing its SHA is a separate, deliberate step. */
export function UpdateCheck({ org, slug }: { org: string; slug: string }) {
  const { t } = useMessages();
  const [update, setUpdate] = useState<SkillUpdate | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function check() {
    setError(null);
    try {
      setUpdate(await api.checkSkillUpdate(org, slug));
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("agents.gate.checkRefused"),
      );
    }
  }
  return (
    <div className="space-y-2 text-sm">
      <Button onClick={() => void check()}>{t("agents.gate.check")}</Button>
      {update &&
        (update.up_to_date ? (
          <p role="status">
            {t("agents.gate.upToDate", { sha: update.sha.slice(0, 12) })}
          </p>
        ) : (
          <div role="status" className="space-y-1 text-xs">
            <p>
              {t("agents.gate.nowAt", { ref: update.ref })}{" "}
              <code>{update.sha}</code>
              {update.problem ? ` — ${update.problem}` : ""}.
            </p>
            {!update.problem && (
              <p className="text-ink-muted">
                {t("agents.gate.changes", {
                  added: (update.added ?? []).join(", ") || "—",
                  modified: (update.modified ?? []).join(", ") || "—",
                  removed: (update.removed ?? []).join(", ") || "—",
                })}
              </p>
            )}
          </div>
        ))}
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
