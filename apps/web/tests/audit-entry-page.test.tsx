// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuditEntryResult, AuditEntryView } from "@/components/admin/audit/audit-entry-view";
import { adminGroups, adminTrail, sectionOf } from "@/components/shell/navigation";
import { ApiError, api } from "@/lib/api";
import type { AuditEntryDetail } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, auditEntry: vi.fn() } };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/admin/audit/x" }));

const ID = "01a25b4d-a11c-7614-b87a-69fc671160de";
const entry = (extra: Partial<AuditEntryDetail> = {}): AuditEntryDetail => ({
  id: ID,
  ts: "2026-12-08T10:12:00Z",
  org: "acme",
  actor_id: "u-1",
  actor_kind: "user",
  actor_email: "lea@acme.dev",
  actor_name: "Léa Martin",
  action: "member.add",
  target_type: "user",
  target_id: "u-2",
  payload: { role: "contributor", request_id: "req-1" },
  integrity: null,
  ...extra,
});

/** A read that failed, drawn directly: a mock that rejects fails the runner's test, though the query catches it. */
function showResult(error: unknown) {
  render(
    <AuditEntryResult
      org="acme"
      read={{ data: undefined, error, fetchStatus: "idle", refetch: () => undefined }}
    />,
  );
}

function show(org: string | null = "acme", client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  render(
    <QueryClientProvider client={client}>
      <AuditEntryView id={ID} org={org} />
    </QueryClientProvider>,
  );
}

const integrity = (content: boolean, link: boolean) => ({
  seq: 7,
  prev_hash: "a".repeat(64),
  hash: "b".repeat(64),
  content_matches: content,
  links_to_previous: link,
});

describe("one audit entry's page (ADR 0276)", () => {
  beforeEach(() => vi.mocked(api.auditEntry).mockReset());

  it("shows the facts every entry has, then the body of its action", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry());
    show();
    expect(await screen.findByText(ID)).toBeInTheDocument();
    expect(api.auditEntry).toHaveBeenCalledWith(ID);
    expect(screen.getByRole("heading", { name: "Members and sign-ins · Add" })).toBeInTheDocument();
    expect(screen.getByText("Léa Martin")).toBeInTheDocument();
    expect(screen.getByText("lea@acme.dev")).toBeInTheDocument();
    expect(screen.getByText("member.add")).toBeInTheDocument();
    expect(screen.getByText("contributor")).toBeInTheDocument();
    expect(screen.getAllByText("req-1").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Copy" }).length).toBeGreaterThan(1);
    // The administration's layout draws the trail: a second one named "Breadcrumb" broke axe's landmark-unique.
    expect(screen.queryByRole("navigation", { name: "Breadcrumb" })).toBeNull();
  });

  it("is a page of the Audit section: the entry stays current, the trail names it by its short id", () => {
    const groups = adminGroups([]);
    const path = `/admin/audit/${ID}`;
    const section = sectionOf(path, groups);
    expect(section?.href).toBe("/admin/audit");
    const trail = adminTrail(path, section);
    expect(trail[0]).toEqual({ href: "/admin/audit", label: "Audit" });
    render(<>{trail[1]?.label}</>);
    expect(screen.getByText("01a25b4d")).toBeInTheDocument();
  });

  it("links the actor and the target to the member pages only inside the session's organisation", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry());
    show("acme");
    expect(await screen.findByRole("link", { name: "Léa Martin" })).toHaveAttribute("href", "/admin/members/u-1");
    expect(screen.getByRole("link", { name: "Open the target" })).toHaveAttribute("href", "/admin/members/u-2");
  });

  it("links nothing when the entry is of another organisation than the session's", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry({ org: "globex" }));
    show("acme");
    await screen.findByText(ID);
    expect(screen.queryByRole("link", { name: "Léa Martin" })).toBeNull();
    expect(screen.queryByRole("link", { name: /Open the (target|member)/ })).toBeNull();
  });

  it("says an entry outside the chain is not chained", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry({ integrity: null }));
    show();
    expect(await screen.findByText(/Not chained/)).toBeInTheDocument();
  });

  it("says both checks hold for an intact entry", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry({ integrity: integrity(true, true) }));
    show();
    expect(await screen.findByText("Content matches its hash")).toBeInTheDocument();
    expect(screen.getByText("Links to the previous entry")).toBeInTheDocument();
    expect(screen.getByText("#7")).toBeInTheDocument();
    expect(screen.getByText(/tranibor-admin audit verify/)).toBeInTheDocument();
  });

  it("says so when the content no longer gives its hash, or the link is broken", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry({ integrity: integrity(false, false) }));
    show();
    expect(await screen.findByText("Content no longer matches its hash")).toBeInTheDocument();
    expect(screen.getByText("Does not link to the previous entry")).toBeInTheDocument();
  });

  it("shows the outcome the payload carries", async () => {
    vi.mocked(api.auditEntry).mockResolvedValue(entry({ payload: { ok: false } }));
    show();
    expect(await screen.findByText("Failed")).toBeInTheDocument();
  });

  it("says 'not found' for a 404, which is also an entry of another organisation", () => {
    showResult(new ApiError(404, { title: "Not found" } as never));
    expect(screen.getByText("Entry not found")).toBeInTheDocument();
    expect(screen.getByText(/not one you may read/)).toBeInTheDocument();
  });

  it("shows another failure as an error, not as 'not found'", () => {
    showResult(new ApiError(500, { title: "Boom", detail: "database down" } as never));
    expect(screen.getByText(/database down/)).toBeInTheDocument();
    expect(screen.queryByText("Entry not found")).toBeNull();
  });
});
