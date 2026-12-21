import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { KnowledgeIndex } from "@/components/knowledge-index";
import { api } from "@/lib/api";
import {
  formatEvalSet,
  parseEvalSet,
  recallLabel,
  searchModeLabel,
} from "@/lib/knowledge";
import type { KnowledgeBase } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      searchKnowledgeBase: vi.fn(),
      putKnowledgeEvalSet: vi.fn(),
      runKnowledgeEval: vi.fn(),
      reindexKnowledgeBase: vi.fn(),
    },
  };
});

const base: KnowledgeBase = {
  slug: "framework",
  name: "Framework",
  scope: "org",
  serving_mode: "index",
  status: "active",
  index: { chunks: 12, documents: 5, mode: "full-text" },
  eval_set: [{ question: "Which TLS version?", expected: ["encryption.docx"] }],
  eval_result: {
    k: 5,
    recall: 0.8,
    mode: "full-text",
    ran_at: "2026-10-12T13:00:00",
    cases: [
      {
        question: "Which TLS version?",
        expected: ["encryption.docx"],
        found: ["encryption.docx"],
        returned: ["encryption.docx"],
      },
    ],
  },
};

describe("the eval set and the search mode, in words", () => {
  it("parses one question per line and writes it back", () => {
    const cases = parseEvalSet(
      "Which TLS? | encryption.docx, policy.pdf\nno pipe here\n | empty",
    );
    expect(cases).toEqual([
      { question: "Which TLS?", expected: ["encryption.docx", "policy.pdf"] },
    ]);
    expect(formatEvalSet(cases)).toBe(
      "Which TLS? | encryption.docx, policy.pdf",
    );
  });

  it("reads and writes the section expected to answer, as a third column", () => {
    const cases = parseEvalSet(
      "Which TLS? | encryption.docx | Encryption > In transit\nWho? | owners.xlsx |  ",
    );
    expect(cases).toEqual([
      {
        question: "Which TLS?",
        expected: ["encryption.docx"],
        section: "Encryption > In transit",
      },
      { question: "Who?", expected: ["owners.xlsx"] },
    ]);
    expect(cases[1]).not.toHaveProperty("section");
    expect(formatEvalSet(cases)).toBe(
      "Which TLS? | encryption.docx | Encryption > In transit\nWho? | owners.xlsx",
    );
  });

  it("says when pgvector is missing, and what was not measured", () => {
    expect(searchModeLabel("full-text")).toContain("pgvector is not installed");
    expect(searchModeLabel("hybrid")).toContain("embeddings");
    expect(recallLabel(0.8)).toBe("80 %");
    expect(recallLabel(null)).toBe("not measured");
  });
});

describe("an index base (S33-03)", () => {
  it("shows its state, its recall@5, and searches with citations", async () => {
    vi.mocked(api.searchKnowledgeBase).mockResolvedValue({
      mode: "full-text",
      hits: [
        {
          knowledge_base: "framework",
          document_id: "d1",
          document: "Encryption standard",
          filename: "encryption.docx",
          heading_path: ["Encryption standard", "In transit"],
          excerpt: "TLS 1.3 is required.",
          score: 0.03,
          status: "draft",
          stale: true,
          status: "draft",
          stale: true,
        },
      ],
    });
    const onChange = vi.fn();
    render(<KnowledgeIndex org="northwind" base={base} onChange={onChange} />);
    expect(screen.getByTestId("knowledge-index-state")).toHaveTextContent(
      "5 document(s) in 12 chunks · full-text only",
    );
    expect(screen.getByTestId("knowledge-recall")).toHaveTextContent(
      "recall@5: 80 %",
    );
    expect(screen.getByTestId("knowledge-recall")).not.toHaveTextContent(
      "first hit right",
    );
    fireEvent.change(screen.getByLabelText("Search the knowledge base"), {
      target: { value: "TLS" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    const hits = await screen.findByTestId("knowledge-hits");
    expect(hits).toHaveTextContent("Encryption standard");
    expect(hits).toHaveTextContent(
      "encryption.docx — Encryption standard > In transit",
    );
    // S88-18: a hit says its document is a draft, and out of date.
    expect(hits).toHaveTextContent("draft · out of date");
    expect(api.searchKnowledgeBase).toHaveBeenCalledWith(
      "northwind",
      "framework",
      "TLS",
    );
  });

  it("says a base embedded by another model waits for a reindex, and a search ranked by words alone (#2854)", async () => {
    vi.mocked(api.searchKnowledgeBase).mockResolvedValue({
      mode: "hybrid",
      hits: [],
      lexical_only: true,
    });
    const stale: KnowledgeBase = {
      ...base,
      index: { chunks: 12, documents: 5, mode: "hybrid", to_reindex: true },
    };
    render(<KnowledgeIndex org="northwind" base={stale} onChange={vi.fn()} />);
    expect(screen.getByTestId("knowledge-to-reindex")).toHaveTextContent(
      "To reindex",
    );
    fireEvent.change(screen.getByLabelText("Search the knowledge base"), {
      target: { value: "TLS" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(
      await screen.findByTestId("knowledge-lexical-only"),
    ).toHaveTextContent("Ranked by words alone");
  });

  it("says nothing of a reindex for a base its model embedded", () => {
    render(<KnowledgeIndex org="northwind" base={base} onChange={vi.fn()} />);
    expect(screen.queryByTestId("knowledge-to-reindex")).toBeNull();
  });

  it("shows the first hit's precision and the sections found, per question", () => {
    const measured: KnowledgeBase = {
      ...base,
      eval_result: {
        ...base.eval_result,
        hit_at_1: 0.5,
        section_recall: 0.25,
        cases: [
          {
            question: "Which TLS version?",
            expected: ["encryption.docx"],
            found: ["encryption.docx"],
            returned: ["encryption.docx"],
            first: "encryption.docx",
            section: "Encryption > In transit",
            section_found: false,
          },
        ],
      },
    };
    render(
      <KnowledgeIndex org="northwind" base={measured} onChange={vi.fn()} />,
    );
    const recall = screen.getByTestId("knowledge-recall");
    expect(recall).toHaveTextContent("first hit right: 50 %");
    expect(recall).toHaveTextContent("right section: 25 %");
    expect(
      screen.getByText(/§ Encryption > In transit \(not found\)/),
    ).toBeInTheDocument();
  });

  it("saves the eval set and measures recall", async () => {
    vi.mocked(api.putKnowledgeEvalSet).mockResolvedValue(base);
    vi.mocked(api.runKnowledgeEval).mockResolvedValue(base);
    render(<KnowledgeIndex org="northwind" base={base} onChange={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Eval set"), {
      target: { value: "Who owns backups? | owners.xlsx" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.putKnowledgeEvalSet).toHaveBeenCalledWith(
        "northwind",
        "framework",
        [{ question: "Who owns backups?", expected: ["owners.xlsx"] }],
      ),
    );
    fireEvent.click(screen.getByRole("button", { name: "Measure recall" }));
    await waitFor(() =>
      expect(api.runKnowledgeEval).toHaveBeenCalledWith(
        "northwind",
        "framework",
      ),
    );
  });
});

describe("a document the index refused (#3370)", () => {
  it("warns that the embedding model is not allowed, and how many documents are not indexed", () => {
    const refused: KnowledgeBase = {
      ...base,
      index: {
        chunks: 0,
        documents: 0,
        mode: "hybrid",
        embedding_refusal:
          "the model `platform/embed` is not enabled for the usage `embed`",
      },
      documents_by_status: { index_failed: 2 },
    };
    render(
      <KnowledgeIndex org="northwind" base={refused} onChange={vi.fn()} />,
    );
    expect(screen.getByTestId("knowledge-embedding-refused")).toHaveTextContent(
      "not enabled for the usage `embed`",
    );
    expect(screen.getByTestId("knowledge-index-failed")).toHaveTextContent(
      "2 document(s) could not be indexed",
    );
  });

  it("says nothing of the sort for a base that embeds and indexed everything", () => {
    render(<KnowledgeIndex org="northwind" base={base} onChange={vi.fn()} />);
    expect(screen.queryByTestId("knowledge-embedding-refused")).toBeNull();
    expect(screen.queryByTestId("knowledge-index-failed")).toBeNull();
    expect(screen.queryByTestId("knowledge-no-passages")).toBeNull();
  });

  it("says an eval of a base without passages measures nothing", () => {
    const empty: KnowledgeBase = {
      ...base,
      eval_result: {
        ...base.eval_result,
        recall: 0,
        passages: 0,
        index_failed: 1,
      },
    };
    render(<KnowledgeIndex org="northwind" base={empty} onChange={vi.fn()} />);
    expect(screen.getByTestId("knowledge-no-passages")).toHaveTextContent(
      "holds no passages",
    );
  });
});
