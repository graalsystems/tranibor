import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { KnowledgeHealthCard, evalLine, lineLabel, lineNote } from "@/components/knowledge-health";
import { api } from "@/lib/api";
import { LOCALE_KEY, loadCatalogue, translate, type MessageKey } from "@/lib/i18n";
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

const en = (key: MessageKey, values?: Record<string, string | number>) => translate("en", key, values);
const fr = (key: MessageKey, values?: Record<string, string | number>) => translate("fr", key, values);

beforeEach(() => vi.clearAllMocks());
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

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
    expect(evalLine(report().eval, en)).toBe("2 questions: recall@5 50 %, first hit 25 %. The documents changed since: run it again.");
    expect(evalLine({ questions: 0 }, en)).toMatch(/No eval set/);
    expect(evalLine({ questions: 1 }, en)).toBe("1 question, never run.");
  });

  it("reads in French", async () => {
    await loadCatalogue("fr");
    expect(evalLine(report().eval, fr)).toBe(
      "2 questions : rappel@5 50 %, premier résultat 25 %. Les documents ont changé depuis : relancez-le.", // lang: fr-ok
    );
    expect(evalLine({ questions: 1 }, fr)).toBe("1 question, jamais lancé."); // lang: fr-ok
  });
});

describe("a line in the reader's language", () => {
  const twins = {
    key: "near_duplicates",
    label: "Pairs of documents that are near duplicates (often two versions of one document)",
    count: 1,
    note: "Estimated from MinHash signatures, reported at a similarity of 70% or more.",
  };

  it("is keyed by its code, its note keeps the API's threshold, and an unknown code reads as the API wrote it", async () => {
    await loadCatalogue("fr");
    expect(lineLabel(twins, fr)).toBe("Paires de documents quasi identiques (souvent deux versions d'un même document)"); // lang: fr-ok
    expect(lineNote(twins, fr)).toBe("Estimé à partir des signatures MinHash, signalé à partir d'une similarité de 70 %."); // lang: fr-ok
    expect(lineNote(twins, en)).toBe("Estimated from MinHash signatures, reported at a similarity of 70 % or more.");
    const later = { key: "from_a_later_api", label: "Something new", count: 2, note: "Its own note." };
    expect(lineLabel(later, fr)).toBe("Something new");
    expect(lineNote(later, fr)).toBe("Its own note.");
  });

  it("translates the whole card in French", async () => {
    await loadCatalogue("fr");
    window.localStorage.setItem(LOCALE_KEY, "fr");
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report());
    mount();
    const failed = await screen.findByTestId("health-failed");
    const card = screen.getByTestId("knowledge-health");
    expect(card).toHaveTextContent("Il n'y a pas de note globale"); // lang: fr-ok
    fireEvent.click(screen.getByText("Documents dont la conversion a échoué")); // lang: fr-ok
    expect(failed).toHaveTextContent("… et 51 de plus"); // lang: fr-ok
    expect(card).toHaveTextContent("Sans défaut : documents au-delà de leur `stale_after` et toujours servis."); // lang: fr-ok
    expect(screen.getByTestId("health-eval")).toHaveTextContent("Évaluation : 2 questions : rappel@5 50 %"); // lang: fr-ok
    expect(screen.getByLabelText("indexer cette base")).toBeInTheDocument(); // lang: fr-ok
    expect(card).not.toHaveTextContent(/Documents whose|Clean:|Eval:/);
  });
});
