import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ImportAgent from "@/app/agents/import/page";
import { ApiError } from "@/lib/api";
import type { AgentImportItem, AgentImportPreview } from "@/lib/types";

/** S91-27: the preview lists what a source holds; Create names the pinned commit and the digest. */
const { api } = vi.hoisted(() => ({
  api: { previewAgentImport: vi.fn(), applyAgentImportItems: vi.fn() },
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/agents/import",
  useRouter: () => ({ push: vi.fn() }),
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
  outcome: "creates",
};
const PLUGIN: AgentImportItem = {
  ...AGENT,
  shape: "plugin",
  path: "plugin.yaml",
  name: "acme",
  gate: "second_person",
  applicable: false,
  outcome: "listed",
  why: "keeps the second person",
  ignored: [],
  notes: [],
};
const PREVIEW: AgentImportPreview = {
  url: "https://github.com/acme/agents",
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

  it("lists the items, ticks what can be applied, and applies with the commit and digest", async () => {
    api.previewAgentImport.mockResolvedValue(PREVIEW);
    api.applyAgentImportItems.mockResolvedValue({
      created: [
        {
          path: "agents/a.yaml",
          shape: "declarative_agent",
          ref: "triage",
          detail: "created",
        },
      ],
      waiting: [],
      refused: [],
    });
    show();
    await screen.findByText(/Computed by the platform, not read: access/);
    expect(
      screen.getByText(/Not created here: keeps the second person/),
    ).toBeTruthy();
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Apply 1 item" }));
    await screen.findByRole("region", { name: "Created" });
    const body = api.applyAgentImportItems.mock.calls[0]?.[1];
    expect(body).toMatchObject({
      sha: SHA,
      digest: "sha256:d",
      items: ["agents/a.yaml"],
      url: "https://github.com/acme/agents",
    });
    expect(body).not.toHaveProperty("ref");
  });

  it("shows created, waiting and refused apart, each with its reason and who it waits for", async () => {
    api.previewAgentImport.mockResolvedValue(PREVIEW);
    api.applyAgentImportItems.mockResolvedValue({
      created: [
        {
          path: "agents/a.yaml",
          shape: "declarative_agent",
          ref: "triage",
          detail: "created",
        },
      ],
      waiting: [
        {
          path: "plugin.yaml",
          shape: "plugin",
          ref: "acme",
          detail: "install requested",
          waits_for: "a second administrator's approval of the plugin install",
          request: "r1",
        },
      ],
      refused: [
        {
          path: "skills/x",
          shape: "skill",
          ref: null,
          detail: "refused: a script",
        },
      ],
    });
    show();
    fireEvent.click(
      await screen.findByRole("button", { name: "Apply 1 item" }),
    );
    const waiting = await screen.findByRole("region", {
      name: "Waiting for a person",
    });
    expect(waiting.textContent).toMatch(
      /second administrator's approval of the plugin install/,
    );
    expect(screen.getByRole("region", { name: "Refused" }).textContent).toMatch(
      /a script/,
    );
    expect(screen.getByRole("region", { name: "Created" }).textContent).toMatch(
      /triage/,
    );
  });

  it("says a moved source needs a new read and creates nothing", async () => {
    api.previewAgentImport.mockResolvedValue(PREVIEW);
    api.applyAgentImportItems.mockRejectedValue(
      new ApiError(409, { title: "conflict" }),
    );
    show();
    fireEvent.click(
      await screen.findByRole("button", { name: "Apply 1 item" }),
    );
    await screen.findByText(/changed since the preview/);
    expect(screen.queryByRole("region", { name: "Created" })).toBeNull();
  });
});
