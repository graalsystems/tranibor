import type {
  InstalledPlugin,
  MeDto,
  PluginApproval,
  PluginProfile,
  PluginServerInstance,
  PluginSource,
} from "@/lib/types";

/** What the plugin pages' tests share: an administrator and a member, installed plugins, sources, a request. */
export const ADMIN: MeDto = {
  id: "u1",
  email: "augustin@acme.dev",
  display_name: "Augustin",
  memberships: [
    {
      org: "acme",
      role: "org_admin",
      user_id: "u1",
      email: "augustin@acme.dev",
    },
  ],
};
export const MEMBER: MeDto = {
  id: "u3",
  email: "marc@acme.dev",
  display_name: "Marc",
  memberships: [
    { org: "acme", role: "viewer", user_id: "u3", email: "marc@acme.dev" },
  ],
};

export const DIGEST = `sha256:${"ab12".repeat(16)}`;

export function installed(
  name: string,
  extra: Partial<InstalledPlugin> = {},
): InstalledPlugin {
  return {
    name,
    version: "1.0.0",
    source: "northwind",
    digest: DIGEST,
    publisher: "GRAAL.SYSTEMS SAS",
    license: "Apache-2.0",
    description: `the ${name} plugin`,
    default: false,
    contents: {
      agents: [],
      skills: [],
      templates: [],
      evals: [],
      procedures: [],
      servers: [],
    },
    installed_by: "augustin@acme.dev",
    installed_at: "2026-10-25T10:00:00Z",
    latest: null,
    ...extra,
  };
}

export const SOURCES: PluginSource[] = [
  {
    name: "northwind",
    index: "oci://registry.example/tranibor-agents/index:stable",
    trust: {
      mode: "keyless",
      identity: "https://github.com/example/tranibor-agents/.*",
      issuer: "https://token.actions.githubusercontent.com",
    },
    plugins: [
      {
        name: "hello",
        description: "one of everything",
        versions: [
          { version: "1.1.0", core: ">=0.22.0", admissible: false },
          { version: "1.0.0", core: ">=0.20.0", admissible: true },
        ],
      },
      {
        name: "notes",
        description: null,
        versions: [{ version: "0.3.0", core: ">=0.20.0", admissible: true }],
      },
      {
        name: "triage",
        description: null,
        versions: [{ version: "1.2.0", core: ">=0.20.0", admissible: true }],
      },
    ],
    error: null,
    approval: { single: [] },
  },
  {
    name: "partner",
    index: "https://plugins.partner.example/index.yaml",
    trust: { mode: "key", key_fingerprint: "sha256:9c2e" },
    plugins: [],
    error: "fetch: plugins.partner.example did not answer",
    approval: { single: [] },
  },
];

export const SERVICENOW = installed("servicenow", {
  source: "platform",
  version: "0.1.0",
  default: true,
  installed_by: null,
  latest: "0.2.0",
  contents: {
    agents: ["incident-triager"],
    skills: ["encoded-queries"],
    templates: ["plugin:servicenow/incident-flow"],
    evals: ["incident-triager/triage.yaml"],
    procedures: ["connector.mcp.servicenow"],
    servers: ["servicenow"],
  },
});
export const TRIAGE = installed("triage", {
  latest: "1.2.0",
  contents: {
    agents: ["triage-bot", "triage-lead"],
    skills: ["sizing"],
    templates: [],
    evals: [],
    procedures: [],
    servers: [],
  },
});

export const WAITING: PluginApproval = {
  id: "pa-1",
  action: "install",
  source: "northwind",
  name: "hello",
  version: "1.0.0",
  digest: DIGEST,
  reason: "it brings the server `hello`",
  default: false,
  requested_by: "augustin@acme.dev",
  status: "pending",
  decided_by: null,
  created_at: "2026-10-28T09:00:00Z",
  decided_at: null,
};

export const instance = (
  name: string,
  extra: Partial<PluginServerInstance> = {},
): PluginServerInstance => ({
  name,
  server: "servicenow",
  default: name === "servicenow",
  state: "unconfigured",
  status: "unconfigured",
  last_error: null,
  ...extra,
});
export const DEFAULT_INSTANCE = instance("servicenow");
export const PROFILE: PluginProfile = {
  name: "itsm",
  plugin: "servicenow",
  profile: "servicenow/itsm@1",
  version: 1,
  description: "tickets, whatever the product",
  tools: [{ name: "list_tickets", access: "read", description: null }],
  implementations: [
    {
      plugin: "servicenow",
      server: "servicenow",
      instances: [DEFAULT_INSTANCE],
    },
  ],
};
