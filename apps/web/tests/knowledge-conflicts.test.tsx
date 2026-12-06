import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { KnowledgeConflictsCard, auditLine } from "@/components/knowledge-conflicts";
import { api } from "@/lib/api";
import type { KnowledgeBase, KnowledgeConflict } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      listKnowledgeConflicts: vi.fn(),
      decideKnowledgeConflict: vi.fn(),
      estimateKnowledgeAudit: vi.fn(),
      startKnowledgeAudit: vi.fn(),
      updateKnowledgeBase: vi.fn(),
    },
  };
});

const base = { slug: "ops", name: "Ops", scope: "org", serving_mode: "index", status: "active", indexed: true } as KnowledgeBase;

const conflict: KnowledgeConflict = {
  id: "c1",
  verdict: "contradiction",
  subject: "Log retention",
  reason: "30 days against one year.",
  model: "fake/judge",
  state: "open",
  a: { document_id: "d1", filename: "short.md", section: "Logging > Retention", quote: "Logs are kept 30 days." },
  b: { document_id: "d2", filename: "long.md", section: "Operations > Retention", quote: "Logs are kept one year." },
  first_seen: "2026-12-01T00:00:00Z",
  last_seen: "2026-12-01T00:00:00Z",
};

function mount(canEdit = true, shown: KnowledgeBase = base) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <KnowledgeConflictsCard org="northwind" slug="ops" base={shown} canEdit={canEdit} onChanged={() => undefined} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listKnowledgeConflicts).mockResolvedValue({
    items: [conflict],
    counts: { open: 1, dismissed: 0, accepted: 0, resolved: 0 },
    precision: null,
  });
});

describe("the conflicts card", () => {
  it("shows both sentences side by side with where they come from", async () => {
    mount();
    const item = await screen.findByTestId("conflict-c1");
    expect(item).toHaveTextContent("short.md § Logging > Retention");
    expect(item).toHaveTextContent("“Logs are kept 30 days.”");
    expect(item).toHaveTextContent("“Logs are kept one year.”");
    expect(screen.getByTestId("knowledge-conflicts")).toHaveTextContent("not a verdict on which document is right");
  });

  it("decides with a reason, never without one", async () => {
    vi.mocked(api.decideKnowledgeConflict).mockResolvedValue({ ...conflict, state: "dismissed" });
    mount();
    await screen.findByTestId("conflict-c1");
    const dismiss = screen.getByRole("button", { name: "Not a conflict" });
    expect(dismiss).toBeDisabled();
    fireEvent.change(screen.getByLabelText("reason"), { target: { value: "different log kinds" } });
    fireEvent.click(dismiss);
    await waitFor(() =>
      expect(api.decideKnowledgeConflict).toHaveBeenCalledWith("northwind", "ops", "c1", {
        state: "dismissed",
        reason: "different log kinds",
      }),
    );
  });

  it("shows the estimate before an audit starts", async () => {
    vi.mocked(api.estimateKnowledgeAudit).mockResolvedValue({
      passages: 10, pairs: 45, left_out: 0, calls: 45, reused: 0, model: "m", price_usd: 0.12, mode: "embedding",
    });
    vi.mocked(api.startKnowledgeAudit).mockResolvedValue(base);
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Audit…" }));
    expect(await screen.findByTestId("audit-estimate")).toHaveTextContent("45 pairs, 45 new judgements, about $0.12.");
    expect(api.startKnowledgeAudit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Start the audit" }));
    await waitFor(() => expect(api.startKnowledgeAudit).toHaveBeenCalledWith("northwind", "ops"));
  });

  it("gives a reader neither decisions nor an audit", async () => {
    mount(false);
    await screen.findByTestId("conflict-c1");
    expect(screen.queryByRole("button", { name: "Not a conflict" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Audit…" })).toBeNull();
  });

  it("asks to index a base that is not", () => {
    mount(true, { ...base, serving_mode: "files", indexed: false });
    expect(screen.getByTestId("conflicts-not-indexed")).toBeInTheDocument();
    expect(api.listKnowledgeConflicts).not.toHaveBeenCalled();
  });
});

describe("auditing after each sync", () => {
  it("is a curator's switch", async () => {
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue({ ...base, audit_after_sync: true });
    mount();
    fireEvent.click(await screen.findByLabelText("audit after each sync"));
    await waitFor(() => expect(api.updateKnowledgeBase).toHaveBeenCalledWith("northwind", "ops", { audit_after_sync: true }));
  });
});

describe("the audit line", () => {
  it("says what the last audit did", () => {
    expect(auditLine(null)).toBe("Never audited.");
    expect(auditLine({ status: "done", pairs: 45, left_out: 3, conflicts: 2, dropped: 1, spent_usd: 0.1 })).toBe(
      "45 pairs judged (3 left out), 2 conflicts, 1 verdict dropped · $0.10.",
    );
    expect(auditLine({ status: "over_budget", pairs: 1, conflicts: 0 })).toBe("Stopped at its budget: 1 pair judged, 0 conflicts.");
  });
});
