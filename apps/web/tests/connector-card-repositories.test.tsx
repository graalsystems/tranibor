import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConnectorCard } from "@/components/project-settings/connector-card";
import { api } from "@/lib/api";
import { LOCALE_KEY, setLocale, translate } from "@/lib/i18n";
import { loadCatalogue } from "@/lib/i18n/core";
import { en } from "@/lib/i18n/en";
import type { ConnectorType } from "@/lib/types";

vi.mock("@/components/procedures/procedure-panel", () => ({
  ProcedurePanel: () => null,
  useProcedure: () => ({ data: undefined }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, githubStatus: vi.fn(), githubRepositories: vi.fn() },
  };
});

const SEEN = new Set<string>();

function app(configured = true) {
  vi.mocked(api.githubStatus).mockResolvedValue({
    configured,
    installations: [
      { id: 1, account_login: "acme", suspended: false, claimed: true },
    ],
  } as never);
  vi.mocked(api.githubRepositories).mockImplementation((async (
    _org: string,
    q = "",
  ) => ({
    items: [...SEEN]
      .filter((name) => name.toLowerCase().includes(q.toLowerCase()))
      .map((full_name) => ({ full_name, private: true, installation_id: 1 })),
    meta: { next_cursor: null, has_more: false },
  })) as never);
}

beforeEach(() => {
  SEEN.clear();
  app();
});
afterEach(cleanup);

const schema = {
  type: "object",
  properties: {
    repo: {
      type: "string",
      "x-from-project": "delivery.repo.url",
      "x-covers": "delivery.repositories",
    },
  },
};
const type = (name: string, kind = "scm") =>
  ({
    kind,
    type: name,
    display: name,
    available: true,
    config_schema: schema,
    capabilities: [],
    secret_fields: [],
    pooled_fields: [],
  }) as unknown as ConnectorType;

const url = (name: string) => `https://github.com/${name}.git`;
const project = (primary: string, others: string[] = []) => ({
  slug: "app",
  config: {
    delivery: {
      repo: { url: url(primary) },
      repositories: others.map((o, i) => ({ name: `r${i}`, url: url(o) })),
    },
  } as never,
});

function card(
  config: Record<string, unknown>,
  on: ReturnType<typeof project>,
  kindType = "github",
) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <ul>
        <ConnectorCard
          kind="scm"
          actuel={
            {
              kind: "scm",
              type: kindType,
              config,
              secrets: [],
              status: "active",
            } as never
          }
          types={[type(kindType)]}
          project={on}
          onSave={async () => undefined}
          onSecret={async () => undefined}
          onClearSecret={async () => undefined}
          onTest={async () => undefined}
        />
      </ul>
    </QueryClientProvider>,
  );
}

const list = () => screen.findByTestId("covered-repositories");
const names = (ul: HTMLElement) =>
  within(ul)
    .getAllByRole("listitem")
    .map((li) => li.querySelector(".font-mono")?.textContent);

describe("the Source code card, several repositories", () => {
  it("shows exactly today's card for one repository", async () => {
    SEEN.add("acme/app");
    card({}, project("acme/app"));
    expect(await screen.findByTestId("github-via")).toHaveTextContent(
      "via the Tranibor App on acme",
    );
    expect(screen.getByText("acme/app")).toBeTruthy();
    expect(screen.queryByTestId("covered-repositories")).toBeNull();
    expect(screen.queryByText("Primary")).toBeNull();
    expect(screen.queryByText(/and \d+ more/)).toBeNull();
  });

  it("lists every repository, the primary first and marked", async () => {
    ["acme/app", "acme/agents", "acme/ee"].forEach((n) => SEEN.add(n));
    card({}, project("acme/app", ["acme/agents", "acme/ee"]));
    const ul = await list();
    expect(names(ul)).toEqual(["acme/app", "acme/agents", "acme/ee"]);
    expect(
      within(within(ul).getAllByRole("listitem")[0]!).getByText("Primary"),
    ).toBeTruthy();
    expect(screen.getAllByText("Primary")).toHaveLength(1);
    expect(await screen.findAllByText("visible to the App")).toHaveLength(3);
    expect(screen.queryByText(/not among/)).toBeNull();
    expect(screen.queryByText(/not installed/i)).toBeNull();
  });

  it("names a repository the App does not see", async () => {
    ["acme/app", "acme/ee"].forEach((n) => SEEN.add(n));
    card({}, project("acme/app", ["acme/agents", "acme/ee"]));
    const ul = await list();
    const row = (await within(ul).findByText("acme/agents")).closest("li")!;
    expect(
      await within(row).findByText(/not among the repositories/),
    ).toBeTruthy();
    expect(screen.getAllByText(/not among the repositories/)).toHaveLength(1);
  });

  it("says an owner has no installation, and offers to install, for another repository", async () => {
    SEEN.add("acme/app");
    card({}, project("acme/app", ["globex/deploy"]));
    const ul = await list();
    const row = (await within(ul).findByText("globex/deploy")).closest("li")!;
    expect(
      await within(row).findByText(/not installed on globex/),
    ).toBeTruthy();
    expect(within(row).getByRole("button")).toBeTruthy();
  });

  it("says it of the primary too", async () => {
    card({}, project("globex/app", ["acme/agents"]));
    const ul = await list();
    const row = (await within(ul).findByText("globex/app")).closest("li")!;
    expect(
      await within(row).findByText(/not installed on globex/),
    ).toBeTruthy();
  });

  it("folds past three, keeps a problem in view, and opens on demand", async () => {
    const others = ["b", "c", "d", "e", "f", "g", "h"].map((n) => `acme/${n}`);
    ["acme/app", ...others].forEach((n) => SEEN.add(n));
    SEEN.delete("acme/g"); // the 7th repository is not seen
    card({}, project("acme/app", others));
    const more = await screen.findByRole("button", { name: "and 5 more" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    const ul = await list();
    // The problem row is shown without clicking, and counted.
    expect(await within(ul).findByText("acme/g")).toBeTruthy();
    expect(await screen.findByText("1 need attention")).toBeTruthy();
    expect(names(ul)).toHaveLength(3);
    expect(names(ul)[0]).toBe("acme/g");
    fireEvent.click(screen.getByRole("button", { name: /and \d+ more/ }));
    expect(names(ul)).toHaveLength(8);
    expect(screen.getByRole("button", { name: "Show fewer" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("keeps the project's order when all is well, whatever the count", async () => {
    const others = ["b", "c", "d", "e"].map((n) => `acme/${n}`);
    ["acme/app", ...others].forEach((n) => SEEN.add(n));
    card({}, project("acme/app", others));
    const ul = await list();
    expect(names(ul)).toEqual(["acme/app", "acme/b", "acme/c"]);
    expect(screen.getByRole("button", { name: "and 2 more" })).toBeTruthy();
    expect(screen.queryByText(/need attention/)).toBeNull();
  });

  it("lists a repository once, whatever its case, or when it is the primary's", async () => {
    ["acme/app", "acme/agents"].forEach((n) => SEEN.add(n));
    card({}, project("acme/app", ["ACME/app", "acme/agents", "Acme/Agents"]));
    expect(names(await list())).toEqual(["acme/app", "acme/agents"]);
  });

  it("lists nothing more for a connector that names its own repository, or another host", async () => {
    SEEN.add("acme/app");
    card({ repo: "acme/own" }, project("acme/app", ["acme/agents"]));
    expect(await screen.findByText("acme/own")).toBeTruthy();
    expect(screen.queryByTestId("covered-repositories")).toBeNull();
    cleanup();
    card(
      { api_url: "https://ghe.example" },
      project("acme/app", ["acme/agents"]),
    );
    expect(screen.queryByTestId("covered-repositories")).toBeNull();
  });

  it("says nothing of the App when it is not configured", async () => {
    app(false);
    card({}, project("acme/app", ["acme/agents"]));
    const ul = await list();
    await new Promise((r) => setTimeout(r, 20));
    expect(names(ul)).toEqual(["acme/app", "acme/agents"]);
    expect(
      within(ul).queryByText(/visible|not among|not installed/),
    ).toBeNull();
    expect(api.githubRepositories).not.toHaveBeenCalled();
  });

  it("shows no state for a type that is not GitHub", async () => {
    card({}, project("acme/app", ["acme/agents"]), "gitea");
    const ul = await list();
    await new Promise((r) => setTimeout(r, 20));
    expect(
      within(ul).queryByText(/visible|not among|not installed/),
    ).toBeNull();
    expect(api.githubRepositories).not.toHaveBeenCalled();
  });
});

describe("in French", () => {
  beforeEach(async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    setLocale("fr");
    await loadCatalogue("fr");
  });
  afterEach(() => {
    setLocale("en");
    window.localStorage.removeItem(LOCALE_KEY);
  });

  it("says every new text in French", async () => {
    const others = ["b", "c", "d", "e"].map((n) => `acme/${n}`);
    ["acme/app", "acme/c", "acme/d", "acme/e"].forEach((n) => SEEN.add(n));
    card({}, project("acme/app", others));
    const fr = (
      key: keyof typeof en,
      values?: Record<string, string | number>,
    ) => translate("fr", key, values);
    await list();
    expect(screen.getByText(fr("project.connectorCard.primary"))).toBeTruthy();
    expect(
      await screen.findByText(
        fr("project.connectorCard.needAttention", { count: 1 }),
      ),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", {
        name: fr("project.connectorCard.andMore", { count: 2 }),
      }),
    ).toBeTruthy();
    expect(
      screen.getByRole("list", {
        name: fr("project.connectorCard.repositories"),
      }),
    ).toBeTruthy();
    expect(fr("project.connectorCard.primary")).not.toBe("Primary");
  });
});
