// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's answers to a person of an app (S112-12): one app, "Field desk", and two customers of it, each
 * with its own work. `data.ts` sends every `/me/apps/…` and `/public/apps/…` path here; `lib/api.ts` asks
 * for a card's file. A live build gets `absent.ts` in its place.
 *
 * A test of the path (S112-35) may put `window.__appWire` in the page: it is told every call, and may make
 * the answer slow, or lose it after the platform acted, which is what a weak network does.
 */
// The French partner's words of the demo (ADR 0241): every such line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type {
  AppBlock,
  AppCard,
  AppConversation,
  AppInstallation,
  AppPeople,
  AppRollout,
  AppRolloutControl,
  AppRolloutStart,
  AppRolloutStep,
  AppUsage,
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

/** The partner's own words, in the language of the customer's app. */
const WORDS = {
  en: {
    statement: "statement.pdf",
    send: "Send",
    sent: "Sent",
    message: "Message",
    leave: "Leave it",
    today: "Today",
    reminders: "Reminders",
    newQuote: "New quote",
    waiting: "Waiting to be sent",
    requests: "Requests",
    nothing: "Nothing waits for you.",
    about: "About the job",
    prepare: "Prepare the quote",
    client: "Client",
    notes: "Notes",
    prepared: "The quote is being prepared",
    heard: "Two rooms to paint, next week.",
    looksAfter: "Who looks after",
    assistant: "Your secretary",
    welcome: "Ask me about your reminders.",
    assistantAnswer: "Here is the first reminder waiting. Press Send on the card.",
  },
  fr: {
    statement: "releve.pdf", // lang: fr-ok
    send: "Envoyer", // lang: fr-ok
    sent: "Envoyé", // lang: fr-ok
    message: "Message", // lang: fr-ok
    leave: "Laisser", // lang: fr-ok
    today: "Aujourd'hui", // lang: fr-ok
    reminders: "Relances", // lang: fr-ok
    newQuote: "Nouveau devis", // lang: fr-ok
    waiting: "En attente d'envoi", // lang: fr-ok
    requests: "Demandes", // lang: fr-ok
    nothing: "Rien ne vous attend.", // lang: fr-ok
    about: "Le travail à chiffrer", // lang: fr-ok
    prepare: "Préparer le devis", // lang: fr-ok
    client: "Client", // lang: fr-ok
    notes: "Notes", // lang: fr-ok
    prepared: "Le devis est en préparation", // lang: fr-ok
    heard: "Deux pièces à peindre, la semaine prochaine.", // lang: fr-ok
    looksAfter: "La personne qui suit", // lang: fr-ok
    assistant: "Votre secrétaire", // lang: fr-ok
    welcome: "Interrogez-moi sur vos relances.", // lang: fr-ok
    assistantAnswer: "Voici la première relance en attente. Appuyez sur Envoyer sur la carte.", // lang: fr-ok
  },
};

const reminder = (
  item: string,
  title: string,
  amount: number,
  date: string,
  text: string,
  language: Customer["language"] = "en",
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
    { id: `file-${item}`, name: WORDS[language].statement, media_type: "application/pdf", bytes: 1204 },
  ],
  choices: [
    {
      id: "send",
      label: WORDS[language].send,
      tone: "primary",
      done: WORDS[language].sent,
      needs_reason: false,
      form: {
        type: "object",
        properties: { message: { type: "string", title: WORDS[language].message, format: "multiline" } },
      },
      values: { message: text },
    },
    { id: "leave", label: WORDS[language].leave, tone: "quiet", needs_reason: false },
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

/** Enough to send one, change one, and send the rest together (S112-35). */
const five = (language: Customer["language"], texts: string[]): AppCard[] =>
  [
    ["Camille Martin", 480, "2026-12-12"],
    ["Sacha Bernard", 1250.5, "2026-12-18"],
    ["Dominique Roux", 90, "2026-12-20"],
    ["Charlie Faure", 2340, "2026-12-22"],
    ["Alix Moreau", 165.9, "2026-12-23"],
  ].map(([name, amount, date], index) =>
    reminder(`p-${index + 1}`, String(name), Number(amount), String(date), texts[index] ?? "", language),
  );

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
  "harbour-joinery": {
    customer: "Harbour joinery",
    colour: "#b45309",
    language: "en",
    reminders: five("en", [
      "A kind reminder about the amount still open. It was due on 12 December. You can pay it by bank transfer. Thank you, and have a good week.",
      "Your payment is now ten days late.",
      "A short note about the open amount.",
      "Could you tell us when the balance will be paid?",
      "The last part of the invoice is still open.",
    ]),
    requests: [request("p-9", "Alex Petit", "Lyon", "Could you come on Tuesday morning?")],
  },
  "menuiserie-du-port": {
    customer: "Menuiserie du port", // lang: fr-ok
    colour: "#7c3aed",
    language: "fr",
    reminders: five("fr", [
      "Petit rappel pour la somme qui reste à régler. L'échéance était le 12 décembre. Vous pouvez la payer par virement. Merci, et bonne semaine.", // lang: fr-ok
      "Votre paiement a maintenant dix jours de retard.", // lang: fr-ok
      "Un mot au sujet de la somme encore due.", // lang: fr-ok
      "Pouvez-vous nous dire quand le solde sera réglé ?", // lang: fr-ok
      "La dernière partie de la facture reste à payer.", // lang: fr-ok
    ]),
    requests: [request("p-9", "Alex Petit", "Lyon", "Pouvez-vous passer mardi matin ?")], // lang: fr-ok
  },
};

/** The cards decided or started in this page view, per customer. */
const decided = new Set<string>();
/** What a key was answered: pressing again after a lost answer gets the first one. */
const answered = new Map<string, unknown>();
let uploaded = 0;
/** What each customer's session was opened from, as the phone named itself. */
const devices = new Map<Customer, string>();

const slugOf = (customer: Customer) =>
  Object.keys(CUSTOMERS).find((slug) => CUSTOMERS[slug] === customer) ?? "";

const refuse = (status: number, title: string, code?: string) =>
  new ApiError(status, { title, ...(code ? { code } : {}) });

const waiting = (customer: Customer) =>
  customer.reminders.filter((card) => !decided.has(`${slugOf(customer)}/${card.item}`));

function myApp(org: string, slug: string, customer: Customer): MyApp {
  const words = WORDS[customer.language];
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
      { id: "today", title: words.today, icon: "sun", tab: true, page: false, waiting: 0 },
      { id: "reminders", title: words.reminders, icon: "euro", tab: true, page: false, waiting: waiting(customer).length },
      { id: "new-quote", title: words.newQuote, icon: "mic", tab: true, page: false, waiting: 0 },
    ],
    features: ["transcription"],
  };
}

function screens(customer: Customer): Record<string, AppScreen> {
  const due = waiting(customer);
  const read_at = "2026-12-28T09:00:00Z";
  const words = WORDS[customer.language];
  const blocks: Record<string, { title: string; blocks: AppBlock[] }> = {
    today: {
      title: words.today,
      blocks: [
        {
          id: "due",
          type: "total",
          title: words.waiting,
          opens: "reminders",
          value: {
            value: due.reduce((sum, card) => sum + Number(card.amount?.value ?? 0), 0),
            format: "money",
          },
        },
        { id: "requests", type: "list", title: words.requests, empty: words.nothing, cards: customer.requests },
        { id: "ask", type: "conversation", assistant: { name: words.assistant, welcome: words.welcome } },
      ],
    },
    reminders: {
      title: words.reminders,
      blocks: [
        { id: "to-send", type: "decisions", empty: words.nothing, cards: due, all_at_once: true },
      ],
    },
    "new-quote": {
      title: words.newQuote,
      blocks: [
        {
          id: "dictate",
          type: "start",
          title: words.about,
          start: {
            label: words.prepare,
            form: {
              type: "object",
              required: ["client"],
              properties: {
                client: { type: "string", title: words.client },
                notes: { type: "string", title: words.notes, format: "multiline" },
              },
              "x-order": ["client", "notes"],
            },
            dictate: "notes",
            photos: 5,
            done: words.prepared,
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
    sessions: [{ id: "this-one", current: true, name: devices.get(customer) ?? "This browser", opened_at: "2026-12-28T08:00:00Z" }],
    partner: { name: "Acme", people: [`${WORDS[customer.language].looksAfter} ${customer.customer}`] },
    others: [],
    copies: [],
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
    const said = body as { client?: string; device_name?: string } | undefined;
    const phone = said?.client === "phone";
    if (said?.device_name) devices.set(customer, said.device_name);
    return {
      app: { org, slug, name: "Field desk", customer: customer.customer },
      ...(phone ? { credential: "cha_demo" } : {}),
    };
  }
  throw refuse(404, "Not found");
}

const conversations = new Map<string, AppConversation>();

function ownRoute(method: string, org: string, slug: string, customer: Customer, rest: string, body: unknown): unknown {
  const route = `${method} ${rest}`;
  if (route === "GET ") return myApp(org, slug, customer);
  if (route === "GET account") return account(customer);
  if (route === "GET questions") return { items: [] };
  if (route === "GET push-subscriptions") return { public_key: null, items: [] };
  if (route === "POST sign-out" || /^DELETE sessions\/[^/]+$/.test(route)) return undefined;
  const words = WORDS[customer.language];
  if (route === "POST transcriptions") return { text: words.heard, language: customer.language };
  if (route === "POST uploads")
    return { id: `upload-${++uploaded}`, name: "photo.jpg", media_type: "image/jpeg", bytes: 1024, expires_at: "2999-01-01T00:00:00Z" };
  if (route === "POST starts") {
    // It appears where the person will look for it, being handled.
    const client = String((body as { values?: { client?: unknown } } | undefined)?.values?.client ?? "");
    const item = `started-${customer.requests.length}`;
    customer.requests.unshift({ item, title: client || words.newQuote, subtitle: words.newQuote, status: "working", seen: `seen-${item}` });
    return { item, done: words.prepared, screen: "today" };
  }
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
      if (decided.has(`${slug}/${id}`)) throw refuse(409, "Already done", "already_decided");
      const card = find(customer, id);
      decided.add(`${slug}/${id}`);
      const sent = (body as { choice?: string } | undefined)?.choice === "send";
      return { card: { ...card, status: sent ? "done" : "stopped", choices: [], request_id: null } };
    }
  }
  if (route === "POST conversations") {
    const id = `conversation-${conversations.size + 1}`;
    conversations.set(`${slug}/${id}`, { id, answering: false, messages: [] });
    return conversations.get(`${slug}/${id}`);
  }
  const talk = /^(GET|POST) conversations\/([^/]+)(\/messages)?$/.exec(route);
  if (talk) {
    const conversation = conversations.get(`${slug}/${talk[2]}`);
    if (!conversation) throw refuse(404, "Not found");
    if (talk[1] === "POST") {
      // The demo has no model: it answers at once with what waits on the reminders.
      const at = new Date().toISOString();
      const due = screens(customer).reminders?.blocks[0]?.cards ?? [];
      conversation.messages = [
        ...conversation.messages,
        { role: "person", text: (body as { text: string }).text, at },
        {
          role: "assistant",
          text: words.assistantAnswer,
          at,
          cards: due.slice(0, 1).map((card) => ({ screen: "reminders", block: "to-send", card })),
        },
      ];
    }
    return conversation;
  }
  // A phone: the story that draws it adds its answers here.
  throw refuse(404, "Not found");
}

/** What a test of the path may do to one call: slow it, or lose its answer after the platform acted. */
export type AppWire = (call: {
  method: string;
  path: string;
  body: unknown;
  key: string | null;
}) => Promise<{ delay?: number; lose?: boolean } | null | undefined>;

export async function mockAppApi<T>(
  method: string,
  path: string,
  body: unknown,
  headers?: RequestInit["headers"],
): Promise<T> {
  const key = new Headers(headers).get("Idempotency-Key");
  const wire = typeof window === "undefined" ? undefined : (window as unknown as { __appWire?: AppWire }).__appWire;
  const fault = await wire?.({ method, path, body: body ?? null, key });
  if (fault?.delay) await new Promise((resolve) => setTimeout(resolve, fault.delay));
  const bare = path.split("?")[0] ?? path;
  const match = /^\/(me|public)\/apps\/([^/]+)\/([^/]+)(?:\/(.*))?$/.exec(bare);
  const slug = decodeURIComponent(match?.[3] ?? "");
  const customer = Object.hasOwn(CUSTOMERS, slug) ? CUSTOMERS[slug] : undefined;
  // An unknown app and one the person has no grant on answer in the same words.
  if (!match || !customer) throw refuse(404, "Not found");
  const org = decodeURIComponent(match[2] ?? "");
  const answer = match[1] === "me" ? ownRoute : publicRoute;
  const known = key ? `${bare}\n${key}` : null;
  const made =
    known && answered.has(known) ? answered.get(known) : answer(method, org, slug, customer, match[4] ?? "", body);
  if (known) answered.set(known, made);
  // What `fetch` throws when no answer comes: the platform has acted, and the phone does not know.
  if (fault?.lose) throw new TypeError("Failed to fetch");
  return structuredClone(made) as T;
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

const usageOf = (month: string, cost: string): AppUsage => ({
  month,
  people: 2,
  decisions: 7,
  work_items: 9,
  work_items_by: { person: 3, phone: 6, mail: 0, schedule: 0, other: 0 },
  cost,
  currency: "EUR",
  run_minutes: 34,
  phone_messages: 5,
  as_of: "2026-12-28T09:00:00Z",
});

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
  usage: usageOf("2026-12", "4.2000"),
  usage_history: [usageOf("2026-11", "2.6000")],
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
