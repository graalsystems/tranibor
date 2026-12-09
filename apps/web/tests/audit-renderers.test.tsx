// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { rendererFor } from "@/components/admin/audit/renderers";
import { api } from "@/lib/api";
import type { AuditEntryDetail } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, run: vi.fn(), workItem: vi.fn() } };
});

const entry = (action: string, payload: Record<string, unknown>, extra: Partial<AuditEntryDetail> = {}): AuditEntryDetail =>
  ({
    id: "e1",
    ts: "2026-12-08T10:00:00Z",
    actor_kind: "user",
    actor_id: "u1",
    org: "acme",
    action,
    target_type: null,
    target_id: null,
    payload,
    ...extra,
  }) as AuditEntryDetail;

function show(e: AuditEntryDetail, org: string | null = "acme") {
  const { Body } = rendererFor(e.action);
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Body entry={e} org={org} />
    </QueryClientProvider>,
  );
}

/** Whatever the family, the body ends with the keys it did not headline and the raw payload. */
function expectsTheRest() {
  expect(screen.getByText("Other fields")).toBeInTheDocument();
  expect(screen.getByText("zz_extra")).toBeInTheDocument();
  expect(screen.getByText("kept as is")).toBeInTheDocument();
  expect(screen.getByText("Raw payload (JSON)")).toBeInTheDocument();
}

describe("the entry bodies, by family (ADR 0276)", () => {
  beforeEach(() => {
    vi.mocked(api.run).mockReset();
    vi.mocked(api.workItem).mockReset();
  });

  it("picks the renderer by the action's family and falls back to the generic one", () => {
    expect(rendererFor("org.connector.update").family).toBe("connector");
    expect(rendererFor("member.revoke").family).toBe("member");
    expect(rendererFor("plugin.upgrade").family).toBe("plugin");
    expect(rendererFor("agent.scope").family).toBe("agent");
    expect(rendererFor("workitem.reroute").family).toBe("work");
    expect(rendererFor("token.create").family).toBe("credential");
    expect(rendererFor("egress.rule.update").family).toBe("policy");
    expect(rendererFor("knowledge.grant.set").family).toBe("knowledge");
    expect(rendererFor("workflow.put").family).toBe("project");
    expect(rendererFor("mcp.call").family).toBe("door");
    expect(rendererFor("zz.unknown").family).toBe("other");
  });

  it("connector: shows the change of availability and links to the connector", () => {
    show(
      entry("org.connector.availability", { name: "jira", previous: "projects", availability: "organisation", zz_extra: "kept as is" }),
    );
    expect(screen.getByText("availability")).toBeInTheDocument();
    expect(screen.getByText("projects")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the connector jira" })).toHaveAttribute("href", "/connectors/installed/jira");
    expectsTheRest();
  });

  it("connector: no link for an entry of another organisation", () => {
    show(entry("org.connector.update", { name: "jira" }), "globex");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("member: shows the role and links to the member page", () => {
    show(entry("member.add", { role: "contributor", zz_extra: "kept as is" }, { target_type: "user", target_id: "u-2" }));
    expect(screen.getByText("contributor")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the member" })).toHaveAttribute("href", "/admin/members/u-2");
    expectsTheRest();
  });

  it("plugin: shows the version change, the digest and the lists", () => {
    show(
      entry("plugin.upgrade", {
        previous_version: "0.1.0",
        version: "0.2.0",
        digest: "sha256:0123456789abcdef0123456789abcdef",
        servers: ["jira", "github"],
        zz_extra: "kept as is",
      }),
    );
    expect(screen.getByText("0.2.0")).toBeInTheDocument();
    expect(screen.getByText("sha256:0123456789ab")).toBeInTheDocument();
    expect(screen.getByText("github")).toBeInTheDocument();
    expectsTheRest();
  });

  it("agent: shows before and after as a diff for an object", () => {
    show(entry("agent.scope", { before: { projects: ["a"] }, after: { projects: ["a", "b"] }, zz_extra: "kept as is" }));
    expect(screen.getByText("projects")).toBeInTheDocument();
    expect(screen.getAllByText(/"b"/).length).toBeGreaterThan(0);
    expectsTheRest();
  });

  it("agent: shows a release's channel and percent", () => {
    show(entry("agent.release", { channel: "stable", percent: 25, previous_version: "1", version: "2", zz_extra: "kept as is" }));
    expect(screen.getByText("stable")).toBeInTheDocument();
    expect(screen.getByText("25")).toBeInTheDocument();
    expectsTheRest();
  });

  it("work: finds the project of a run and links to it", async () => {
    vi.mocked(api.run).mockResolvedValue({ project_slug: "billing" } as never);
    show(entry("run.cancel", { reason: "superseded", zz_extra: "kept as is" }, { target_type: "run", target_id: "r-9" }));
    expect(screen.getByText("superseded")).toBeInTheDocument();
    const link = await screen.findByRole("link", { name: "Open the run" });
    expect(link).toHaveAttribute("href", "/p/billing/runs/r-9");
    expect(api.run).toHaveBeenCalledWith("r-9");
    expectsTheRest();
  });

  it("work: links to the work item named by the payload", async () => {
    vi.mocked(api.workItem).mockResolvedValue({ project_slug: "billing" } as never);
    show(entry("workitem.reroute", { from_workflow: "a", to_workflow: "b", work_item_id: "wi-3" }));
    expect(await screen.findByRole("link", { name: "Open the work item" })).toHaveAttribute("href", "/p/billing/items/wi-3");
  });

  it("work: reads nothing for another organisation's entry", async () => {
    show(entry("run.cancel", {}, { target_type: "run", target_id: "r-9" }), "globex");
    await waitFor(() => expect(api.run).not.toHaveBeenCalled());
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("credential: shows scopes and the project, and no secret field exists to show", () => {
    show(entry("token.create", { scopes: ["read", "write"], project: "billing", zz_extra: "kept as is" }));
    expect(screen.getByText("write")).toBeInTheDocument();
    expect(screen.getByText("billing")).toBeInTheDocument();
    expectsTheRest();
  });

  it("policy: shows host and ports and links to the egress rule", () => {
    show(
      entry("egress.rule.update", { host: "api.example.com", before: { ports: [443] }, after: { ports: [443, 8443] }, zz_extra: "kept as is" }, { target_type: "egress_rule", target_id: "r1" }),
    );
    expect(screen.getByText("api.example.com")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the rule" })).toHaveAttribute("href", "/admin/egress/r1");
    expectsTheRest();
  });

  it("knowledge: shows what was added and removed as lists", () => {
    show(entry("knowledge.grant.set", { added: ["hr"], removed: ["legal"], zz_extra: "kept as is" }));
    expect(screen.getByText("hr")).toBeInTheDocument();
    expect(screen.getByText("legal")).toBeInTheDocument();
    expectsTheRest();
  });

  it("project: links a workflow entry to the workflow", () => {
    show(entry("workflow.put", { slug: "billing", name: "triage", version: 3, zz_extra: "kept as is" }));
    expect(screen.getByRole("link", { name: "Open the target" })).toHaveAttribute("href", "/p/billing/workflows/triage");
    expect(screen.getByText("3")).toBeInTheDocument();
    expectsTheRest();
  });

  it("door: shows the client and the tool", () => {
    show(entry("mcp.call", { client: "claude-desktop", tool: "search", write: false, zz_extra: "kept as is" }));
    expect(screen.getByText("claude-desktop")).toBeInTheDocument();
    expect(screen.getByText("search")).toBeInTheDocument();
    expectsTheRest();
  });

  it("an action nobody knows shows every field and the raw JSON", () => {
    show(entry("zz.unknown", { alpha: 1, beta: "two", zz_extra: "kept as is" }));
    expect(screen.getByText("alpha")).toBeInTheDocument();
    expect(screen.getByText("two")).toBeInTheDocument();
    expectsTheRest();
  });
});
