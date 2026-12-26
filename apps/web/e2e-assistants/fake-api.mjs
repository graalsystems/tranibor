// SPDX-License-Identifier: Apache-2.0
// The fake Tranibor API of the assistants journeys (S63-18): what the assistants pages, a conversation and the
// installation form ask, with fixed answers. Plain node, no dependency. `GET /__calls` returns what it was asked.
//
//   fake API  127.0.0.1:4200   the signed-in person is a member of `northwind` and `acme`; `coach` is of `acme`
import { createServer } from "node:http";

const calls = [];
let teams = { configured: false, version: null, updated_at: null };
const json = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
};
// A JSON body is read as JSON. A multipart upload (a discussion's file) is never parsed as JSON, which threw and took
// the whole fake down: it is read for its files' names. Any other body is kept as its raw text.
const readBody = (req) =>
  new Promise((done) => {
    let text = "";
    req.on("data", (c) => (text += c));
    req.on("end", () => {
      if (!text) return done(null);
      const type = String(req.headers["content-type"] ?? "");
      if (type.includes("multipart/")) return done({ multipart: true, filenames: [...text.matchAll(/filename="([^"]*)"/g)].map((m) => m[1]) });
      if (!type.includes("json")) return done({ raw: text });
      done(JSON.parse(text));
    });
  });

const spaces = [{ name: "preferred_sources", scope: "user", kind: "facts" }];
const coach = {
  org: "acme",
  slug: "coach",
  name: "one-on-one-coach",
  display_name: "One-on-one coach",
  description: "Prepares a one-to-one",
  status: "ready",
  memory_spaces: spaces,
  tasks: [],
  needs: [],
};
// A conversation says whose it is: `org` and `assistant`, so no `?assistant=` is needed to show its memory.
const conversation = {
  id: "c1",
  title: "Preparing Ada",
  agent: "coach",
  agent_version: 1,
  installation_id: "i1",
  org: "acme",
  assistant: "coach",
  status: "open",
  turns: 1,
  cost_usd: 0.01,
  created_at: "2026-11-10T10:00:00Z",
  last_activity_at: "2026-11-10T10:00:00Z",
  messages: [
    { role: "user", content: "How do I open the meeting?" },
    { role: "assistant", content: "Start with **a question** [Coaching guide, 2].", response: 1 },
  ],
};
// The rest of Ada's list (S63-90): pinned, waiting for her OK, near the end of its retention, a few days old.
const hoursAgo = (h) => new Date(Date.now() - h * 3_600_000).toISOString();
const listed = (id, title, over) => ({ ...conversation, id, title, turns: 2, retention_days_left: 80, retention_days: 90, ...over, messages: [{ role: "user", content: title }, { role: "assistant", content: "Here is what I found.", response: 1 }] });
const others = [
  listed("c3", "Why did the billing run fail last night?", { needs_ok: true, last_activity_at: hoursAgo(2) }),
  listed("c2", "Q4 hiring plan for the platform team", { pinned: true, last_activity_at: hoursAgo(30) }),
  listed("c4", "Summary of the security review", { last_activity_at: hoursAgo(50), retention_days_left: 3 }),
  listed("c5", "Draft the release notes for 0.31", { last_activity_at: hoursAgo(96) }),
];
// Discussions opened from the Ask home (S63-90): new every time, `reuse` not asked.
const opened = new Map();
const discussion = (id) => opened.get(id) ?? others.find((c) => c.id === id);
const memory = {
  space: "preferred_sources",
  scope: "user",
  kind: "facts",
  writes: "agent_proposes",
  subjects: [
    {
      subject: null,
      facts: [{ id: "f1", content: "Prefers short meetings", status: "proposed", pinned: false }],
      profiles: [],
    },
  ],
};
// A write the assistant proposes, with what the source's preview says it would change.
const action = {
  id: "a1",
  conversation_id: "c1",
  need: "crm",
  operation: "update_contact",
  arguments: { phone: "02" },
  summary: "Update Ada's phone",
  status: "proposed",
  diff: { phone: { from: "01", to: "02" } },
  created_at: "2026-11-10T10:00:00Z",
};
// A second proposed write, refused by the reason journey; the first stays proposed for the others.
const refusable = { ...action, id: "a2", operation: "cancel_order", arguments: { order: "O-9" }, summary: "Cancel order O-9", diff: null };
const shipped = {
  items: [
    {
      name: "one-on-one-coach",
      display_name: "One-on-one coach",
      description: "Prepares a one-to-one",
      config_schema: {
        type: "object",
        required: ["company_name", "hr_contact"],
        properties: {
          company_name: { type: "string", default: "Globex" },
          hr_contact: { type: "string", description: "Who to refer sensitive matters to" },
          embed_origins: { type: "array", items: { type: "string", format: "uri" }, default: ["https://scorecard.example.org"] },
          tone: { oneOf: [{ const: "warm", title: "Warm" }, { const: "direct", title: "Direct" }] },
          review_days: { anyOf: [{ type: "integer" }, { type: "null" }] },
          topics: { type: "array", items: { $ref: "#/$defs/topic" } },
        },
        $defs: { topic: { type: "object", properties: { label: { type: "string" } } } },
      },
      suggested_groups: ["grp-managers"],
      needs: [],
    },
  ],
};

const model = (name, label, profile, description) => ({ name, label, description, profile, provider: "anthropic", vision: true, reasoning: true, default: false });
const models = {
  items: [
    model("platform/claude-haiku", "Claude Haiku", "fast", "Fast and light: quick answers, the lowest cost."),
    { ...model("platform/claude-sonnet", "Claude Sonnet", "balanced", "Balanced: good answers at a fair cost."), default: true },
    model("platform/claude-opus", "Claude Opus", "most_capable", "Most capable: the hardest questions, slower and costs more."),
  ],
  default: "platform/claude-sonnet",
};

createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  const path = url.pathname.replace("/api/v1", "");
  const payload = req.method === "GET" ? null : await readBody(req);
  if (path === "/__calls") return json(res, 200, calls);
  calls.push({ method: req.method, path, body: payload });
  if (path === "/me") return json(res, 200, { email: "ada@acme.test", memberships: [{ org: "acme", role: "org_admin" }] });
  if (path === "/orgs") return json(res, 200, { items: [{ slug: "northwind", name: "Northwind" }, { slug: "acme", name: "Acme" }], meta: { has_more: false, next_cursor: null } });
  if (path === "/me/assistants") return json(res, 200, { items: [coach] });
  if (path === "/me/assistants/acme/coach/conversations") return json(res, 201, conversation);
  // The Ask panel (S63-56) opens "the latest open discussion about this page": reused, so 200 and not 201.
  if (path === "/me/conversations" && req.method === "POST") {
    if (payload?.reuse) return json(res, 200, conversation);
    const id = `n${opened.size + 1}`;
    opened.set(id, { ...conversation, id, title: null, turns: 0, created_at: new Date().toISOString(), last_activity_at: new Date().toISOString(), messages: [] });
    return json(res, 201, opened.get(id));
  }
  if (path === "/me/conversations") return json(res, 200, { items: [...opened.values(), ...others, conversation], meta: { has_more: false } });
  // The models a discussion may be given (S63-92, ADR 0327): three, so the model chip shows in every composer.
  if (path === "/me/conversations/models") return json(res, 200, models);
  const one = /^\/me\/conversations\/([^/]+)(\/.*)?$/.exec(path);
  if (one && discussion(one[1])) {
    const [, id, rest = ""] = one;
    const talk = discussion(id);
    if (rest === "" && req.method === "GET") return json(res, 200, talk);
    if (rest === "/actions") return json(res, 200, { items: [] });
    if (rest === "/files" && req.method === "POST") {
      const name = payload?.filenames?.[0] || "file";
      return json(res, 201, { items: [{ id: `${id}-f1`, filename: name, size: 7, created_at: new Date().toISOString(), state: "ready", title: name }] });
    }
    if (rest === "/files") return json(res, 200, { items: [] });
    if (rest === "/messages") {
      talk.messages.push({ role: "user", content: String(payload?.input ?? "") });
      talk.messages.push({ role: "assistant", content: "Here is where things stand.", response: talk.messages.length });
      talk.title = talk.title ?? String(payload?.input ?? "").slice(0, 60);
      talk.turns += 1;
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      res.write('event: response.output_text.delta\ndata: {"delta":"Here is where "}\n\n');
      res.end('event: response.output_text.delta\ndata: {"delta":"things stand."}\n\nevent: response.completed\ndata: {"status":"completed"}\n\n');
      return;
    }
  }
  if (path === "/me/conversations/c1") return json(res, 200, conversation);
  if (path === "/me/conversations/c1/actions") return json(res, 200, { items: [action, refusable] });
  if (path === "/me/conversations/c1/actions/a2/refuse") {
    // As the API does: a refusal without a reason is accepted (the body is optional), a blank one is a 422.
    if (payload && typeof payload.reason === "string" && payload.reason.trim() === "") return json(res, 422, { title: "Unprocessable Entity" });
    refusable.status = "refused";
    refusable.refusal_reason = payload?.reason ?? null;
    return json(res, 200, refusable);
  }
  if (path === "/me/assistants/acme/coach/memory-export") {
    return json(res, 200, { installation: "coach", organisation: "acme", exported_at: "2026-11-11T08:00:00Z", spaces: [memory] });
  }
  if (path === "/me/assistants/acme/coach/memory/preferred_sources") return json(res, 200, memory);
  // A discussion's files (S63-69): an upload answers the file as read and ready, as the API does once it has read it.
  if (path === "/me/conversations/c1/files" && req.method === "POST") {
    const filename = payload?.filenames?.[0] ?? "file";
    return json(res, 201, { items: [{ id: `f${calls.length}`, filename, size: 1, created_at: "2026-11-11T08:00:00Z", state: "ready" }] });
  }
  if (path === "/me/conversations/c1/files") return json(res, 200, { items: [] });
  if (path === "/me/conversations/c1/feedback") return json(res, 201, { id: "fb1", rating: payload?.rating, response: payload?.response });
  // The installation page of `acme/coach` (S63-26): its event door, its journal, its Teams channel.
  if (path === "/orgs/acme/assistants/coach") {
    return json(res, 200, { ...coach, plugin: "coaching", plugin_version: "1.0.0", assistant_name: "one-on-one-coach", config: {}, owner_groups: [], audience_groups: [], channel: "stable", policy_overrides: {}, bindings: [], created_at: "2026-11-10T08:00:00Z" });
  }
  if (path === "/orgs/acme/assistants/coach/readiness") return json(res, 200, { status: "ready", items: [] });
  if (path === "/orgs/acme/assistants/coach/knowledge/updates") return json(res, 200, { items: [] });
  if (path === "/orgs/acme/assistants/coach/reads") return json(res, 200, { items: [], meta: { has_more: false } });
  if (path === "/orgs/acme/connectors") return json(res, 200, []);
  if (path === "/orgs/acme/agents") return json(res, 200, { items: [], meta: { has_more: false } });
  if (path === "/orgs/acme/assistants/coach/tasks/new_ticket/event-key") {
    return json(res, 200, { url: "https://tranibor.test/webhooks/assistants/acme/coach/tasks/new_ticket/events", secret: "chev_e2e_secret", generation: 1 });
  }
  if (path === "/orgs/acme/assistants/coach/task-events") {
    return json(res, 200, {
      items: [{ task: "new_ticket", event_id: "e1", outcome: "started", summary: "run started for ada", work_item_key: "WI-7", received_at: "2026-11-11T08:00:00Z" }],
    });
  }
  if (path === "/orgs/acme/assistants/coach/delivery/teams") {
    if (req.method === "PUT") teams = { configured: true, version: (teams.version ?? 0) + 1, updated_at: "2026-11-11T08:00:00Z" };
    if (req.method === "DELETE") {
      teams = { configured: false, version: null, updated_at: null };
      res.writeHead(204);
      return res.end();
    }
    return json(res, 200, teams);
  }
  if (path === "/orgs/acme/assistants") {
    if (req.method === "POST") return json(res, 201, { ...coach, slug: "coach", plugin: "coaching", plugin_version: "1.0.0", channel: "stable" });
    return json(res, 200, { items: [] });
  }
  // The console's search (OR-1204-23, ADR 0266): an agent and a work item, whatever the words.
  // What is searched comes in the body, as the API takes it: a GET with a query string is refused.
  if (/^\/orgs\/[^/]+\/search$/.test(path)) {
    if (req.method !== "POST") return json(res, 405, { detail: "Method Not Allowed" });
    const q = payload?.q ?? "";
    return json(res, 200, {
      q,
      groups: [
        { kind: "agent", more: false, items: [{ kind: "agent", key: "coach-agent", title: "Coach agent", detail: "Prepares one-to-ones" }] },
        { kind: "work_item", more: false, items: [{ kind: "work_item", key: "w-7", title: "Review of Ada", detail: "HR-7 · doing", project: "people" }] },
      ],
    });
  }
  // The home asks for the person's automations (S108-04): they have none here.
  if (path === "/me/artifacts") return json(res, 200, { items: [], meta: { has_more: false } });
  // `@` and `/` in the box of a discussion (ADR 0362): as the API, names holding the words, grouped by kind.
  // Both are reads sent as a POST, so that no typed word is in an address: a GET is refused.
  if (/^\/orgs\/[^/]+\/(mentionables|usable-skills)$/.test(path) && req.method !== "POST") return json(res, 405, { detail: "method not allowed" });
  if (/^\/orgs\/[^/]+\/mentionables$/.test(path)) {
    const q = payload?.q ?? "";
    const kind = payload?.kind;
    const offered = [
      { kind: "project", ref: "billing", title: "Acme billing", detail: "billing", opens: true },
      { kind: "work_item", ref: "w-7", title: "HR-7 Review of Ada", detail: "doing", project: "people" },
      { kind: "run", ref: "r-7", title: "HR-7 second attempt", project: "people" },
      { kind: "workflow", ref: "people/review", title: "review", project: "people" },
      { kind: "artifact", ref: "art-1", title: "Acme month-end report", layout: "document" },
      { kind: "knowledge_base", ref: "handbook", title: "Acme handbook", opens: true },
      { kind: "document", ref: "doc-1", title: "Leave policy" },
      { kind: "agent", ref: "coach-agent", title: "Coach agent", detail: "Prepares one-to-ones" },
      { kind: "assistant", ref: "coach", title: "Coach" },
      { kind: "skill", ref: "sk-1", title: "release-notes" },
      { kind: "connector", ref: "acme-jira", title: "acme-jira" },
      { kind: "member", ref: "u-ada", title: "Ada Acme" },
      { kind: "group", ref: "g-1", title: "Acme finance" },
      { kind: "discussion", ref: "c1", title: "Credit notes plan" },
      { kind: "automation", ref: "schedule:a1", title: "Weekly check" },
      { kind: "decision", ref: "d-1", title: "Approve the export" },
      { kind: "finding", ref: "f-1", title: "Missing test" },
      { kind: "plugin", ref: "coaching", title: "coaching" },
    ].filter((c) => c.title.toLowerCase().includes(q.toLowerCase()) && (!kind || c.kind === kind));
    return json(res, 200, { q, kinds: [...new Set(offered.map((c) => c.kind))], groups: offered.map((c) => ({ kind: c.kind, items: [c], more: false })) });
  }
  if (/^\/orgs\/[^/]+\/usable-skills$/.test(path)) {
    const skill = (scope, id, name, more = {}) => ({ scope, items: [{ id, name, scope, description: `The ${name} of ${scope}`, version: 1, ...more }] });
    return json(res, 200, { groups: [skill("personal", "sk-my-summary", "weekly-summary"), skill("project", "sk-1", "release-notes", { project: "billing" }), skill("org", "sk-tone", "house-tone")] });
  }
  if (path === "/orgs/acme/plugins") return json(res, 200, { items: [{ name: "coaching", version: "1.0.0" }] });
  if (path === "/orgs/acme/plugins/coaching/assistants") return json(res, 200, shipped);
  if (path === "/me/conversations/c1/messages") {
    // As the API does, the turn stays in the conversation: the page reads it back once the stream ends.
    conversation.messages.push({ role: "user", content: String(payload?.input ?? "") });
    conversation.messages.push({ role: "assistant", content: "Ask what went well.", response: 2 });
    conversation.turns += 1;
    res.writeHead(200, { "Content-Type": "text/event-stream" });
    res.write('event: response.output_text.delta\ndata: {"delta":"Ask what "}\n\n');
    res.write('event: response.output_text.delta\ndata: {"delta":"went well."}\n\n');
    res.end('event: response.completed\ndata: {"status":"completed"}\n\n');
    return;
  }
  return json(res, 404, { title: "Not Found" });
}).listen(Number(process.env.ASSISTANTS_API_PORT ?? 4200), "127.0.0.1");
