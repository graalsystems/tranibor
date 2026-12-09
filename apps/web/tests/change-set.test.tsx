import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { describe, expect, it, vi } from "vitest";
import WorkItemPage from "@/app/p/[slug]/items/[id]/page";
import { api } from "@/lib/api";
import { changeRequestsOf } from "@/lib/neutral-names";
import type { WorkItemDto } from "@/lib/types";
import { journeyInProgress } from "@/mocks/journey";

/**
 * A ticket's scope and change set (S58-16, ADR 0275 §10): the page says which repositories the ticket works
 * on and lists one pull request per repository it changed; nobody picks a repository there.
 */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/p/platform/items/w1",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItem: vi.fn(),
      project: vi.fn(),
      me: vi.fn().mockResolvedValue({ id: "u1", email: "lea@acme.dev", display_name: "Léa", memberships: [{ org: "acme", role: "maintainer" }] }),
      timeline: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      handOffs: vi.fn().mockResolvedValue([]),
      runs: vi.fn().mockResolvedValue([]),
      connectors: vi.fn().mockResolvedValue([]),
      artifacts: vi.fn().mockResolvedValue([]),
      journey: vi.fn(),
      workflowNamed: vi.fn().mockResolvedValue(null),
      action: vi.fn(),
    },
  };
});
vi.mock("@/lib/sse", () => ({ useEventStream: () => ({ events: [], connected: false, error: null }) }));

const params = Object.assign(Promise.resolve({ slug: "platform", id: "w1" }), {
  status: "fulfilled",
  value: { slug: "platform", id: "w1" },
});

const repo = (name: string) => ({ name, url: `https://github.com/acme/${name}.git`, default_branch: "main" });
function projectOf(count: number) {
  const names = ["api", "web", "docs"].slice(0, count) as [string, ...string[]];
  return {
    id: "p", slug: "platform", org: "acme", name: "Platform", status: "active", template_ref: null,
    config: { slug: "platform", org: "acme", delivery: { repo: repo(names[0]), repositories: names.slice(1).map(repo) } },
  };
}

const member = (workspace: string, state: "open" | "merged" | "closed") => ({
  workspace, state, ref: "fix/rounding", url: `https://github.com/acme/${workspace}/pull/${workspace === "api" ? 7 : 8}`,
});
const base = {
  id: "w1", project_slug: "platform", tracker_key: "OPS-7", title: "Round the totals", state: "pr_open",
  workflow_name: "hotfix", workflow_version: 1, created_at: "2026-11-03T10:00:00Z", totals: {}, fields: {},
  workspace: "api", workspace_fixed: false,
} as unknown as WorkItemDto;

function ticket(item: Partial<WorkItemDto>, repositories = 2) {
  vi.mocked(api.workItem).mockResolvedValue({ ...base, ...item } as WorkItemDto);
  vi.mocked(api.project).mockResolvedValue(projectOf(repositories) as never);
  vi.mocked(api.journey).mockResolvedValue(journeyInProgress(Date.parse("2026-11-04T12:00:00Z")));
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>
        <WorkItemPage params={params} />
      </Suspense>
    </QueryClientProvider>,
  );
}

describe("a ticket's repositories", () => {
  it("never offers to pick one, even to a person who may control the ticket", async () => {
    ticket({ workspaces: ["api", "web"] });
    expect(await screen.findByTestId("ticket-scope")).toBeInTheDocument();
    expect(screen.queryByLabelText("Repository")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Set the repository" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("ticket-repository")).not.toBeInTheDocument();
  });

  it("says 'All N repositories' when the whole project is in scope", async () => {
    ticket({ workspaces: ["api", "web", "docs"] }, 3);
    expect(await screen.findByTestId("ticket-scope")).toHaveTextContent("All 3 repositories");
  });

  it("names the repositories when the ticket is narrowed", async () => {
    ticket({ workspaces: ["web", "docs"] }, 3);
    expect(await screen.findByTestId("ticket-scope")).toHaveTextContent("web, docs");
  });

  it("says nothing of the scope for a project with one repository", async () => {
    ticket({ workspaces: ["api"] }, 1);
    await screen.findByText("Round the totals");
    await waitFor(() => expect(api.project).toHaveBeenCalled());
    expect(screen.queryByTestId("ticket-scope")).not.toBeInTheDocument();
    expect(screen.queryByTestId("ticket-change-set")).not.toBeInTheDocument();
  });
});

describe("a ticket's change set", () => {
  it("lists one pull request per repository, with its state", async () => {
    ticket({
      workspaces: ["api", "web"],
      change_set: [member("api", "merged"), member("web", "open")],
      change_set_state: "open",
    });
    const set = await screen.findByTestId("ticket-change-set");
    const entries = within(within(set).getByRole("list")).getAllByRole("listitem");
    expect(entries).toHaveLength(2);
    expect(entries[0]).toHaveTextContent("api");
    expect(entries[0]).toHaveTextContent("merged");
    expect(entries[1]).toHaveTextContent("web");
    expect(entries[1]).toHaveTextContent("open");
    const link = within(entries[1]!).getByRole("link", { name: /Pull request of web/ });
    expect(link).toHaveAttribute("href", "https://github.com/acme/web/pull/8");
    expect(within(set).queryByRole("status")).not.toBeInTheDocument();
  });

  it("warns, in plain words, when it is only partly merged", async () => {
    ticket({
      workspaces: ["api", "web"],
      change_set: [member("api", "merged"), member("web", "open")],
      change_set_state: "partially_merged",
    });
    const warning = await within(await screen.findByTestId("ticket-change-set")).findByRole("status");
    expect(warning).toHaveTextContent("Partly merged");
    expect(warning).toHaveTextContent("What is merged stays merged");
  });

  it("shows every change_request link of a ticket without a change set", async () => {
    ticket({
      links: [
        { rel: "change_request", url: "https://github.com/acme/api/pull/7" },
        { rel: "issue", url: "https://example.test/issue/1" },
        { rel: "change_request", url: "https://github.com/acme/web/pull/8" },
      ],
    });
    expect(await screen.findByText("github.com/acme/api/pull/7")).toBeInTheDocument();
    expect(screen.getByText("github.com/acme/web/pull/8")).toBeInTheDocument();
    expect(screen.queryByText("example.test/issue/1")).not.toBeInTheDocument();
  });
});

describe("changeRequestsOf", () => {
  it("keeps every change_request link, in order", () => {
    expect(
      changeRequestsOf({
        links: [
          { rel: "change_request", url: "a" },
          { rel: "doc", url: "x" },
          { rel: "change_request", url: "b" },
        ],
      }),
    ).toEqual(["a", "b"]);
    expect(changeRequestsOf(null)).toEqual([]);
  });
});
