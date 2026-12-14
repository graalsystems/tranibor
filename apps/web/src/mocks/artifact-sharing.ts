// SPDX-License-Identifier: Apache-2.0
/**
 * The demo of sharing an artifact (S95-07, ADR 0295 §7 to §10): the grants of the demo person's artifacts, the
 * version their readers read, the refusals the API answers with their codes, and one artifact a colleague shared
 * with the demo person, in the reader's view. It answers what the API answers, on the demo's data.
 */
import type { ArtifactGrant, ArtifactGrantCreate, ArtifactPublish, SharedArtifactDetail } from "@tranibor/contracts/api";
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

/**
 * The sharing routes of the demo: `undefined` for a path that is not one of them. `held` is the demo person's own
 * artifacts, which a share keeps and publishes; the artifact shared with them is read while the organisation lets
 * anything be shared, as the API reads its setting at every read.
 */
export function artifactSharingApi(method: string, bare: string, body: unknown, held: readonly HeldArtifact[], around: Around): unknown {
  const readable = around.sharing() !== "off";
  if (method === "GET" && bare === "/me/artifacts/shared") {
    return { items: readable ? [without(SHARED_GUIDE, "revision")] : [], meta: { has_more: false, next_cursor: null } };
  }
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
    confirmed(allowed(around, artifact, asked.version), asked.confirm_restricted === true);
    if (artifact.published_version !== asked.version) Object.assign(artifact, { published_version: asked.version, published_at: around.now() });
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
    return null;
  }
  return undefined;
}
