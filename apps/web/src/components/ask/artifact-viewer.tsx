// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Artifact } from "@tranibor/contracts/schemas";
import { Bookmark, BookmarkCheck, Download, Share2 } from "lucide-react";
import { useId, useState, type CSSProperties, type ReactNode } from "react";
import { ExportLinks } from "@/components/export-links";
import { FileViewer, useObjectUrl, type Shown } from "@/components/file-viewer";
import { PageFrame } from "@/components/page-frame";
import { copiedOutputOf, CopiedFrom, sharedStateOf } from "@/components/person-artifacts/copied-from";
import { MadeFrom } from "@/components/person-artifacts/made-from";
import { ShareDialog } from "@/components/person-artifacts/share-dialog";
import { Badge, Empty, ErrorNote, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { assistantsApi, isShared, type ArtifactHead, type ArtifactHeadDetail, type ExportFormat, type MessageArtifact } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { isPage, PAGE_EXTENSION } from "@/lib/pages";
import { formatOf, formatsOf, shownOf, titleOf, typeOf } from "./artifact-cards";
import { artifactGrantsKey, artifactHeadKey, artifactKey, MY_ARTIFACTS_KEY } from "./artifact-keys";
import { RenderFindings } from "./render-findings";

export { artifactKey, MY_ARTIFACTS_KEY } from "./artifact-keys";

/** The viewers scroll on their own in a ticket; here whatever holds the viewer is the scroller. */
const UNBOUNDED = { "--viewer-height": "none" } as CSSProperties;

type Tab = "preview" | "source";

/** What the viewer needs to know of an artifact before the server answers: an answer's card or a row of a list. */
export type ViewedArtifact = Pick<MessageArtifact, "id" | "name" | "title" | "layout"> & {
  /** The type of its latest revision, when the caller knows it: anything but Markdown is a file, served as it is. */
  type?: string | null;
};

/** The gestures every row of the viewer offers: a small bordered button, pressed or not. */
const GESTURE = "inline-flex h-7 shrink-0 items-center gap-1.5 rounded border px-2.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-40 pointer-coarse:min-h-11";
const AT_REST = "border-line-strong bg-raised text-ink hover:bg-surface-muted";

/**
 * One version of an artifact, read (S95-03, ADR 0295 §4): its export in the viewers a ticket uses, its Markdown
 * source in a second tab, its downloads and whether it is restricted. A page or a diagram runs in its frame where
 * the export would be (S95-15). Its owner's viewer and a reader's page
 * (S95-07) both show a version with it: `lead` is what stands first in its head (the owner chooses a version, a
 * reader is told the one they read) and `children` what the caller may do with the artifact, a reader nothing.
 */
export function ArtifactVersionView({
  artifact,
  version,
  revision,
  org,
  fromShown = false,
  own = false,
  failed,
  lead,
  children,
}: {
  artifact: ViewedArtifact;
  /** The version in view. */
  version: number;
  /** What the server said of that version, once it answered. */
  revision: Pick<Artifact, "type" | "kind" | "media_type" | "restricted" | "provenance" | "checks"> | undefined;
  /** The organisation the artifact belongs to, when the caller knows it. */
  org?: string;
  /** The caller already shows what the version was made from. */
  fromShown?: boolean;
  /** The viewer is its owner: their own file does not keep the page from them (ADR 0374). */
  own?: boolean;
  /** The artifact itself could not be read. */
  failed?: Error | null;
  lead: ReactNode;
  children?: ReactNode;
}) {
  const { t } = useMessages();
  const [tab, setTab] = useState<Tab>("preview");
  const name = titleOf(artifact);
  // Ask writes Markdown, and an Office file is its export; a revision that is a file is served as it was written.
  const type = revision?.type ?? artifact.type ?? typeOf(artifact);
  const markdown = type === "markdown";
  const page = isPage(type) ? type : null;
  // An earlier version may be Markdown under an artifact that is a page today: it is read as a document.
  const laidOut = markdown && typeOf(artifact) !== "markdown" ? { ...artifact, layout: "document" as const } : artifact;
  const format: ExportFormat = tab === "source" ? "md" : formatOf(laidOut);
  const content = useQuery({
    queryKey: markdown ? ["artifact-export", artifact.id, version, format] : ["artifact-content", artifact.id, version],
    queryFn: () => (markdown ? assistantsApi.artifactExport(artifact.id, version, format) : assistantsApi.artifactContent(artifact.id, version)),
    // A version never changes: another content is another version.
    staleTime: Infinity,
    retry: false,
    enabled: page === null,
  });
  const url = useObjectUrl(content.data);
  // Said of the version in view, by the server (S95-05, ADR 0295 §10): an earlier version may not be.
  const restricted = revision?.restricted === true;
  const tabs: readonly Tab[] = ["preview", "source"];
  const file: Shown = markdown
    ? shownOf(laidOut, format, content.data?.type)
    : { name, type: revision?.type ?? "file", kind: revision?.kind ?? "file", media_type: revision?.media_type ?? content.data?.type ?? "" };
  const source = page && <PageSource id={artifact.id} version={version} name={name} />;
  const shown =
    page && !failed ? (
      tab === "source" ? (
        source
      ) : !revision ? (
        <Empty>{t("ask.artifactLoading")}</Empty>
      ) : (
        <PageFrame
          key={`${artifact.id}@${version}`}
          type={page}
          name={name}
          by={t("pages.by.assistant")}
          from={fromShown ? null : <MadeFrom provenance={revision.provenance} restricted={restricted} />}
          org={org}
          revision={{ ...revision, own }}
          pageKey={[artifact.id, version]}
          ask={() => assistantsApi.openArtifactPage(artifact.id, version)}
          source={source}
          head={artifact.id}
        />
      )
    ) : failed || content.error ? (
      <ErrorNote>{t("ask.artifactUnavailable", { reason: ((failed ?? content.error) as Error).message })}</ErrorNote>
    ) : !content.data ? (
      <Empty>{t("ask.artifactLoading")}</Empty>
    ) : (
      <FileViewer key={`${artifact.id}@${version}.${markdown ? format : file.type}`} file={file} blob={content.data} url={url} />
    );
  return (
    <div className="space-y-3 p-4" data-artifact-preview={artifact.id} style={UNBOUNDED}>
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        {lead}
        {restricted && (
          <Badge tone="warn" title={t("ask.artifactRestrictedWhy")}>
            {t("ask.artifactRestricted")}
          </Badge>
        )}
        {revision?.checks?.status !== "failed" && <RenderFindings checks={revision?.checks} />}
        {markdown ? (
          <ExportLinks
            className="ml-auto"
            name={name}
            formats={formatsOf(laidOut)}
            href={(f) => assistantsApi.artifactExportUrl(artifact.id, version, f)}
            label={(f) => t("ask.artifactDownload", { name, format: f.toUpperCase() })}
          />
        ) : (
          <span className="ml-auto inline-flex flex-wrap items-center gap-x-3 gap-y-1">
            <Download size={14} aria-hidden />
            <a
              href={page ? assistantsApi.artifactExportUrl(artifact.id, version, "md") : assistantsApi.artifactContentUrl(artifact.id, version)}
              download={page ? `${name}.${PAGE_EXTENSION[page]}` : true}
              className="text-primary-text"
            >
              {t("ask.artifactDownloadFile", { name })}
            </a>
          </span>
        )}
      </div>
      {revision?.checks?.status === "failed" && <RenderFindings checks={revision.checks} />}
      {children}
      {markdown || page ? (
        <>
          <div role="tablist" aria-label={t("ask.artifactTabs")} className="flex gap-1 border-b border-line">
            {tabs.map((each) => (
              <button
                key={each}
                type="button"
                role="tab"
                id={`artifact-tab-${each}`}
                aria-selected={each === tab}
                aria-controls="artifact-tabpanel"
                onClick={() => setTab(each)}
                className={"inline-flex min-h-9 items-center px-3 text-xs " + (each === tab ? "border-b-2 border-primary text-ink" : "text-ink-muted hover:text-ink")}
              >
                {t(`ask.artifactTab.${each}`)}
              </button>
            ))}
          </div>
          <div role="tabpanel" id="artifact-tabpanel" aria-labelledby={`artifact-tab-${tab}`}>
            {shown}
          </div>
        </>
      ) : (
        shown
      )}
    </div>
  );
}

/** The source of a page or a diagram, as text: what is shown of one that does not run, and its second tab. */
function PageSource({ id, version, name }: { id: string; version: number; name: string }) {
  const { t } = useMessages();
  const content = useQuery({
    queryKey: ["artifact-content", id, version],
    queryFn: () => assistantsApi.artifactContent(id, version),
    staleTime: Infinity,
    retry: false,
  });
  if (content.error) return <ErrorNote>{t("ask.artifactUnavailable", { reason: content.error.message })}</ErrorNote>;
  if (!content.data) return <Empty>{t("ask.artifactLoading")}</Empty>;
  return <FileViewer file={{ name, type: "text", kind: "file", media_type: "text/plain" }} blob={content.data} url={null} />;
}

/**
 * An artifact a person holds, read by its owner (S95-03 and S95-04, ADR 0295 §4 and §6): the versions the SERVER
 * numbered (`GET /artifacts/{id}`), the one in view, whether the person keeps it and who else reads it (S95-07).
 * It is the content of the panel beside a discussion and of the artifact's own page: one viewer, wherever its owner reads it.
 */
export function ArtifactViewer({
  artifact,
  version,
  latest,
  onSelect,
}: {
  artifact: ViewedArtifact;
  /** The version in view. */
  version: number;
  /** The newest version the caller knows: when it moves, the versions are read again. */
  latest: number;
  onSelect: (next: { id: string; version: number }) => void;
}) {
  const { t } = useMessages();
  const read = useQuery({
    queryKey: artifactKey(artifact.id, latest),
    queryFn: () => assistantsApi.artifact(artifact.id),
    retry: false,
  });
  // The viewer is its owner's: a reader is shown the artifact's page, never this.
  const head = read.data && !isShared(read.data) ? read.data : undefined;
  const revision = head?.versions.items.find((v) => v.version === version);
  // Newest first, as the server lists them; until it answers, the version in view is the one known.
  const versions = head?.versions.items.map((v) => v.version) ?? [version];
  return (
    <ArtifactVersionView
      own
      artifact={artifact}
      version={version}
      revision={revision}
      org={head?.org}
      failed={read.error}
      lead={
        <Select
          aria-label={t("ask.artifactVersion")}
          value={String(version)}
          onChange={(event) => onSelect({ id: artifact.id, version: Number(event.target.value) })}
          className="w-auto"
        >
          {versions.map((n) => (
            <option key={n} value={n}>
              {t(n === versions[0] && head ? "ask.artifactVersionLatest" : "ask.artifactVersionN", { n })}
            </option>
          ))}
        </Select>
      }
    >
      {head?.source && <CopiedFrom source={head.source} />}
      <KeepToggle id={artifact.id} latest={latest} head={head} />
      <ShareGesture id={artifact.id} name={titleOf(artifact)} version={version} head={head} />
    </ArtifactVersionView>
  );
}

/** Whether a task subscription writes the artifact (ADR 0335): its `origin` is `task:<subscription>`. */
export function isWrittenByATask(head: Pick<ArtifactHead, "origin"> | undefined): boolean {
  return head?.origin?.startsWith("task:") === true;
}

/**
 * Whether the person keeps the artifact (S95-04, ADR 0295 §6), and the gesture that changes it: kept, it stays
 * after its discussion is erased. The server answers before the state shown moves. Stopping to keep an artifact
 * whose discussion is gone is refused (409 `discussion_gone`): it would belong to nothing, so the person is told to
 * erase it. So is stopping to keep one that others read (409 `shared`): the toggle is not offered then, and says what to do first.
 */
function KeepToggle({ id, latest, head }: { id: string; latest: number; head: ArtifactHeadDetail | undefined }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const hint = useId();
  const kept = head?.kept === true;
  // Others read it: the server keeps it for them and refuses to stop (409 `shared`), so the gesture is not offered.
  // A copy of a ticket's output belongs to no discussion: it is kept until its owner erases it (409 `from_a_work_item`).
  const copied = kept && head?.source != null;
  // Nor does what a task writes (ADR 0335): kept until its owner erases it (409 `from_a_task`).
  const tasks = kept && isWrittenByATask(head);
  const held = kept && (head?.shared === true || copied || tasks);
  const change = useMutation({
    mutationFn: (keep: boolean): Promise<ArtifactHead> => (keep ? assistantsApi.keepArtifact(id) : assistantsApi.unkeepArtifact(id)),
    onSuccess: (now) => {
      // The answer is the head: what it says of the keeping joins the versions already read.
      client.setQueryData<ArtifactHeadDetail>(artifactKey(id, latest), (before) => (before ? { ...before, kept: now.kept, kept_at: now.kept_at } : before));
      return client.invalidateQueries({ queryKey: MY_ARTIFACTS_KEY });
    },
  });
  const refused = change.error instanceof ApiError ? change.error.problem.code : undefined;
  const Icon = kept ? BookmarkCheck : Bookmark;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-muted">
        <button
          type="button"
          aria-pressed={kept}
          aria-describedby={hint}
          disabled={!head || held || change.isPending}
          onClick={() => change.mutate(!kept)}
          className={cn(GESTURE, kept ? "border-primary-line bg-primary-subtle text-primary-text" : AT_REST)}
        >
          <Icon size={14} aria-hidden />
          {t("ask.artifactKeep")}
        </button>
        <span id={hint} className="min-w-0 flex-1">
          {t(copied ? "ask.artifactKeptTicket" : tasks ? "ask.artifactKeptTask" : held ? "ask.artifactKeptShared" : kept ? "ask.artifactKeptHint" : "ask.artifactKeepHint")}
        </span>
      </div>
      {change.error && (
        <ErrorNote>
          {refused === "shared"
            ? t("ask.artifactUnkeepShared")
            : refused === "discussion_gone"
              ? t("ask.artifactUnkeepRefused")
              : t("ask.artifactKeepFailed", { reason: change.error.message })}
        </ErrorNote>
      )}
    </div>
  );
}

/**
 * Who else reads the artifact (S95-07, ADR 0295 §7 to §9), in one line, and the dialog that changes it: nobody, or
 * the readers of its published version, which may not be the one in view. Where the organisation THE ARTIFACT belongs
 * to (the head's `org`, not the one in view) lets nothing be shared, the button says so instead of failing after a
 * click.
 */
function ShareGesture({ id, name, version, head }: { id: string; name: string; version: number; head: ArtifactHeadDetail | undefined }) {
  const { t } = useMessages();
  const { orgs, moreOrgs } = useSession();
  const slug = head?.org;
  const known = orgs?.find((each) => each.slug === slug);
  // A person with many organisations: the session holds its first page, and the artifact's may be on another.
  const other = useQuery({
    queryKey: ["orgs", "slug", slug],
    queryFn: async () => (await api.orgs({ slug: slug! })).items.find((each) => each.slug === slug) ?? null,
    enabled: slug !== undefined && known === undefined && moreOrgs === true,
    retry: false,
  });
  const organisation = known ?? other.data;
  const hint = useId();
  const [open, setOpen] = useState(false);
  const shared = head?.shared === true;
  const published = head?.published_version ?? null;
  // A copy of a ticket's output: what is shared, and what may be published, is said in the ticket's versions.
  const ticket = head?.source ? copiedOutputOf(head.source) : undefined;
  // What is shared already stays reachable: its owner may still remove who reads it.
  const off = !shared && organisation?.artifacts_sharing === "off";
  // Its readers read an earlier version than the latest, which is in view (a task wrote it, ADR 0335): one click
  // publishes it. A restricted one opens the dialog, which asks the confirmation that names it (ADR 0295 §10).
  const latest = head?.version ?? null;
  const behind = shared && !ticket && published !== null && latest !== null && version === latest && published < latest;
  const client = useQueryClient();
  const publish = useMutation({
    mutationFn: () => assistantsApi.publishArtifact(id, { version, confirm_restricted: false }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: artifactHeadKey(id) }),
        client.invalidateQueries({ queryKey: artifactGrantsKey(id) }),
        client.invalidateQueries({ queryKey: MY_ARTIFACTS_KEY }),
      ]),
    onError: (cause) => {
      if (cause instanceof ApiError && cause.problem.code === "restricted_confirmation_required") setOpen(true);
    },
  });
  const refused = publish.error instanceof ApiError && publish.error.problem.code === "restricted_confirmation_required" ? null : publish.error;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-muted">
      <button type="button" aria-describedby={hint} disabled={!head || off} onClick={() => setOpen(true)} className={cn(GESTURE, AT_REST)}>
        <Share2 size={14} aria-hidden />
        {t("ask.artifactShare")}
      </button>
      <span id={hint} className="min-w-0 flex-1" data-testid="artifact-shared-state">
        {off
          ? t("ask.artifactShareOff")
          : !shared || published === null
            ? t("ask.artifactShareHint")
            : ticket
              ? sharedStateOf(ticket, t)
              : published === version
              ? t("ask.artifactSharedThis")
              : t("ask.artifactSharedOther", { n: published })}
      </span>
      {behind && (
        <button type="button" data-testid="artifact-publish-latest" disabled={publish.isPending} onClick={() => publish.mutate()} className={cn(GESTURE, AT_REST)}>
          {t("ask.artifactPublishLatest", { n: version })}
        </button>
      )}
      {refused && <ErrorNote>{t("ask.artifactPublishFailed", { reason: refused.message })}</ErrorNote>}
      {open && head && <ShareDialog id={id} org={head.org} name={name} version={ticket ? (ticket.latest ?? ticket.published ?? version) : version} ticket={ticket} onClose={() => setOpen(false)} />}
    </div>
  );
}
