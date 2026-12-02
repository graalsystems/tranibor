import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ImportAgent from "@/app/agents/import/page";
import { ApiError } from "@/lib/api";
import type { AgentImportItem, AgentImportPreview } from "@/lib/types";

/** S91-27: the preview lists what a source holds; Create names the pinned commit and the digest. */
const { api, push } = vi.hoisted(() => ({
  api: { previewAgentImport: vi.fn(), applyAgentImport: vi.fn() },
  push: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/agents/import",
  useRouter: () => ({ push }),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: null }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...api } };
});

const SHA = "a".repeat(40);
const AGENT: AgentImportItem = {
  shape: "declarative_agent",
  path: "agents/a.yaml",
  name: "triage",
  gate: "one_administrator",
  why: "text",
  notes: ["names the tool `jira.search`: it stays closed"],
  problem: null,
  ignored: ["access"],
  risk: null,
  content: "sha256:1",
  applicable: true,
};
const PLUGIN: AgentImportItem = {
  ...AGENT,
  shape: "plugin",
  path: "plugin.yaml",
  name: "acme",
  gate: "second_person",
  applicable: false,
  why: "keeps the second person",
  ignored: [],
  notes: [],
};
const PREVIEW: AgentImportPreview = {
  repo: "https://github.com/acme/agents",
  ref: "main",
  sha: SHA,
  path: "",
  digest: "sha256:d",
  items: [AGENT, PLUGIN],
};

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ImportAgent />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText(/Repository URL/), {
    target: { value: "https://github.com/acme/agents" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Read" }));
}

describe("import an agent", () => {
  beforeEach(() => vi.clearAllMocks());

  it("lists the items, offers Create for the agent only, and applies with the commit and digest", async () => {
    api.previewAgentImport.mockResolvedValue(PREVIEW);
    api.applyAgentImport.mockResolvedValue({ slug: "triage" });
    show();
    await screen.findByText(/Computed by the platform, not read: access/);
    expect(
      screen.getByText(/Not created here: keeps the second person/),
    ).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Create" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/agents/triage"));
    const body = api.applyAgentImport.mock.calls[0]?.[1];
    expect(body).toMatchObject({
      sha: SHA,
      digest: "sha256:d",
      item: "agents/a.yaml",
      repo_url: "https://github.com/acme/agents",
    });
    expect(body).not.toHaveProperty("ref");
  });

  it("says a moved source needs a new read and creates nothing", async () => {
    api.previewAgentImport.mockResolvedValue(PREVIEW);
    api.applyAgentImport.mockRejectedValue(
      new ApiError(409, { title: "conflict" }),
    );
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Create" }));
    await screen.findByText(/changed since the preview/);
    expect(push).not.toHaveBeenCalled();
  });
});
