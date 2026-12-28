// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's answers to a person of an app (S112-12): one app, "Field desk", and two customers of it, each
 * with its own work. `data.ts` sends every `/me/apps/…` and `/public/apps/…` path here; `lib/api.ts` asks
 * for a card's file. A live build gets `absent.ts` in its place.
 */
import type {
  AppBlock,
  AppCard,
  AppInstallation,
  AppPeople,
  AppRollout,
  AppRolloutControl,
  AppRolloutStart,
  AppRolloutStep,
  AppScreen,
  MyApp,
  MyAppAccount,
  PublicApp,
} from "@tranibor/contracts/api";
import { ApiError } from "@/lib/api";

type Customer = {
  customer: string;
  colour: string;
  language: "en" | "fr";
  reminders: AppCard[];
  requests: AppCard[];
};

const reminder = (
  item: string,
  title: string,
  amount: number,
  date: string,
  text: string,
): AppCard => ({
  item,
  title,
  amount: { value: amount, format: "money" },
  date,
  text,
  status: "waiting",
  seen: `seen-${item}`,
  request_id: `request-${item}`,
  documents: [
    { id: `file-${item}`, name: "statement.pdf", media_type: "application/pdf", bytes: 1204 },
  ],
  choices: [
    {
      id: "send",
      label: "Send",
      tone: "primary",
      done: "Sent",
      needs_reason: false,
      form: {
        type: "object",
        properties: { message: { type: "string", title: "Message", format: "multiline" } },
      },
      values: { message: text },
    },
    { id: "leave", label: "Leave it", tone: "quiet", needs_reason: false },
  ],
});

const request = (item: string, title: string, town: string, text: string): AppCard => ({
  item,
  title,
  subtitle: town,
  text,
  phone: "+33600000000",
  status: "working",
  seen: `seen-${item}`,
});

const CUSTOMERS: Record<string, Customer> = {
  "north-workshop": {
    customer: "North workshop",
    colour: "#1d4ed8",
    language: "en",
    reminders: [
      reminder("n-1", "Camille Martin", 480, "2026-12-12", "A kind reminder about the amount still open."),
      reminder("n-2", "Sacha Bernard", 1250.5, "2026-12-18", "Your payment is now ten days late."),
    ],
    requests: [request("n-3", "Alex Petit", "Lyon", "Could you come on Tuesday morning?")],
  },
  "south-workshop": {
    customer: "South workshop",
    colour: "#047857",
    language: "en",
    reminders: [
      reminder("s-1", "Dominique Roux", 90, "2026-12-20", "A short note about the open amount."),
    ],
    requests: [request("s-2", "Charlie Faure", "Lyon", "The gate does not close any more.")],
  },
};

/** The cards decided or started in this page view, per customer. */
const decided = new Set<string>();

const refuse = (status: number, title: string, code?: string) =>
  new ApiError(status, { title, ...(code ? { code } : {}) });

const waiting = (customer: Customer) =>
  customer.reminders.filter((card) => !decided.has(card.item));

function myApp(org: string, slug: string, customer: Customer): MyApp {
  return {
    org,
    slug,
    name: "Field desk",
    customer: customer.customer,
    partner: "Acme",
    look: { colour: customer.colour },
    language: customer.language,
    currency: "EUR",
    time_zone: "Europe/Paris",
    version: "1.0.0",
    digest: `demo-${slug}`,
    role: "owner",
    screens: [
      { id: "today", title: "Today", icon: "sun", tab: true, page: false, waiting: 0 },
      { id: "reminders", title: "Reminders", icon: "euro", tab: true, page: false, waiting: waiting(customer).length },
      { id: "new-quote", title: "New quote", icon: "mic", tab: true, page: false, waiting: 0 },
    ],
    features: ["transcription"],
  };
}

function screens(customer: Customer): Record<string, AppScreen> {
  const due = waiting(customer);
  const read_at = "2026-12-28T09:00:00Z";
  const blocks: Record<string, { title: string; blocks: AppBlock[] }> = {
    today: {
      title: "Today",
      blocks: [
        {
          id: "due",
          type: "total",
          title: "Waiting to be sent",
          opens: "reminders",
          value: {
            value: due.reduce((sum, card) => sum + Number(card.amount?.value ?? 0), 0),
            format: "money",
          },
        },
        { id: "requests", type: "list", title: "Requests", empty: "Nothing waits for you.", cards: customer.requests },
      ],
    },
    reminders: {
      title: "Reminders",
      blocks: [
        { id: "to-send", type: "decisions", empty: "Nothing waits for you.", cards: due, all_at_once: true },
      ],
    },
    "new-quote": {
      title: "New quote",
      blocks: [
        {
          id: "dictate",
          type: "start",
          title: "New quote",
          start: {
            label: "Prepare the quote",
            form: {
              type: "object",
              required: ["client"],
              properties: {
                client: { type: "string", title: "Client" },
                notes: { type: "string", title: "Notes", format: "multiline" },
              },
              "x-order": ["client", "notes"],
            },
            dictate: "notes",
            photos: 5,
            done: "The quote is being prepared",
          },
        },
      ],
    },
  };
  return Object.fromEntries(
    Object.entries(blocks).map(([id, screen]) => [id, { id, read_at, ...screen }]),
  );
}

function account(customer: Customer): MyAppAccount {
  return {
    email: "owner@example.org",
    role: "owner",
    sessions: [{ id: "this-one", current: true, name: "This browser", opened_at: "2026-12-28T08:00:00Z" }],
    partner: { name: "Acme", people: [`Who looks after ${customer.customer}`] },
  };
}

function publicApp(customer: Customer): PublicApp {
  return {
    name: "Field desk",
    customer: customer.customer,
    partner: "Acme",
    look: { colour: customer.colour },
    language: customer.language,
  };
}

function find(customer: Customer, item: string): AppCard {
  const card = [...waiting(customer), ...customer.requests].find((c) => c.item === item);
  if (!card) throw refuse(404, "Not found");
  return card;
}

function publicRoute(method: string, org: string, slug: string, customer: Customer, rest: string, body: unknown): unknown {
  const route = `${method} ${rest}`;
  if (route === "GET ") return publicApp(customer);
  if (route === "POST sign-in-codes") return undefined;
  if (route === "POST join" || route === "POST sign-in") {
    const phone = (body as { client?: string } | undefined)?.client === "phone";
    return {
      app: { org, slug, name: "Field desk", customer: customer.customer },
      ...(phone ? { credential: "cha_demo" } : {}),
    };
  }
  throw refuse(404, "Not found");
}

function ownRoute(method: string, org: string, slug: string, customer: Customer, rest: string, body: unknown): unknown {
  const route = `${method} ${rest}`;
  if (route === "GET ") return myApp(org, slug, customer);
  if (route === "GET account") return account(customer);
  if (route === "GET questions") return { items: [] };
  if (route === "GET push-subscriptions") return { public_key: null, items: [] };
  if (route === "POST sign-out" || /^DELETE sessions\/[^/]+$/.test(route)) return undefined;
  if (route === "POST transcriptions") return { text: "Two rooms to paint, next week.", language: "en" };
  if (route === "POST uploads")
    return { id: "upload-1", name: "photo.jpg", media_type: "image/jpeg", bytes: 1024, expires_at: "2999-01-01T00:00:00Z" };
  if (route === "POST starts") return { item: "started-1", done: "The quote is being prepared", screen: null };
  const read = /^GET screens\/([^/]+)(?:\/blocks\/([^/]+))?$/.exec(route);
  if (read) {
    const screen = screens(customer)[read[1] ?? ""];
    const block = read[2] ? screen?.blocks.find((b) => b.id === read[2]) : undefined;
    const found = read[2] ? block : screen;
    if (!found) throw refuse(404, "Not found");
    return found;
  }
  if (/^POST screens\/[^/]+\/page$/.test(route)) throw refuse(409, "Pages do not run in the demo", "pages_off");
  const item = /^(GET|POST) items\/([^/]+)(\/decisions)?$/.exec(route);
  if (item) {
    const [, verb, id = "", decision] = item;
    if (verb === "GET" && !decision) return find(customer, id);
    if (verb === "POST" && decision) {
      if (decided.has(id)) throw refuse(409, "Already done", "already_decided");
      const card = find(customer, id);
      decided.add(id);
      const sent = (body as { choice?: string } | undefined)?.choice === "send";
      return { card: { ...card, status: sent ? "done" : "stopped", choices: [], request_id: null } };
    }
  }
  // A conversation, a phone: the stories that draw them add their answers here.
  throw refuse(404, "Not found");
}

export async function mockAppApi<T>(method: string, path: string, body: unknown): Promise<T> {
  const bare = path.split("?")[0] ?? path;
  const match = /^\/(me|public)\/apps\/([^/]+)\/([^/]+)(?:\/(.*))?$/.exec(bare);
  const slug = decodeURIComponent(match?.[3] ?? "");
  const customer = Object.hasOwn(CUSTOMERS, slug) ? CUSTOMERS[slug] : undefined;
  // An unknown app and one the person has no grant on answer in the same words.
  if (!match || !customer) throw refuse(404, "Not found");
  const org = decodeURIComponent(match[2] ?? "");
  const answer = match[1] === "me" ? ownRoute : publicRoute;
  return structuredClone(answer(method, org, slug, customer, match[4] ?? "", body)) as T;
}

/** A card's file: a few bytes of the type it says. */
export async function mockAppFile(path: string): Promise<Blob> {
  const match = /^\/me\/apps\/[^/]+\/([^/]+)\/items\/([^/]+)\/files\/([^/?]+)/.exec(path);
  const [, slug = "", item = "", id = ""] = match ?? [];
  const customer = Object.hasOwn(CUSTOMERS, slug) ? CUSTOMERS[slug] : undefined;
  const card = customer && find(customer, item);
  if (![...(card?.documents ?? []), ...(card?.photos ?? [])].some((f) => f.id === id))
    throw refuse(404, "Not found");
  return new Blob(["%PDF-1.4\n% demo\n"], { type: "application/pdf" });
}

/** The partner's side (S112-34): the same two customers, and a third the reader has no role on. */
const installation = (
  slug: string,
  customer: string,
  changes: Partial<AppInstallation> = {},
): AppInstallation => ({
  slug,
  plugin: "field",
  app: "desk",
  version: "1.0.0",
  customer,
  status: "ready",
  may_open: true,
  project: { id: `project-${slug}`, slug, name: customer },
  language: "en",
  time_zone: "Europe/Paris",
  currency: "EUR",
  settings: { signature: customer },
  missing: [],
  people: 1,
  held: 0,
  owners: ["Lea Martin"],
  address: `https://console.example.org/a/acme/${slug}`,
  created_at: "2026-12-01T08:00:00Z",
  ...changes,
});

const installations: AppInstallation[] = [
  installation("north-workshop", "North workshop", { version: "1.1.0", waiting_since: "2026-12-28T07:00:00Z", last_seen_at: "2026-12-28T08:00:00Z" }),
  installation("south-workshop", "South workshop", {
    status: "incomplete",
    held: 2,
    reference: "C-0042",
    available_version: "1.1.0",
    missing: [
      { code: "connector", says: "", name: "south-workshop-mailbox", server: "plugin:mailbox/mailbox" },
      { code: "operation_waits", says: "", name: "south-workshop-mailbox", operation: "send_message" },
      { code: "workflow", says: "", name: "reminder" },
      { code: "person", says: "" },
    ],
  }),
  installation("east-bakery", "East bakery", { may_open: false, status: "suspended", available_version: "1.1.0" }),
  installation("west-garage", "West garage", { available_version: "1.1.0" }),
  installation("harbour-studio", "Harbour studio", { available_version: "1.1.0" }),
];

/**
 * Updates (S112-44): one that waits for a person, with a customer moved, one that failed and two not begun.
 * Each gesture moves it on, and each reading of one under way takes it a step further.
 */
const rolloutStep = (
  slug: string,
  status: AppRolloutStep["status"],
  changes: Partial<AppRolloutStep> = {},
): AppRolloutStep => ({
  installation: slug,
  project: slug,
  customer: installations.find((i) => i.slug === slug)?.customer ?? slug,
  from_version: "1.0.0",
  status,
  ...changes,
});

function counted(rollout: Omit<AppRollout, "counts">): AppRollout {
  const counts = { planned: 0, running: 0, done: 0, unchanged: 0, failed: 0, skipped: 0 };
  for (const step of rollout.steps) counts[step.status] += 1;
  return { ...rollout, counts };
}

const edited = { code: "workflow_edited" as const, blocked_by: ["reminder"] };

let rollouts: AppRollout[] = [
  counted({
    id: "rollout-1",
    app: "field/desk",
    to_version: "1.1.0",
    status: "waiting",
    started_by: "u1",
    started_at: "2026-12-28T08:30:00Z",
    steps: [
      rolloutStep("north-workshop", "done"),
      rolloutStep("south-workshop", "failed", edited),
      rolloutStep("west-garage", "planned"),
      rolloutStep("harbour-studio", "planned"),
      rolloutStep("east-bakery", "skipped", { code: "setting_invalid" }),
    ],
  }),
];

/** A customer moved: its version is the run's. */
function arrive(step: AppRolloutStep, version: string): AppRolloutStep {
  const found = installations.find((i) => i.slug === step.installation);
  if (found) Object.assign(found, { version, available_version: version === "1.1.0" ? null : "1.1.0" });
  return { ...step, status: "done" };
}

/** The next moment of a run under way: the one updating arrives, the next one begins. */
function further(rollout: AppRollout): AppRollout {
  if (rollout.status !== "planned" && rollout.status !== "running") return rollout;
  let began = false;
  const steps = rollout.steps.map((step) => {
    if (step.status === "running") return arrive(step, rollout.to_version);
    if (step.status === "planned" && !began) {
      began = true;
      return { ...step, status: "running" as const };
    }
    return step;
  });
  const left = steps.some((s) => s.status === "running" || s.status === "planned");
  return counted({ ...rollout, steps, status: left ? "running" : "done" });
}

function startRollout(body: AppRolloutStart): AppRollout {
  const asked = installations.filter(
    (i) => i.version !== body.version && (body.installations?.includes(i.slug) ?? true),
  );
  const steps = asked.map((i) => {
    const step = rolloutStep(i.slug, "planned", { from_version: i.version });
    if (i.slug === "south-workshop" && body.version === "1.1.0") return { ...step, status: "failed" as const, ...edited };
    if (!body.dry_run) return step;
    return {
      ...step,
      changes: ["The workflow “reminder” changes.", "The screen “Today” changes."],
      ...(i.slug === "west-garage" ? { missing: [{ code: "setting" as const, says: "", name: "signature" }] } : {}),
    };
  });
  const rollout = counted({
    id: body.dry_run ? null : `rollout-${rollouts.length + 1}`,
    dry_run: body.dry_run ?? false,
    app: body.app,
    to_version: body.version,
    status: "planned",
    started_by: body.dry_run ? null : "u1",
    started_at: body.dry_run ? null : new Date().toISOString(),
    steps,
  });
  if (!body.dry_run) rollouts = [rollout, ...rollouts];
  return rollout;
}

function rolloutRoute(method: string, id: string | undefined, part: string | undefined, body: unknown): unknown {
  if (!id) {
    if (method === "POST") return startRollout(body as AppRolloutStart);
    return { items: rollouts, meta: { has_more: false, next_cursor: null } };
  }
  const at = rollouts.findIndex((r) => r.id === id);
  const found = rollouts[at];
  if (!found) throw refuse(404, "Not found");
  if (part === "control") {
    const { action } = body as AppRolloutControl;
    rollouts[at] = { ...found, status: action === "stop" ? "stopped" : "running" };
  } else {
    rollouts[at] = further(found);
  }
  return rollouts[at];
}

const people: AppPeople = {
  people: [{ id: "grant-1", email: "owner@example.org", display_name: "Camille Martin", role: "owner", since: "2026-12-02T08:00:00Z", last_seen_at: "2026-12-28T08:00:00Z" }],
  invitations: [{ id: "invitation-1", email: "staff@example.org", role: "staff", expires_at: "2027-01-03T08:00:00Z" }],
};

const invited = (slug: string, email: string, role: string) => ({
  invitation: { id: `invitation-${email}`, email, role, expires_at: "2027-01-03T08:00:00Z" },
  link: `https://console.example.org/a/acme/${slug}/join#demo-token-of-the-invitation`,
  mailed: false,
});

export async function mockOrgAppApi<T>(method: string, path: string, body: unknown): Promise<T> {
  const [bare = "", search = ""] = path.split("?");
  const [, root = "", slug, part] = /^\/orgs\/[^/]+\/(apps|app-catalogue|app-rollouts)(?:\/([^/]+))?(?:\/([^/]+))?/.exec(bare) ?? [];
  const answer = (value: unknown) => structuredClone(value) as T;
  if (root === "app-rollouts") return answer(rolloutRoute(method, slug, part, body));
  if (root === "app-catalogue")
    return answer({
      items: [
        {
          plugin: "field",
          app: "desk",
          display: "Field desk",
          description: "Reminders, requests and quotes on a phone.",
          version: "1.1.0",
          settings: { type: "object", required: ["signature"], properties: { signature: { type: "string", title: "Signature of the messages" } } },
          roles: [{ name: "owner", display: "Owner of the business" }, { name: "staff", display: "Staff" }],
          needs: {},
        },
      ],
    });
  if (!slug) {
    if (method === "POST") {
      const asked = body as { slug: string; customer: string; people?: { email: string; role: string }[] };
      if (installations.some((i) => i.slug === asked.slug)) throw refuse(409, "This short name is taken");
      const nobody = !asked.people?.length;
      const made = installation(asked.slug, asked.customer, {
        people: 0,
        status: nobody ? "incomplete" : "ready",
        missing: nobody ? [{ code: "person", says: "" }] : [],
      });
      installations.push(made);
      return answer({ ...made, invitations: (asked.people ?? []).map((p) => invited(asked.slug, p.email, p.role)) });
    }
    const said = new URLSearchParams(search);
    const q = said.get("q")?.toLowerCase() ?? "";
    const items = installations.filter(
      (i) => i.customer.toLowerCase().includes(q) && (!said.get("status") || i.status === said.get("status")),
    );
    const versions = [...new Set(installations.map((i) => i.version))].sort().map((version) => ({
      app: "field/desk",
      version,
      installations: installations.filter((i) => i.version === version).length,
    }));
    return answer({ items, meta: { has_more: false, next_cursor: null }, versions });
  }
  const found = installations.find((i) => i.slug === slug);
  if (!found) throw refuse(404, "Not found");
  if (part === "people") return answer(method === "GET" ? people : undefined);
  if (part === "invitations") {
    const asked = (body ?? {}) as { email?: string; role?: string };
    return answer(method === "POST" ? invited(slug, asked.email ?? "", asked.role ?? "owner") : undefined);
  }
  if (part === "exports") return answer({ id: "export-1", status: "preparing", asked_at: "2026-12-28T09:00:00Z" });
  if (method === "PATCH") Object.assign(found, body);
  if (method === "DELETE") installations.splice(installations.indexOf(found), 1);
  return answer(method === "DELETE" ? undefined : found);
}
