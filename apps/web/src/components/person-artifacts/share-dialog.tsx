// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { artifactGrantsKey, artifactHeadKey, MY_ARTIFACTS_KEY } from "@/components/ask/artifact-keys";
import { GroupPicker, MemberPicker, ProjectPicker } from "@/components/pickers/directory";
import { Button, buttonClasses, Empty, ErrorNote, LEGENDE, Select } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { assistantsApi, type ArtifactGrant, type ArtifactGrantCreate, type ArtifactSharingRefused } from "@/lib/assistants-api";
import { shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { artifactSharesKey, type CopiedOutput } from "./copied-from";
import { MadeFrom } from "./made-from";

/**
 * Who an artifact may be shared with (ADR 0295 §7). A person is a member and nobody else, so there is one way to
 * name them: the member field, which searches names and addresses alike. No kind takes an address typed by hand.
 */
const KINDS = ["user", "group", "project", "org"] as const satisfies readonly ArtifactGrantCreate["subject_type"][];
type Kind = (typeof KINDS)[number];
/** The field that names a subject, one of the directory's pickers: what it is called and what it says while empty. */
const FIELDS = {
  user: { label: "partsA.knowledgeAccess.member", empty: "partsA.knowledgeAccess.chooseMember" },
  group: { label: "partsA.knowledgeAccess.group", empty: "partsA.knowledgeAccess.chooseGroup" },
  project: { label: "partsA.knowledgeAccess.project", empty: "partsA.knowledgeAccess.chooseProject" },
} as const satisfies Record<Exclude<Kind, "org">, { label: MessageKey; empty: MessageKey }>;
/**
 * What a grant lets its subject do (ADR 0295 §7, amended by ADR 0314 §3): a viewer reads, and writes only its own
 * private records of an artifact with data; an editor also writes the shared ones. Neither keeps, shares or erases.
 */
const ROLES = ["viewer", "editor"] as const satisfies readonly ArtifactGrant["role"][];
type Role = (typeof ROLES)[number];
/** The refusals the server names (`code`), each said in the person's language: what may be shared, then who may be named. */
const REFUSALS = ["unknown_subject", "subject_is_owner", "sharing_off", "restricted_not_shared", "already_published", "too_many_grants", "nothing_to_share", "not_shared", "source_not_readable", "organisation_role_required", "too_large", "too_many"] as const;

/** What the person asked for: it is asked again, confirmed, when the server wants the second confirmation. */
type Gesture = { what: "share"; body: ArtifactGrantCreate } | { what: "publish"; version: number };

type Translate = (key: MessageKey, values?: Record<string, string | number>) => string;

/** A refusal in one sentence: the server's code when the console has words for it, else the server's own. */
function refusalOf(cause: unknown, t: Translate): string {
  if (cause instanceof ApiError) {
    const refused = cause.problem as Partial<Omit<ArtifactSharingRefused, "code">> & { code?: string };
    const code = REFUSALS.find((each) => each === refused.code);
    if (code) return t(`shell.artifacts.share.refused.${code}`, { n: refused.published_version ?? refused.version ?? "" });
  }
  return t("shell.artifacts.share.failed", { reason: cause instanceof Error ? cause.message : String(cause) });
}

/**
 * Sharing an artifact (S95-07, ADR 0295 §7 to §10), its owner's gesture: which version others read, the plain fact
 * that a reader gets what it says whatever their own rights at the sources, what that version was made from, who
 * reads it now, and one more subject to share it with. A restricted version is asked for twice: the server refuses
 * the first request and names the restricted sources, the dialog shows them, and the confirmed request follows.
 * The same holds for publishing a later version. What the organisation forbids is said before a click when the
 * server's own answer already says so, and after one otherwise: the server decides, the dialog never guesses.
 *
 * With `ticket` it shares an output of a ticket (S95-11, ADR 0295 §14): from the ticket, where the first share has no
 * artifact yet (`id` is null) and makes it, and from the copy's own viewer. Every version it names is then the
 * ticket's, a share goes through the ticket's route, and "Publish" copies a later version of the ticket first.
 */
export function ShareDialog({
  id,
  org,
  name,
  version,
  ticket,
  onClose,
}: {
  /** The artifact; null for an output of a ticket the person does not share yet. */
  id: string | null;
  /** The slug of the organisation the artifact belongs to, which may not be the one in view: its members, its projects. */
  org: string;
  name: string;
  /** The version in view: the one a first share publishes, and the one "Publish" offers. Every request names its version. */
  version: number;
  /** The ticket's output this is, or is a copy of: `version` is then the ticket's. */
  ticket?: CopiedOutput;
  onClose: () => void;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [kind, setKind] = useState<Kind>("user");
  const [subject, setSubject] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The second step: the gesture the server wants confirmed, and the restricted sources it named.
  const [asked, setAsked] = useState<{ gesture: Gesture; version: number; sources: readonly string[] } | null>(null);

  const grants = useQuery({ queryKey: artifactGrantsKey(id ?? ""), queryFn: () => assistantsApi.artifactGrants(id!), enabled: id !== null, retry: false });
  const held = grants.data?.grants ?? [];
  const published = held.length > 0 ? ((ticket ? ticket.published : grants.data?.published_version) ?? null) : null;
  // The version others read: the published one, or the one the first share is about to publish.
  const read = published ?? version;
  const revision = useQuery({
    queryKey: ["artifact-version", id, read],
    queryFn: () => assistantsApi.artifactVersion(id!, read),
    // What a ticket's output was made from is the ticket: its readers are told that, and nothing else is recorded.
    enabled: grants.data !== undefined && !ticket,
    // A version never changes: another content is another version.
    staleTime: Infinity,
    retry: false,
  });
  // The readers see another version than the one in view: publishing that one is offered, with what IT was made from.
  const behind = published !== null && published !== version;
  const next = useQuery({
    queryKey: ["artifact-version", id, version],
    queryFn: () => assistantsApi.artifactVersion(id!, version),
    enabled: behind && !ticket,
    staleTime: Infinity,
    retry: false,
  });
  const sharing = grants.data?.sharing ?? "all";
  // What the server already said it will refuse: the person is not offered a click that can only fail.
  const forbids = (restricted: boolean | undefined): MessageKey | null =>
    ticket?.item === null ? "shell.artifacts.share.refused.source_not_readable" : sharing === "off" ? "shell.artifacts.share.refused.sharing_off" : sharing === "not_restricted" && restricted ? "shell.artifacts.share.refused.restricted_not_shared" : null;
  const forbidden = forbids(revision.data?.restricted);
  const unpublishable = behind ? forbids(next.data?.restricted) : null;

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || dialog.open) return;
    // jsdom has no `showModal`: the attribute is enough to show it there.
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  }, []);

  // Escape is the dialog's while it is open, wherever the focus is: a button that was just disabled loses it to the
  // page, and the panel the dialog was opened from would close with it. Claimed before anything behind hears it
  // (`SidePanel` leaves a prevented Escape alone).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      // A field's open list closes first, and only it: it claims this Escape (`useDismiss`).
      if (event.defaultPrevented || ref.current?.querySelector('[role="combobox"][aria-expanded="true"]')) return;
      event.preventDefault();
      if (!busy) onClose();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [busy, onClose]);

  async function run(gesture: Gesture, confirmed: boolean) {
    setBusy(true);
    setError(null);
    try {
      if (gesture.what === "publish") {
        const named = ticket ? { source_version: gesture.version } : { version: gesture.version };
        await assistantsApi.publishArtifact(id!, { ...named, confirm_restricted: confirmed });
      } else {
        const body = { ...gesture.body, confirm_restricted: confirmed };
        if (ticket?.item) await assistantsApi.shareOutput(ticket.item, ticket.output, body);
        else await assistantsApi.shareArtifact(id!, body);
      }
      setAsked(null);
      if (gesture.what === "share") setSubject("");
      await changed();
    } catch (cause) {
      const refused = cause instanceof ApiError ? (cause.problem as Partial<ArtifactSharingRefused>) : null;
      if (refused?.code === "restricted_confirmation_required") {
        setAsked({ gesture, version: refused.version ?? read, sources: refused.restricted_sources ?? [] });
      } else {
        setAsked(null);
        setError(refusalOf(cause, t));
        // What was refused may say that the artifact changed under the dialog (published elsewhere, unshared).
        void changed();
      }
    } finally {
      setBusy(false);
    }
  }

  /** Sharing keeps the artifact and moves what its head says: every read of it is asked again. */
  const changed = () =>
    Promise.all([
      ...(id === null ? [] : [client.invalidateQueries({ queryKey: artifactGrantsKey(id) }), client.invalidateQueries({ queryKey: artifactHeadKey(id) })]),
      ...(ticket?.item ? [client.invalidateQueries({ queryKey: artifactSharesKey(ticket.item) })] : []),
      client.invalidateQueries({ queryKey: MY_ARTIFACTS_KEY }),
    ]);

  async function remove(grant: ArtifactGrant) {
    setBusy(true);
    setError(null);
    try {
      await assistantsApi.unshareArtifact(id!, grant.id);
      await changed();
    } catch (cause) {
      setError(refusalOf(cause, t));
    } finally {
      setBusy(false);
    }
  }

  function share(event: FormEvent) {
    event.preventDefault();
    const named = subject.trim();
    if (kind !== "org" && !named) return;
    const body: ArtifactGrantCreate = { subject_type: kind };
    if (kind !== "org") body.subject = named;
    // Always named: the first share publishes the version in view, a later one adds a reader of the published
    // one, and a confirmation is of one version, never of "whichever is published by then".
    body.version = read;
    // Always said: sharing with someone who already reads it, under the other role, changes their role.
    body.role = role;
    void run({ what: "share", body }, false);
  }

  /** Makes a subject who reads it an editor, or a viewer again: the same share, under the other role. */
  function changeRole(grant: ArtifactGrant, next: Role) {
    const body: ArtifactGrantCreate = { subject_type: grant.subject_type, version: read, role: next };
    if (grant.subject_type !== "org") body.subject = grant.subject;
    void run({ what: "share", body }, false);
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      data-testid="share-dialog"
      onClose={onClose}
      onCancel={onClose}
      className="raised mx-auto mt-[5dvh] mb-auto max-h-[90dvh] w-[min(40rem,calc(100vw-2rem))] overflow-y-auto rounded-md border border-line p-0 text-ink shadow-lg backdrop:bg-black/40"
    >
      <div className="space-y-4 p-5 text-sm">
        <div className="flex items-start justify-between gap-4">
          <h2 id={titleId} className="min-w-0 text-base font-semibold break-words text-ink">
            {t("shell.artifacts.share.title", { name })}
          </h2>
          <button type="button" onClick={onClose} disabled={busy} className={buttonClasses("ghost", "sm")}>
            {t("common.close")}
          </button>
        </div>
        {grants.error ? (
          <ErrorNote>{t("shell.artifacts.share.failed", { reason: grants.error.message })}</ErrorNote>
        ) : id !== null && !grants.data ? (
          <Empty>{t("ask.artifactLoading")}</Empty>
        ) : (
          <>
            <div className="space-y-1">
              <p data-testid="share-reads" className="font-medium">
                {published === null
                  ? t("shell.artifacts.share.willRead", { n: read })
                  : grants.data?.published_at
                    ? t("shell.artifacts.share.readSince", { n: read, date: shortDate(grants.data.published_at) })
                    : t("shell.artifacts.share.read", { n: read })}
              </p>
              <p className="text-ink-muted">{t(ticket ? "shell.artifacts.share.ticket.fact" : "shell.artifacts.share.fact")}</p>
            </div>
            {ticket?.suspended && published !== null && (
              <div role="status" data-testid="share-suspended" className="flex flex-wrap items-center gap-3 rounded border border-waiting-line bg-waiting-soft p-3">
                <p className="min-w-0 flex-1 basis-56">{t("shell.artifacts.share.ticket.suspended", { n: published })}</p>
                <Button size="sm" disabled={busy || asked !== null || forbidden !== null} onClick={() => void run({ what: "publish", version: published }, false)}>
                  {t("shell.artifacts.share.ticket.confirm", { n: published })}
                </Button>
              </div>
            )}
            {behind && (
              <div data-testid="share-publish" className="space-y-3 rounded border border-line bg-surface-muted p-3">
                <div className="flex flex-wrap items-center gap-3">
                  <p className="min-w-0 flex-1 basis-56">
                    {t(ticket && ticket.latest === version ? "shell.artifacts.share.ticket.behind" : "shell.artifacts.share.behind", { published, n: version })}
                  </p>
                  <Button size="sm" disabled={busy || asked !== null || (!ticket && !next.data) || unpublishable !== null} onClick={() => void run({ what: "publish", version }, false)}>
                    {t("shell.artifacts.share.publish", { n: version })}
                  </Button>
                </div>
                {next.error ? (
                  <ErrorNote>{t("ask.artifactUnavailable", { reason: next.error.message })}</ErrorNote>
                ) : (
                  next.data && <MadeFrom title={t("shell.artifacts.from.titleOf", { n: version })} provenance={next.data.provenance} restricted={next.data.restricted === true} />
                )}
                {unpublishable === "shell.artifacts.share.refused.restricted_not_shared" && (
                  <p role="note" className="text-xs text-ink-muted">
                    {t(unpublishable, { n: version })}
                  </p>
                )}
              </div>
            )}
            {ticket ? null : revision.error ? (
              <ErrorNote>{t("ask.artifactUnavailable", { reason: revision.error.message })}</ErrorNote>
            ) : revision.data ? (
              <MadeFrom provenance={revision.data.provenance} restricted={revision.data.restricted === true} />
            ) : (
              <Empty>{t("ask.artifactLoading")}</Empty>
            )}
            <section aria-label={t("shell.artifacts.share.who")} className="space-y-2">
              <h3 className={LEGENDE}>{t("shell.artifacts.share.who")}</h3>
              {held.length === 0 ? (
                <p className="text-xs text-ink-muted" data-testid="share-nobody">
                  {t("shell.artifacts.share.nobody")}
                </p>
              ) : (
                <ul className="divide-y divide-line" data-testid="share-grants">
                  {held.map((grant) => (
                    <li key={grant.id} className="flex flex-wrap items-center gap-2 py-2">
                      <span className="min-w-0 flex-1 break-words">
                        <span className="font-medium" data-verbatim>
                          {grant.display}
                        </span>{" "}
                        <span className="text-xs text-ink-muted">{t(`shell.artifacts.share.subject.${grant.subject_type}`)}</span>
                      </span>
                      {ticket ? (
                        <span className="text-xs text-ink-muted" data-testid="share-role">
                          {t(`shell.artifacts.share.role.${grant.role ?? "viewer"}`)}
                        </span>
                      ) : (
                        <Select
                          aria-label={t("shell.artifacts.share.role.of", { name: grant.display })}
                          value={grant.role ?? "viewer"}
                          disabled={busy || forbidden !== null}
                          onChange={(event) => {
                            const next = ROLES.find((each) => each === event.target.value);
                            if (next && next !== grant.role) changeRole(grant, next);
                          }}
                          className="w-28"
                        >
                          {ROLES.map((each) => (
                            <option key={each} value={each}>
                              {t(`shell.artifacts.share.role.${each}`)}
                            </option>
                          ))}
                        </Select>
                      )}
                      <button
                        type="button"
                        className={buttonClasses("danger", "sm")}
                        disabled={busy}
                        aria-label={t("partsA.knowledgeAccess.removeNamed", { name: grant.display })}
                        onClick={() => void remove(grant)}
                      >
                        {t("partsA.knowledgeAccess.remove")}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            {asked ? (
              <div role="group" aria-label={t("shell.artifacts.share.confirm.title", { n: asked.version })} data-testid="share-confirm" className="space-y-2 rounded border border-waiting-line bg-waiting-soft p-3">
                <p className="font-medium">{t("shell.artifacts.share.confirm.title", { n: asked.version })}</p>
                {asked.sources.length > 0 ? (
                  <>
                    <p>{t(ticket ? "shell.artifacts.share.ticket.sources" : "shell.artifacts.share.confirm.sources")}</p>
                    <ul className="list-disc pl-5" data-verbatim>
                      {asked.sources.map((label, index) => (
                        <li key={index}>{label}</li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p>{t(ticket ? "shell.artifacts.share.ticket.noSource" : "shell.artifacts.share.confirm.noSource")}</p>
                )}
                <p>{t("shell.artifacts.share.confirm.fact")}</p>
                <div className="flex flex-wrap justify-end gap-2 pt-1">
                  <Button size="sm" disabled={busy} onClick={() => setAsked(null)}>
                    {t("partsA.common.cancel")}
                  </Button>
                  <Button size="sm" tone="danger" disabled={busy} onClick={() => void run(asked.gesture, true)}>
                    {t(asked.gesture.what === "publish" ? "shell.artifacts.share.confirm.publish" : "shell.artifacts.share.confirm.share")}
                  </Button>
                </div>
              </div>
            ) : (
              // The list of the subject's field hangs below it, in a dialog that scrolls: room is made for it while it is
              // open, and it is brought into view. The dialog is held by its top, so nothing moves under the pointer.
              <form
                ref={listInView}
                className="flex flex-wrap items-end gap-2 has-[[role=combobox][aria-expanded=true]]:pb-64"
                onSubmit={share}
                data-testid="share-form"
              >
                <Select
                  aria-label={t("shell.artifacts.share.with")}
                  value={kind}
                  disabled={forbidden !== null}
                  onChange={(event) => {
                    setKind(KINDS.find((each) => each === event.target.value) ?? "user");
                    setSubject("");
                  }}
                  className="w-36"
                >
                  {KINDS.map((each) => (
                    <option key={each} value={each}>
                      {t(each === "org" ? "shell.artifacts.share.kindOrg" : `partsA.knowledgeAccess.kind.${each}`)}
                    </option>
                  ))}
                </Select>
                {/* Where nothing may be shared nobody is looked for: no field, and nothing asked of the server. */}
                {forbidden === null && <SubjectField kind={kind} org={org} value={subject} onChange={setSubject} />}
                <Select
                  aria-label={t("shell.artifacts.share.role.label")}
                  value={role}
                  disabled={forbidden !== null}
                  onChange={(event) => setRole(ROLES.find((each) => each === event.target.value) ?? "viewer")}
                  className="w-28"
                >
                  {ROLES.map((each) => (
                    <option key={each} value={each}>
                      {t(`shell.artifacts.share.role.${each}`)}
                    </option>
                  ))}
                </Select>
                <Button size="sm" tone="primary" type="submit" disabled={busy || (!ticket && !revision.data) || forbidden !== null || (kind !== "org" && !subject.trim())}>
                  {t("shell.artifacts.share.action")}
                </Button>
              </form>
            )}
            {role === "editor" && forbidden === null && !asked && (
              <p role="note" data-testid="share-editor" className="text-xs text-ink-muted">
                {t("shell.artifacts.share.role.editorNote")}
              </p>
            )}
            {forbidden && (
              <p role="note" data-testid="share-forbidden" className="text-xs text-ink-muted">
                {t(forbidden, { n: read })}
              </p>
            )}
            {error && <ErrorNote>{error}</ErrorNote>}
          </>
        )}
      </div>
    </dialog>
  );
}

/** Brings the form into view with the room its open list takes, after each press and each letter in it. */
function listInView(form: HTMLFormElement | null) {
  if (!form) return;
  const reveal = () => requestAnimationFrame(() => form.scrollIntoView?.({ block: "nearest" }));
  form.addEventListener("click", reveal);
  form.addEventListener("input", reveal);
  return () => {
    form.removeEventListener("click", reveal);
    form.removeEventListener("input", reveal);
  };
}

/** Who the artifact is shared with, by the one picker of that kind; nothing to choose for the whole organisation. */
function SubjectField({ kind, org, value, onChange }: { kind: Kind; org: string; value: string; onChange: (subject: string) => void }) {
  const { t } = useMessages();
  if (kind === "org") return <span className="self-center text-xs text-ink-muted">{t("shell.artifacts.share.everyMember")}</span>;
  const field = { org, value, onChange, "aria-label": t(FIELDS[kind].label), placeholder: t(FIELDS[kind].empty), className: "w-64" };
  if (kind === "user") return <MemberPicker {...field} by="user_id" />;
  if (kind === "project") return <ProjectPicker {...field} />;
  return <GroupPicker {...field} />;
}
