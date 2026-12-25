// SPDX-License-Identifier: Apache-2.0
/** The demo's skills of a person and of a project, one request to decide and the two switches (ADR 0362). */
import type {
  AskSkillSettings,
  AskSkillSwitches,
  ScopedSkill,
  ScopedSkillCreate,
  SkillShareAsk,
  SkillShareDecision,
  SkillShareRequest,
  SkillVersion,
} from "@tranibor/contracts/api";
import { ApiError } from "@/lib/api";
import { composeSkillMd, readSkillMd } from "@/lib/skill-md";
import { pageOf } from "./paging";

interface Held {
  skill: ScopedSkill;
  files: Record<string, string>[];
}

const md = (name: string, when: string, body: string) => composeSkillMd({ name, when, body, rest: [] });

function held(id: string, scope: ScopedSkill["scope"], project: string | null, name: string, when: string, body: string): Held {
  return {
    skill: {
      id,
      name,
      description: when,
      scope,
      project,
      status: "active",
      latest_version: 1,
      may_edit: true,
      updated_at: "2026-12-20T09:00:00Z",
    },
    files: [{ "SKILL.md": md(name, when, body) }],
  };
}

const skills: Held[] = [
  held("own-notes", "personal", null, "meeting-notes", "When notes of a meeting are to be written up.", "Start with the decisions, then who does what."),
  held("own-release", "project", "billing-api", "release-note", "When a release of the billing API is to be told.", "Say what changes for a customer first."),
];

const requests: SkillShareRequest[] = [
  {
    id: "share-1",
    skill_id: null,
    skill_name: "incident-summary",
    version: 2,
    scope: "org",
    project: null,
    asked_by: "Lea",
    message: "We use it after each incident.",
    status: "pending",
    asked_at: "2026-12-22T10:00:00Z",
    may_decide: true,
  },
];

let switches: AskSkillSwitches = { own_skills: true, automatic: true };

const settings = (): AskSkillSettings => ({
  ...switches,
  personal_count: skills.filter((s) => s.skill.scope === "personal").length,
  project_count: skills.filter((s) => s.skill.scope === "project").length,
});

function versionOf(files: Record<string, string>, version: number): SkillVersion {
  return { version, digest: `sha256:${"0".repeat(64)}`, files, findings: [], risk: "low", review_status: "approved" };
}

const missing = () => new ApiError(404, { title: "Not Found", detail: "no such skill" });

function find(id: string): Held {
  const found = skills.find((s) => s.skill.id === decodeURIComponent(id));
  if (!found) throw missing();
  return found;
}

const read = ({ skill, files }: Held): ScopedSkill => ({
  ...skill,
  versions: files.map((_, i) => ({ ...versionOf({}, i + 1), files: null })).reverse(),
  share_request: requests.find((r) => r.skill_id === skill.id && r.status === "pending") ?? null,
});

/** `undefined` when the route is not one of these. */
export function scopedSkillsApi(method: string, path: string, body: unknown): unknown {
  const [bare = "", search = ""] = path.split("?");
  const route = /^\/orgs\/[^/]+\/(ask-skills|scoped-skills|skill-share-requests)(?:\/(.*))?$/.exec(bare);
  if (!route) return undefined;
  const [, root, rest = ""] = route;
  const query = new URLSearchParams(search);
  if (root === "ask-skills") {
    if (method === "PUT") switches = body as AskSkillSwitches;
    return settings();
  }
  if (root === "skill-share-requests") {
    if (!rest) return pageOf(requests, query);
    const request = requests.find((r) => r.id === rest);
    if (!request) throw missing();
    if (method === "PATCH") {
      const decision = body as SkillShareDecision;
      request.status = decision.status;
      request.reason = decision.reason ?? null;
      return structuredClone(request);
    }
    const source = skills.find((s) => s.skill.id === request.skill_id);
    return structuredClone({
      ...request,
      files: source?.files[request.version - 1] ?? {
        "SKILL.md": md(request.skill_name, "When an incident is to be summed up.", "Say what broke, for whom, and since when."),
      },
    });
  }
  const [id = "", sub, number] = rest.split("/");
  if (!id) {
    if (method === "GET") {
      const project = query.get("project");
      return pageOf(
        skills
          .filter((s) => s.skill.scope === query.get("scope") && (!project || s.skill.project === project))
          .filter((s) => (s.skill.status === "archived") === (query.get("archived") === "true"))
          .map((s) => s.skill),
        query,
      );
    }
    const create = body as ScopedSkillCreate;
    const draft = readSkillMd(create.files["SKILL.md"] ?? "");
    const made = held(`own-${draft.name}`, create.scope, create.project ?? null, draft.name, draft.when, draft.body);
    made.files = [create.files];
    skills.push(made);
    return read(made);
  }
  // A zip is not opened by the demo: it answers the first skill of that owner.
  if (id === "import") return read(skills.find((s) => s.skill.scope === query.get("scope")) ?? skills[0]!);
  const found = find(id);
  if (!sub) {
    if (method === "PATCH") found.skill.status = (body as { status: ScopedSkill["status"] }).status;
    if (method === "DELETE") {
      skills.splice(skills.indexOf(found), 1);
      return null;
    }
    return structuredClone(read(found));
  }
  if (sub === "share") {
    const ask = body as SkillShareAsk;
    const request: SkillShareRequest = {
      id: `share-${requests.length + 1}`,
      skill_id: found.skill.id,
      skill_name: found.skill.name,
      version: found.skill.latest_version,
      scope: ask.scope,
      project: ask.project ?? null,
      message: ask.message ?? null,
      asked_by: "Augustin",
      status: "pending",
      asked_at: new Date().toISOString(),
      may_decide: false,
    };
    requests.unshift(request);
    return structuredClone(request);
  }
  if (method === "POST") {
    found.files.push((body as { files: Record<string, string> }).files);
    found.skill.latest_version = found.files.length;
    found.skill.description = readSkillMd(found.files.at(-1)!["SKILL.md"] ?? "").when;
    return versionOf(found.files.at(-1)!, found.files.length);
  }
  const files = found.files[Number(number) - 1];
  if (!files) throw missing();
  return versionOf(structuredClone(files), Number(number));
}
