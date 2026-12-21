import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { KnowledgeHealthCard, evalLine } from "@/components/knowledge-health";
import { api } from "@/lib/api";
import type { KnowledgeBase, KnowledgeHealth } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, getKnowledgeHealth: vi.fn() } };
});

const base = { slug: "ops", name: "Ops", scope: "org", serving_mode: "files", status: "active", indexed: false } as KnowledgeBase;

const report = (extra: Partial<KnowledgeHealth> = {}): KnowledgeHealth => ({
  computed_at: "2026-12-01T00:00:00Z",
  documents: 3,
  ready: 2,
  indexed: false,
  chunks: 0,
  eval: { questions: 2, ran_at: "2026-11-01T00:00:00Z", recall: 0.5, hit_at_1: 0.25, outdated: true },
  lines: [
    { key: "failed", label: "Documents whose conversion failed", count: 52, items: [{ id: "1", name: "broken.pdf" }] },
    { key: "stale", label: "Documents past their `stale_after` and still served", count: 0, items: [] },
  ],
  ...extra,
});

function mount(onIndexed = vi.fn(), canEdit = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <KnowledgeHealthCard org="northwind" slug="ops" base={base} canEdit={canEdit} why="Only curators" onIndexed={onIndexed} />
    </QueryClientProvider>,
  );
  return onIndexed;
}

beforeEach(() => vi.clearAllMocks());

describe("the health card", () => {
  it("shows a defect with its count, opens on what it counts, and folds the clean lines", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report());
    mount();
    const failed = await screen.findByTestId("health-failed");
    expect(failed).toHaveTextContent("52");
    expect(screen.queryByTestId("health-stale")).toBeNull();
    fireEvent.click(screen.getByText("Documents whose conversion failed"));
    expect(failed).toHaveTextContent("broken.pdf");
    expect(failed).toHaveTextContent("… and 51 more");
    expect(screen.getByTestId("knowledge-health")).not.toHaveTextContent(/score\s*[:=]|\/\s*100/i);
  });

  it("says when nothing is to fix", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report({ lines: [{ key: "failed", label: "x", count: 0, items: [] }] }));
    mount();
    expect(await screen.findByTestId("health-clean")).toHaveTextContent("Nothing to fix among the 1 checks.");
  });

  it("indexes a files base on demand, and only for who may edit", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report());
    const onIndexed = mount();
    fireEvent.click(await screen.findByLabelText("index this base"));
    await waitFor(() => expect(onIndexed).toHaveBeenCalledWith(true));
  });

  it("keeps the toggle closed to a reader", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report());
    mount(vi.fn(), false);
    expect(await screen.findByLabelText("index this base")).toBeDisabled();
  });
});

describe("the eval sentence", () => {
  it("says what was measured and when it no longer measures this corpus", () => {
    expect(evalLine(report().eval)).toBe("2 questions: recall@5 50 %, first hit 25 %. The documents changed since: run it again.");
    expect(evalLine({ questions: 0 })).toMatch(/No eval set/);
    expect(evalLine({ questions: 1 })).toBe("1 question, never run.");
  });
});
