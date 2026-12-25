// SPDX-License-Identifier: Apache-2.0
/**
 * The demo of sharing an artifact (S95-07, ADR 0295 §7 to §10): the grants of the demo person's artifacts, the
 * version their readers read, the refusals the API answers with their codes, and one artifact a colleague shared
 * with the demo person, in the reader's view. It answers what the API answers, on the demo's data.
 *
 * Sharing an output of a ticket (S95-11, ADR 0295 §14) makes a copy the demo person holds, which is then shared as
 * any of their artifacts: the route of the ticket, publishing one of the ticket's versions, and what the ticket's
 * list of artifacts says of the person's own shares.
 */
import type { ArtifactGrant, ArtifactGrantCreate, ArtifactPublish, ArtifactTicketSource, MyArtifactShare, SharedArtifactDetail } from "@tranibor/contracts/api";
import type { Artifact } from "@tranibor/contracts/schemas";
import { ApiError, type Problem } from "@/lib/api";

type Sharing = "all" | "not_restricted" | "off";

/** What the demo holds of one of the person's artifacts, as far as sharing reads and changes it. */
export type HeldArtifact = {
  id: string;
  version: number;
  kept: boolean;
  kept_at: string | null;
  shared: boolean;
  published_version: number | null;
  published_at: string | null;
  versions: { items: Artifact[] };
  /** The ticket's output it is a copy of, whose version each of its own copies. */
  source?: ArtifactTicketSource | null;
};

/** What sharing asks of the rest of the demo: the organisation, its setting, who may be named. */
export type Around = {
  sharing: () => Sharing;
  org: { slug: string; name: string };
  /** The demo person, who an artifact is not shared with: they already read it. */
  me: string;
  members: readonly { user_id?: string | null; email?: string | null }[];
  projects: readonly { slug: string; name?: string | null; status?: string | null }[];
  now: () => string;
  /** The versions of one output of a ticket, the latest first; empty for an output the ticket does not have. */
  outputs: (item: string, output: string) => readonly Artifact[];
  /** Takes in a copy of a ticket's output, as one more artifact the demo person holds. */
  hold: (item: string, revision: Artifact) => HeldArtifact;
};

const GUIDE_SOURCE =
  "# Onboarding guide\n\n## Your first week\n\n- Meet your team and your onboarding buddy.\n- Read the engineering handbook.\n\n## Your first month\n\nShip one change to production, with a review.\n";

/** The one artifact shared with the demo person: its third version, written by a colleague's discussion. */
export const SHARED_GUIDE: SharedArtifactDetail = {
  id: "a-onboarding-guide",
  access: "reader",
  title: "Onboarding guide",
  layout: "document",
  owner: { id: "u2", display_name: "Lea Martin" },
  published_version: 3,
  published_at: "2026-12-10T09:30:00Z",
  type: "markdown",
  media_type: "text/markdown",
  size: GUIDE_SOURCE.length,
  restricted: false,
  revision: {
    name: "onboarding-guide",
    type: "markdown",
    kind: "markdown",
    media_type: "text/markdown",
    version: 3,
    digest: `sha256:${"3a".repeat(32)}`,
    size: GUIDE_SOURCE.length,
    produced_by: { run_id: "assistant", stage: null, attempt: null, agent: null, agent_version: null },
    storage_url: null,
    created_at: "2026-12-10T09:20:00Z",
    restricted: false,
    provenance: {
      sources: [
        { kind: "knowledge", ref: { base: "engineering-handbook", document: "d-onboarding", version: "4" }, label: "Engineering handbook", restricted: false },
        { kind: "connector", ref: { connector: "hris", operation: "list_new_joiners" }, label: "hris · list_new_joiners", restricted: false },
        { kind: "file", ref: { file: "f-first-week" }, label: "first-week-checklist.docx", restricted: false },
      ],
      truncated: false,
      tainted: true,
    },
  },
};
/** The Markdown of what is shared with the demo person, by artifact and version. */
export const SHARED_SOURCE: Record<string, Record<number, string>> = { [SHARED_GUIDE.id]: { 3: GUIDE_SOURCE } };

const grants = new Map<string, ArtifactGrant[]>();
let serial = 0;

const refuse = (status: number, title: string, detail: string, more: Record<string, unknown>): never => {
  throw new ApiError(status, { title, detail, ...more } as Problem);
};
/** A listing's row: the thing without what only its own page gives. */
const without = (thing: object, key: string) => Object.fromEntries(Object.entries(thing).filter(([name]) => name !== key));
const missing = (id: string): never => refuse(404, "Not Found", `Artifact ${id} not found`, {});

/** What the organisation lets be shared: the first of the API's refusals. The version, for what is asked next. */
function allowed(around: Around, artifact: HeldArtifact, version: number): Artifact {
  const revision = artifact.versions.items.find((each) => each.version === version) ?? missing(artifact.id);
  const setting = around.sharing();
  if (setting === "off") refuse(403, "Forbidden", "your organisation does not let its members share artifacts", { code: "sharing_off" });
  if (revision.restricted && setting === "not_restricted") {
    refuse(403, "Forbidden", `version ${version} was written after a restricted read`, { code: "restricted_not_shared", version });
  }
  return revision;
}

/** The second confirmation of a restricted version, asked last: a person confirms a share that then happens. */
function confirmed(revision: Artifact, confirm: boolean): void {
  if (!revision.restricted || confirm) return;
  const { version } = revision;
  const restricted_sources = (revision.provenance?.sources ?? []).filter((source) => source.restricted).map((source) => source.label);
  refuse(409, "State conflict", `version ${version} was written after a restricted read`, { code: "restricted_confirmation_required", version, restricted_sources });
}

/** The subject as the API stores it and the name a person reads for it; 422 for what does not exist, in the same words. */
function subjectOf(around: Around, body: ArtifactGrantCreate): Pick<ArtifactGrant, "subject_type" | "subject" | "display"> {
  const named = (body.subject ?? "").trim();
  const unknown = (): never => refuse(422, "Unprocessable Entity", `unknown ${body.subject_type} in ${around.org.slug}: ${named}`, { code: "unknown_subject" });
  if (body.subject_type === "org") return { subject_type: "org", subject: around.org.slug, display: around.org.name };
  if (!named) return refuse(422, "Unprocessable Entity", `a \`${body.subject_type}\` grant names its subject`, {});
  if (body.subject_type === "user") {
    const member = around.members.find((each) => each.user_id === named || (each.email ?? "").toLowerCase() === named.toLowerCase());
    if (!member?.user_id) return unknown();
    if (member.user_id === around.me) return refuse(422, "Unprocessable Entity", "an artifact is not shared with its owner: you already read it", { code: "subject_is_owner" });
    return { subject_type: "user", subject: member.user_id, display: member.email ?? member.user_id };
  }
  if (body.subject_type === "project") {
    const project = around.projects.find((each) => each.slug === named && each.status !== "archived") ?? unknown();
    return { subject_type: "project", subject: project.slug, display: project.name ?? project.slug };
  }
  // One spelling: a group named with this organisation's prefix is stored under its bare name; another's is unknown.
  const [prefix, org, ...group] = named.split(":");
  const bare = prefix === "tranibor" && org ? (org === around.org.slug && group.join(":")) || unknown() : named;
  return { subject_type: "group", subject: bare, display: bare };
}

function grantsOf(around: Around, artifact: HeldArtifact) {
  const held = grants.get(artifact.id) ?? [];
  return { sharing: around.sharing(), published_version: held.length ? artifact.published_version : null, published_at: held.length ? artifact.published_at : null, grants: held };
}

/** What a ticket's values and its diff are read on: the ticket. No copy is made of them. */
const NOT_COPIED: readonly string[] = ["level", "metric", "keyvalue", "diff"];
const copyOf = (held: readonly HeldArtifact[], item: string, output: string) => held.find((each) => each.source?.work_item_id === item && each.source.output === output);

/** A version of the ticket's output as one of the copy's own: the one it already copied, or one version more. */
function copied(around: Around, artifact: HeldArtifact, item: string, version: number): Artifact {
  const ticket = around.outputs(item, artifact.source!.output).find((each) => each.version === version) ?? missing(artifact.id);
  const same = artifact.versions.items.find((each) => each.digest === ticket.digest);
  if (same) return same;
  const revision: Artifact = { ...ticket, version: artifact.version + 1, produced_by: { run_id: `work-item:${item}` } };
  artifact.versions.items.unshift(revision);
  artifact.version = revision.version;
  return revision;
}
/** The ticket's version a version of the copy has the content of. */
const ticketVersion = (around: Around, artifact: HeldArtifact, version: number | null) => {
  const digest = artifact.versions.items.find((each) => each.version === version)?.digest;
  return around.outputs(artifact.source!.work_item_id ?? "", artifact.source!.output).find((each) => each.digest === digest)?.version ?? null;
};
/** Says on the copy what the ticket is at: its head, its readers' version, each in the ticket's numbers. */
function follow(around: Around, artifact: HeldArtifact): void {
  if (!artifact.source?.work_item_id) return;
  Object.assign(artifact.source, {
    latest_version: around.outputs(artifact.source.work_item_id, artifact.source.output)[0]?.version ?? null,
    version: ticketVersion(around, artifact, artifact.version),
    published_version: ticketVersion(around, artifact, artifact.published_version),
  });
}

/** The demo person's own shares of a ticket's outputs, as the ticket's list of artifacts says them. */
export function mySharesOf(held: readonly HeldArtifact[], item: string): MyArtifactShare[] {
  return held
    .filter((each) => each.shared && each.source?.work_item_id === item)
    .map((each) => ({ output: each.source!.output, artifact_id: each.id, published_version: each.source!.published_version, suspended: false }));
}

/** `POST /work-items/{id}/artifacts/{ref}/share`: the copy is made by the first share, and shared as any artifact. */
function shareOutput(item: string, ref: string, body: ArtifactGrantCreate, held: readonly HeldArtifact[], around: Around) {
  const [output = "", at] = ref.split("@");
  if (at && body.version != null && Number(at) !== body.version) refuse(422, "Unprocessable Entity", "`ref` and `version` name two versions", { code: "versions_disagree" });
  const versions = around.outputs(item, output);
  const asked = at ? Number(at) : (body.version ?? versions[0]?.version);
  const ticket = versions.find((each) => each.version === asked) ?? refuse(404, "Not Found", `Artifact ${ref} not found`, {});
  if (NOT_COPIED.includes(ticket.type)) refuse(422, "Unprocessable Entity", `a ${ticket.type} is read on its ticket`, { code: "type" });
  const before = copyOf(held, item, output);
  if (before?.shared && before.source?.published_version !== asked && (at || body.version != null)) {
    refuse(409, "State conflict", `version ${before.source?.published_version} is the one published`, { code: "already_published", published_version: before.source?.published_version });
  }
  // Refused before anything is copied: a share that is refused leaves no artifact behind.
  if (around.sharing() === "off") refuse(403, "Forbidden", "your organisation does not let its members share artifacts", { code: "sharing_off" });
  subjectOf(around, body);
  const artifact = before ?? around.hold(item, ticket);
  const own = before?.shared ? before.published_version : copied(around, artifact, item, ticket.version).version;
  const shared = artifactSharingApi("POST", `/artifacts/${artifact.id}/grants`, { ...body, version: own }, [artifact], around);
  follow(around, artifact);
  return { artifact: without(artifact, "versions"), grants: shared };
}

/**
 * The sharing routes of the demo: `undefined` for a path that is not one of them. `held` is the demo person's own
 * artifacts, which a share keeps and publishes; the artifact shared with them is read while the organisation lets
 * anything be shared, as the API reads its setting at every read.
 */
export function artifactSharingApi(method: string, bare: string, body: unknown, held: readonly HeldArtifact[], around: Around): unknown {
  const readable = around.sharing() !== "off";
  if (method === "GET" && bare === "/me/artifacts/shared") {
    return { items: readable ? [{ ...without(SHARED_GUIDE, "revision"), made_at: SHARED_GUIDE.revision.created_at }] : [], meta: { has_more: false, next_cursor: null } };
  }
  const fromTicket = /^\/work-items\/([^/]+)\/artifacts\/([^/]+)\/share$/.exec(bare);
  if (fromTicket && method === "POST") return shareOutput(decodeURIComponent(fromTicket[1]!), decodeURIComponent(fromTicket[2]!), body as ArtifactGrantCreate, held, around);
  const route = /^\/artifacts\/([^/]+)(?:\/(grants|publish|versions)(?:\/([^/]+))?)?$/.exec(bare);
  if (!route) return undefined;
  const [, id = "", what, last] = route;
  if (id === SHARED_GUIDE.id) {
    // A reader reads the published version and decides nothing: everything else is answered as if it did not exist.
    if (method !== "GET" || !readable) return missing(id);
    if (!what) return SHARED_GUIDE;
    if (what === "versions" && Number(last) === SHARED_GUIDE.published_version) return SHARED_GUIDE.revision;
    return missing(id);
  }
  const artifact = held.find((each) => each.id === id);
  if (!artifact) return missing(id);
  if (!what) return undefined;
  if (what === "versions") {
    if (method !== "GET") return undefined;
    return artifact.versions.items.find((each) => each.version === Number(last)) ?? missing(id);
  }
  const shared = grants.get(id) ?? [];
  if (what === "publish" && method === "POST") {
    const asked = body as ArtifactPublish;
    if (shared.length === 0) refuse(409, "State conflict", "this artifact is shared with nobody", { code: "not_shared" });
    if ((asked.version == null) === (asked.source_version == null)) refuse(422, "Unprocessable Entity", "name one of `version` and `source_version`", {});
    if (asked.source_version != null && !artifact.source) refuse(422, "Unprocessable Entity", "this artifact is not a copy of a ticket's output", { code: "not_from_a_work_item" });
    const version = asked.source_version != null ? copied(around, artifact, artifact.source!.work_item_id ?? "", asked.source_version).version : asked.version!;
    confirmed(allowed(around, artifact, version), asked.confirm_restricted === true);
    if (artifact.published_version !== version) Object.assign(artifact, { published_version: version, published_at: around.now() });
    follow(around, artifact);
    return without(artifact, "versions");
  }
  if (what !== "grants") return undefined;
  if (method === "GET" && !last) return grantsOf(around, artifact);
  if (method === "POST" && !last) {
    const asked = body as ArtifactGrantCreate;
    const first = shared.length === 0;
    // A confirmation is of one version: the API refuses one that names none.
    if (asked.confirm_restricted === true && asked.version == null) refuse(422, "Unprocessable Entity", "`confirm_restricted` names the version it confirms: send `version`", { code: "confirmation_names_no_version" });
    if (!first && asked.version != null && asked.version !== artifact.published_version) {
      refuse(409, "State conflict", `version ${artifact.published_version} is the one published`, { code: "already_published", published_version: artifact.published_version });
    }
    const version = first ? (asked.version ?? artifact.version) : (artifact.published_version ?? artifact.version);
    // Refused in the API's order: the setting, the subject, and last the confirmation.
    const revision = allowed(around, artifact, version);
    const subject = subjectOf(around, asked);
    confirmed(revision, asked.confirm_restricted === true);
    if (!shared.some((each) => each.subject_type === subject.subject_type && each.subject === subject.subject)) {
      if (shared.length >= 100) refuse(409, "State conflict", "this artifact is already shared with 100 subjects", { code: "too_many_grants" });
      serial += 1;
      grants.set(id, [...shared, { id: `g${serial}`, ...subject, role: "viewer", created_by: around.me, created_at: around.now() }]);
    }
    // The first share publishes a version and keeps the artifact.
    if (first) Object.assign(artifact, { published_version: version, published_at: around.now(), kept: true, kept_at: artifact.kept_at ?? around.now() });
    artifact.shared = true;
    return grantsOf(around, artifact);
  }
  if (method === "DELETE" && last) {
    const left = shared.filter((each) => each.id !== last);
    if (left.length === shared.length) return missing(id);
    grants.set(id, left);
    // The last grant removed: nobody reads it, and it stays kept.
    if (left.length === 0) Object.assign(artifact, { shared: false, published_version: null, published_at: null });
    follow(around, artifact);
    return null;
  }
  return undefined;
}
