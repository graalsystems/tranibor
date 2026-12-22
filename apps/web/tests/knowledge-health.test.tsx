import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { KnowledgeHealthCard, documentsOf, evalLine, lineLabel, lineNote } from "@/components/knowledge-health";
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
    { key: "failed", level: "blocking", label: "Documents whose conversion failed", count: 52, items: [{ id: "1", name: "broken.pdf" }] },
    { key: "stale", level: "improve", label: "Documents past their `stale_after` and still served", count: 0, items: [] },
  ],
  ...extra,
});

const links = { document: (id: string) => `/kb?document=${id}`, place: (place: string) => `/kb?place=${place}` };
const onConvert = vi.fn();

function mount(onIndexed = vi.fn(), canEdit = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <KnowledgeHealthCard org="northwind" slug="ops" base={base} canEdit={canEdit} why="Only curators" onIndexed={onIndexed} links={links} onConvert={onConvert} />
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
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report({ lines: [{ key: "failed", level: "blocking", label: "x", count: 0, items: [] }] }));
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

describe("a line leads to what it counts (S88-23)", () => {
  const scan = {
    id: "d-scan",
    name: "tone-of-voice.pdf",
    error: "the document holds no text (a scanned PDF needs OCR, not supported)",
    source_url: "https://files.example/tone-of-voice.pdf",
    needs_new_file: true,
  };
  const slow = { id: "d-slow", name: "slow.pdf", error: "took longer than 60 s", needs_new_file: false };
  const failed = { key: "failed", level: "blocking" as const, label: "Failed", count: 2, items: [scan, slow] };

  it("a failure says why, opens the document and its original, and offers a retry only where one can work", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report({ lines: [failed] }));
    mount();
    // A short blocking line is open from the start.
    const first = await screen.findByTestId("health-item-d-scan");
    expect(first).toHaveTextContent("Converting it again changes nothing");
    expect(within(first).queryByRole("button", { name: "Convert again" })).toBeNull();
    expect(within(first).getByRole("link", { name: "at the source" })).toHaveAttribute("href", scan.source_url);
    expect(within(first).getByRole("link", { name: "tone-of-voice.pdf" })).toHaveAttribute("href", "/kb?document=d-scan");
    const second = screen.getByTestId("health-item-d-slow");
    expect(second).toHaveTextContent("took longer than 60 s");
    fireEvent.click(within(second).getByRole("button", { name: "Convert again" }));
    expect(onConvert).toHaveBeenCalledWith("d-slow");
    expect(screen.getByRole("link", { name: "Show them in the documents" })).toHaveAttribute("href", "/kb?place=failed");
  });

  it("a reader is offered no retry", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(report({ lines: [failed] }));
    mount(vi.fn(), false);
    await screen.findByTestId("health-item-d-slow");
    expect(screen.queryByRole("button", { name: "Convert again" })).toBeNull();
  });

  it("groups the lines by what they ask, and shows a level it does not know rather than lose it", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(
      report({
        lines: [
          { key: "unsigned", level: "info", label: "Unsigned", count: 100, items: [] },
          failed,
          { key: "from_a_later_api", level: "later" as never, label: "Something new", count: 1, items: [] },
        ],
      }),
    );
    mount();
    expect(await screen.findByTestId("health-level-blocking")).toHaveTextContent("Documents whose conversion failed");
    expect(screen.getByTestId("health-level-info")).toHaveTextContent("100");
    expect(screen.getByTestId("health-level-improve")).toHaveTextContent("Something new");
    const groups = screen.getAllByTestId(/^health-level-/).map((group) => group.dataset.testid);
    expect(groups).toEqual(["health-level-blocking", "health-level-improve", "health-level-info"]);
  });

  it("a source goes to the sources, and a pair of near duplicates leads to either document", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue(
      report({
        lines: [
          { key: "sources_failing", level: "blocking", label: "x", count: 1, items: [{ id: "s-1", name: "Handbook", error: "403" }] },
          { key: "near_duplicates", level: "improve", label: "x", count: 1, items: [{ id: "d-1|d-2", name: "v1.md ≈ v2.md (0.91)" }] },
        ],
      }),
    );
    mount();
    const source = await screen.findByTestId("health-item-s-1");
    expect(within(source).queryByRole("link")).toBeNull();
    expect(source).toHaveTextContent("403");
    expect(screen.getByRole("link", { name: "Go to the sources" })).toHaveAttribute("href", "/kb?place=sources");
    fireEvent.click(screen.getByText(/near duplicates/));
    expect(screen.getByRole("link", { name: "v2.md (0.91)" })).toHaveAttribute("href", "/kb?document=d-2");
  });

  it("a name that only looks like a pair stays one document", () => {
    expect(documentsOf(failed, { id: "d-9", name: "a ≈ b.pdf" })).toEqual([{ id: "d-9", name: "a ≈ b.pdf" }]);
  });
});

describe("the eval sentence", () => {
  it("shows no score for a run that searched an empty index (S88-32)", () => {
    expect(evalLine({ questions: 3, ran_at: "2026-12-18T18:56:28Z", recall: null, outdated: true }, en)).toBe(
      "3 questions, last run while the index held nothing: run it again.",
    );
  });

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
    level: "improve" as const,
    label: "Pairs of documents that are near duplicates (often two versions of one document)",
    count: 1,
    note: "Estimated from MinHash signatures, reported at a similarity of 70% or more.",
  };

  it("is keyed by its code, its note keeps the API's threshold, and an unknown code reads as the API wrote it", async () => {
    await loadCatalogue("fr");
    expect(lineLabel(twins, fr)).toBe("Paires de documents quasi identiques (souvent deux versions d'un même document)"); // lang: fr-ok
    expect(lineNote(twins, fr)).toBe("Estimé à partir des signatures MinHash, signalé à partir d'une similarité de 70 %."); // lang: fr-ok
    expect(lineNote(twins, en)).toBe("Estimated from MinHash signatures, reported at a similarity of 70 % or more.");
    const later = { key: "from_a_later_api", level: "info" as const, label: "Something new", count: 2, note: "Its own note." };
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
