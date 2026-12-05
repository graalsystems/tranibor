import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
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
      connectorTypes: vi.fn().mockResolvedValue([]),
      workflowCatalogue: vi.fn().mockResolvedValue([]),
      createProject: vi.fn().mockResolvedValue({ id: "p1", slug: "tranibor" }),
      putConnector: vi.fn().mockResolvedValue({}),
      provision: vi.fn(),
      adoptWorkflow: vi.fn(),
    },
  };
});

function open() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <NewProjectPage />
    </QueryClientProvider>,
  );
}

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
const next = () => fireEvent.click(screen.getByRole("button", { name: "Next" }));

/** Up to the project step of a software project, the primary given. */
function toProjectStep() {
  fireEvent.click(screen.getByLabelText(/^Software/));
  next();
  type("Identifier (slug)", "tranibor");
  type("Repository", "graalsystems/tranibor");
}

describe("creating a project with several repositories (ADR 0124)", () => {
  it("sends the other repositories, named, beside the primary", async () => {
    open();
    toProjectStep();
    const add = screen.getByRole("button", { name: "Add a repository" });
    fireEvent.click(add);
    fireEvent.click(add);
    type("URL of repository 2", "graalsystems/tranibor-agents");
    type("Name of repository 2", "agents");
    // A name left blank is the URL's last segment.
    type("URL of repository 3", "https://github.com/graalsystems/tranibor-ee.git");
    next();
    next();
    expect(screen.getByTestId("summary")).toHaveTextContent("agents, tranibor-ee");
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() => expect(api.createProject).toHaveBeenCalled());
    const config = (vi.mocked(api.createProject).mock.calls[0]![1] as { config: unknown }).config as {
      delivery: { repo: { url: string }; repositories: unknown[] };
    };
    expect(config.delivery.repo.url).toBe("https://github.com/graalsystems/tranibor.git");
    expect(config.delivery.repositories).toEqual([
      { name: "agents", url: "https://github.com/graalsystems/tranibor-agents.git" },
      { name: "tranibor-ee", url: "https://github.com/graalsystems/tranibor-ee.git" },
    ]);
  });

  it("refuses two repositories of one name, or of one URL", () => {
    open();
    toProjectStep();
    const add = screen.getByRole("button", { name: "Add a repository" });
    fireEvent.click(add);
    fireEvent.click(add);
    type("URL of repository 2", "acme/billing");
    type("URL of repository 3", "acme/other");
    type("Name of repository 3", "billing");
    expect(screen.getByText(/Two repositories are named billing/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();

    type("Name of repository 3", "other");
    type("URL of repository 3", "https://github.com/ACME/billing.git");
    expect(screen.getByText(/same URL/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();

    type("URL of repository 3", "acme/other");
    expect(screen.getByRole("button", { name: "Next" })).toBeEnabled();
  });
});
