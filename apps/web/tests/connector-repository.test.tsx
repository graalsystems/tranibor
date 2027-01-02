import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConnectorForm } from "@/components/project-settings/connector-form";
import {
  coveredRepositories,
  githubName,
  proposedConfig,
  repositoryFromProject,
  usedConfig,
} from "@/lib/connector-repository";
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
    api: {
      ...real.api,
      githubStatus: vi.fn(async () => ({
        configured: true,
        installations: [
          { id: 1, account_login: "acme", suspended: false, claimed: true },
        ],
      })),
      // The App was given `acme/app` and not `acme/agents`.
      githubRepositories: vi.fn(async (_org: string, q = "") => ({
        items: ["acme/app"]
          .filter((name) => name.includes(q))
          .map((full_name) => ({
            full_name,
            private: true,
            installation_id: 1,
          })),
        meta: { next_cursor: null, has_more: false },
      })),
    },
  };
});

const type = (name: string, properties: Record<string, unknown>) =>
  ({
    kind: "scm",
    type: name,
    display: name,
    available: true,
    config_schema: { type: "object", properties },
    capabilities: [],
    secret_fields: [],
    pooled_fields: [],
  }) as unknown as ConnectorType;
const GITHUB = type("github", {
  repo: {
    type: "string",
    format: "github-repo",
    "x-from-project": "delivery.repo.url",
    "x-covers": "delivery.repositories",
  },
  merge_queue: { type: "boolean", default: true },
});
const GITLAB = type("gitlab", {
  base_url: { type: "string" },
  project: { type: "string" },
});

const project = (url: string, others: string[] = []) =>
  ({
    delivery: {
      repo: { url },
      repositories: others.map((u, i) => ({ name: `r${i}`, url: u })),
    },
  }) as never;
const THREE = project("https://github.com/acme/app.git", [
  "https://github.com/acme/agents",
  "https://github.com/globex/deploy.git",
]);

function form(
  types: ConnectorType[],
  config: never,
  actuel?: Record<string, unknown>,
) {
  const onSave = vi.fn(async () => undefined);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ConnectorForm
        types={types}
        project={{ slug: "app", config }}
        actuel={
          actuel
            ? ({
                kind: "scm",
                type: types[0]!.type,
                config: actuel,
                secrets: [],
              } as never)
            : undefined
        }
        onSave={onSave}
        onSecret={async () => undefined}
        onClearSecret={async () => undefined}
      />
    </QueryClientProvider>,
  );
  return onSave;
}
const save = () =>
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
const sent = (onSave: ReturnType<typeof form>) =>
  (onSave.mock.calls as unknown as [{ config: unknown }][])[0]![0].config;

describe("a connector's repository is its project's (ADR 0298)", () => {
  it("lists the project's repositories with what the App sees, and asks for none", async () => {
    const onSave = form([GITHUB], THREE);
    const list = screen.getByTestId("project-repositories");
    for (const name of ["acme/app", "acme/agents", "globex/deploy"])
      expect(list).toHaveTextContent(name);
    await waitFor(() => expect(list).toHaveTextContent("visible to the App"));
    expect(list).toHaveTextContent(
      "not among the repositories the App was given",
    );
    expect(list).toHaveTextContent(/not installed on globex/);
    expect(
      screen.getByRole("link", { name: /Change the project's repositories/ }),
    ).toHaveAttribute("href", "/p/app/settings/general");
    expect(screen.queryByTestId("github-repo-field")).toBeNull();
    save();
    expect(sent(onSave)).toEqual({});
  });

  it("drops a copy of the project's repository at the next save", () => {
    const onSave = form([GITHUB], THREE, {
      repo: "Acme/App",
      merge_queue: false,
    });
    expect(screen.getByTestId("project-repositories")).toBeInTheDocument();
    save();
    expect(sent(onSave)).toEqual({ merge_queue: false });
  });

  it("keeps a repository of its own, and lets one be chosen", () => {
    form([GITHUB], THREE, { repo: "acme/elsewhere" });
    expect(screen.queryByTestId("project-repositories")).toBeNull();
    expect(screen.getByTestId("github-repo-field")).toHaveTextContent(
      "acme/elsewhere",
    );
  });

  it("opens the picker when another repository is asked for", () => {
    form([GITHUB], THREE);
    fireEvent.click(
      screen.getByRole("button", { name: /Use another repository/ }),
    );
    expect(screen.getByTestId("github-repo-field")).toBeInTheDocument();
  });

  it("proposes a GitLab project's address from the project's URL", () => {
    const onSave = form(
      [GITLAB],
      project("https://git.example.com/group/sub/app.git"),
    );
    save();
    expect(sent(onSave)).toEqual({
      base_url: "https://git.example.com",
      project: "group/sub/app",
    });
  });
});

describe("what the project says of a repository", () => {
  it("reads only an https GitHub URL", () => {
    expect(githubName("https://github.com/acme/app.git")).toBe("acme/app");
    expect(githubName("https://github.com.evil.example/acme/app")).toBeNull();
    expect(githubName("git@github.com:acme/app.git")).toBeNull();
    expect(
      repositoryFromProject(
        GITHUB.config_schema as never,
        project("https://gitlab.com/acme/app"),
      ),
    ).toBeNull();
    expect(
      repositoryFromProject(GITHUB.config_schema as never, undefined),
    ).toBeNull();
  });

  it("fills what is used, not a connector on another host", () => {
    expect(usedConfig(GITHUB, {}, THREE)).toEqual({ repo: "acme/app" });
    expect(usedConfig(GITHUB, { repo: "x/y" }, THREE)).toEqual({ repo: "x/y" });
    expect(usedConfig(GITHUB, { api_url: "https://ghe" }, THREE)).toEqual({
      api_url: "https://ghe",
    });
  });

  it("splits an Azure Repos URL, and proposes nothing from a GitHub one", () => {
    const azure = project("https://dev.azure.com/acme/My%20Team/_git/app");
    expect(proposedConfig("azure-repos", azure)).toEqual({
      base_url: "https://dev.azure.com/acme",
      project: "My Team",
      repository: "app",
    });
    expect(proposedConfig("azure-pipelines", azure)).toEqual({
      base_url: "https://dev.azure.com/acme",
      project: "My Team",
    });
    expect(proposedConfig("gitlab", azure)).toEqual({});
    expect(proposedConfig("gitlab", THREE)).toEqual({});
  });

  it("covers the primary then the others, each once, when the connector follows the project", () => {
    const from = repositoryFromProject(
      GITHUB.config_schema as never,
      project("https://github.com/acme/app.git", [
        "https://github.com/ACME/app",
        "https://github.com/acme/agents",
        "https://github.com/Acme/Agents",
      ]),
    );
    expect(coveredRepositories(from, {})).toEqual(["acme/app", "acme/agents"]);
    expect(coveredRepositories(from, { repo: "ACME/app" })).toEqual([
      "acme/app",
      "acme/agents",
    ]);
  });

  it("covers nothing listed for an own repository, another host, or no GitHub project", () => {
    const from = repositoryFromProject(GITHUB.config_schema as never, THREE);
    expect(coveredRepositories(from, { repo: "x/y" })).toEqual([]);
    expect(coveredRepositories(from, { api_url: "https://ghe" })).toEqual([]);
    expect(coveredRepositories(null, {})).toEqual([]);
  });
});
