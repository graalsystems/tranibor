import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NewProjectPage from "@/app/projects/new/page";
import { api } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      templates: vi.fn().mockResolvedValue([]),
      connectorTypes: vi.fn(),
      workflowCatalogue: vi.fn().mockResolvedValue([]),
      createProject: vi.fn().mockResolvedValue({ id: "p1", slug: "platform" }),
      putConnector: vi.fn().mockResolvedValue({}),
      provision: vi.fn(),
      adoptWorkflow: vi.fn(),
      githubStatus: vi.fn(async () => ({
        configured: true,
        installations: [{ id: 1, account_login: "acme", suspended: false, claimed: true }],
      })),
      githubRepositories: vi.fn(async (_org: string, q = "") => ({
        items: ["acme/platform", "acme/platform-agents"]
          .filter((name) => name.includes(q))
          .map((full_name) => ({ full_name, private: true, installation_id: 1 })),
        meta: { next_cursor: null, has_more: false },
      })),
    },
  };
});

const TRACKER = {
  kind: "tracker",
  type: "github-issues",
  display: "GitHub Issues",
  config_schema: {
    type: "object",
    properties: { repo: { type: "string", format: "github-repo", "x-from-project": "delivery.repo.url" } },
  },
  capabilities: [],
  secret_fields: [],
};

function open() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <NewProjectPage />
    </QueryClientProvider>,
  );
}
const next = () => fireEvent.click(screen.getByRole("button", { name: "Next" }));
const pick = async (name: RegExp) => fireEvent.click(await screen.findByRole("button", { name }));

async function toProjectStep() {
  fireEvent.click(screen.getByLabelText(/^Software/));
  next();
  fireEvent.change(screen.getByLabelText("Identifier (slug)"), { target: { value: "platform" } });
  await screen.findByRole("searchbox", { name: "Repository" });
}

beforeEach(() => {
  vi.mocked(api.createProject).mockClear();
  vi.mocked(api.putConnector).mockClear();
  vi.mocked(api.connectorTypes).mockResolvedValue([TRACKER] as never);
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/projects/new");
});

describe("repositories are picked while the project is created (ADR 0298)", () => {
  it("picks the primary and another one, then says GitHub comes with the project", async () => {
    open();
    await toProjectStep();
    await pick(/^acme\/platform ?private/);
    expect(screen.getByTestId("repository-chosen")).toHaveTextContent("https://github.com/acme/platform.git");
    expect(screen.queryByRole("searchbox")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Add a repository" }));
    await screen.findByRole("searchbox", { name: "URL of repository 2" });
    expect(screen.queryByText(/^Expected:/)).toBeNull();
    await pick(/^acme\/platform-agents/);
    next();
    next();
    expect(screen.getByTestId("summary")).toHaveTextContent("GitHub, connected with the project");
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createProject).toHaveBeenCalled());
    const { config } = vi.mocked(api.createProject).mock.calls[0]![1] as {
      config: { delivery: { repo: { url: string }; repositories: unknown[] } };
    };
    expect(config.delivery.repo.url).toBe("https://github.com/acme/platform.git");
    expect(config.delivery.repositories).toEqual([
      { name: "platform-agents", url: "https://github.com/acme/platform-agents.git" },
    ]);
  });

  it("typing keeps the field open, and an account without the App is said, with the way to install it", async () => {
    open();
    await toProjectStep();
    fireEvent.click(screen.getByRole("button", { name: /^Enter a URL/ }));
    const typed = screen.getByRole("textbox", { name: "Repository" });
    fireEvent.change(typed, { target: { value: "https://github.com/globex/app" } });
    expect(screen.getByRole("textbox", { name: "Repository" })).toHaveValue("https://github.com/globex/app");
    expect(screen.getByRole("status")).toHaveTextContent("not installed on globex");
    expect(within(screen.getByRole("status")).getByRole("button", { name: "Install on GitHub" })).toBeEnabled();
    next();
    next();
    expect(screen.getByTestId("summary")).toHaveTextContent("To connect in the project settings");
  });

  it("a short name is refused, since it names no forge; a GitLab URL is kept as it is", async () => {
    open();
    await toProjectStep();
    fireEvent.click(screen.getByRole("button", { name: /^Enter a URL/ }));
    const field = screen.getByRole("textbox", { name: "Repository" });
    fireEvent.change(field, { target: { value: "acme/platform" } });
    expect(screen.getByText(/^Expected: the full URL/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    fireEvent.change(field, { target: { value: "https://gitlab.com/acme/platform.git" } });
    expect(screen.queryByRole("status")).toBeNull();
    next();
    next();
    expect(screen.getByTestId("summary")).toHaveTextContent("https://gitlab.com/acme/platform.git");
    expect(screen.getByTestId("summary")).toHaveTextContent("To connect in the project settings");
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createProject).toHaveBeenCalled());
    const { config } = vi.mocked(api.createProject).mock.calls[0]![1] as {
      config: { delivery: { repo: { url: string } } };
    };
    expect(config.delivery.repo.url).toBe("https://gitlab.com/acme/platform.git");
  });

  it("gives the form back after GitHub, and only then", async () => {
    open();
    await toProjectStep();
    await pick(/^acme\/platform ?private/);
    fireEvent(window, new Event("pagehide"));
    cleanup();

    window.history.replaceState(null, "", "/projects/new?github=claimed");
    open();
    expect(await screen.findByLabelText("Identifier (slug)")).toHaveValue("platform");
    expect(await screen.findByTestId("repository-chosen")).toHaveTextContent("acme/platform");
    fireEvent(window, new Event("pagehide"));
    cleanup();

    window.history.replaceState(null, "", "/projects/new");
    open();
    expect(screen.getByLabelText(/^Software/)).not.toBeChecked();
  });

  it("GitHub Issues takes the project's repository, under the type the API knows", async () => {
    open();
    await toProjectStep();
    await pick(/^acme\/platform ?private/);
    next();
    fireEvent.change(screen.getByLabelText("Tracker (where tickets come from)"), {
      target: { value: "github-issues" },
    });
    expect(await screen.findByTestId("project-repositories")).toHaveTextContent("acme/platform");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByTestId("tracker-settings-kept");
    next();
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() =>
      expect(api.putConnector).toHaveBeenCalledWith(
        "p1",
        "tracker",
        expect.objectContaining({ type: "github-issues", config: {} }),
      ),
    );
  });
});
