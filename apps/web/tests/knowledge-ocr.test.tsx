import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  KnowledgeDocumentOcrLine,
  KnowledgeOcr,
  pageRanges,
} from "@/components/knowledge-ocr";
import { api } from "@/lib/api";
import type { KnowledgeBase, KnowledgeDocument } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      usableModels: vi.fn(),
      estimateKnowledgeOcr: vi.fn(),
      updateKnowledgeBase: vi.fn(),
      convertKnowledgeDocument: vi.fn(),
    },
  };
});

const base: KnowledgeBase = {
  slug: "brand",
  name: "Brand",
  scope: "org",
  serving_mode: "index",
  status: "active",
  ocr: {
    enabled: false,
    model: "local/tesseract",
    max_pages_per_document: 200,
    max_usd_per_month: 5,
    languages: ["eng", "fra"],
  },
};

const scanned = {
  id: "d1",
  filename: "deck.pdf",
  status: "ready",
  ocr: {
    total_pages: 7,
    pages: [1, 2, 3, 5].map((page) => ({
      page,
      model: "local/tesseract",
      version: "5.3.0",
    })),
    unread_pages: [4],
    cost_usd: 0,
    model_override: null,
  },
} as unknown as KnowledgeDocument;

beforeEach(() => {
  vi.mocked(api.usableModels).mockResolvedValue([
    { model_name: "openrouter/vision", display_name: "Vision" },
  ]);
});

describe("OCR on a base (ADR 0354)", () => {
  it("writes pages as ranges", () => {
    expect(pageRanges([5, 1, 2, 3, 9])).toBe("1-3, 5, 9");
    expect(pageRanges([])).toBe("");
  });

  it("offers the local model and the catalogue's OCR models, estimates, then turns OCR on", async () => {
    vi.mocked(api.estimateKnowledgeOcr).mockResolvedValue({
      model: "openrouter/vision",
      documents: 2,
      pages: 9,
      pages_cached: 1,
      pages_over_cap: 0,
      cost_usd: 0.0312,
    });
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue(base);
    const onChange = vi.fn();
    render(
      <KnowledgeOcr org="acme" base={base} canEdit onChange={onChange} />,
    );
    expect(api.usableModels).toHaveBeenCalledWith("acme", { usage: "ocr" });
    const model = screen.getByLabelText("Model");
    await waitFor(() =>
      expect(
        screen.getByRole("option", { name: "openrouter/vision" }),
      ).toBeInTheDocument(),
    );
    fireEvent.change(model, { target: { value: "openrouter/vision" } });
    expect(screen.getByText(/A gateway model: paid/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Estimate" }));
    expect(await screen.findByTestId("knowledge-ocr-estimate")).toHaveTextContent(
      "9 pages to read in 2 documents with openrouter/vision (1 already read, 0 past the cap): about $0.03.",
    );
    expect(api.estimateKnowledgeOcr).toHaveBeenCalledWith(
      "acme",
      "brand",
      "openrouter/vision",
    );
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Save OCR" }));
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    expect(api.updateKnowledgeBase).toHaveBeenCalledWith("acme", "brand", {
      ocr: {
        enabled: true,
        model: "openrouter/vision",
        max_pages_per_document: 200,
        max_usd_per_month: 5,
      },
    });
  });

  it("says nothing for an external base, which reads no file", () => {
    const { container } = render(
      <KnowledgeOcr
        org="acme"
        base={{ ...base, ocr: null }}
        canEdit
        onChange={vi.fn()}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("lets a reader see the setting without changing it", () => {
    render(
      <KnowledgeOcr org="acme" base={base} canEdit={false} onChange={vi.fn()} />,
    );
    expect(screen.getByRole("checkbox")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save OCR" })).toBeNull();
  });
});

describe("what OCR did for a document", () => {
  it("names the pages read, by which model, and those left unread", () => {
    render(
      <KnowledgeDocumentOcrLine
        org="acme"
        slug="brand"
        document={scanned}
        canEdit={false}
        onChange={vi.fn()}
      />,
    );
    const line = screen.getByTestId("knowledge-document-ocr");
    expect(line).toHaveTextContent(
      "Pages 1-3, 5 of 7 read by OCR (local/tesseract 5.3.0), not taken from the file.",
    );
    expect(line).toHaveTextContent("Pages 4 hold no text layer");
    expect(screen.queryByRole("button", { name: "Read again" })).toBeNull();
  });

  it("reads a document again with another model, and back with the base's", async () => {
    vi.mocked(api.convertKnowledgeDocument).mockResolvedValue(scanned);
    const onChange = vi.fn();
    const { rerender } = render(
      <KnowledgeDocumentOcrLine
        org="acme"
        slug="brand"
        document={scanned}
        canEdit
        onChange={onChange}
      />,
    );
    const again = screen.getByRole("button", { name: "Read again" });
    expect(again).toBeDisabled(); // nothing chosen yet
    await waitFor(() =>
      expect(
        screen.getByRole("option", { name: "openrouter/vision" }),
      ).toBeInTheDocument(),
    );
    fireEvent.change(screen.getByLabelText("Read the pages again with"), {
      target: { value: "openrouter/vision" },
    });
    fireEvent.click(again);
    await waitFor(() => expect(onChange).toHaveBeenCalled());
    expect(api.convertKnowledgeDocument).toHaveBeenCalledWith(
      "acme",
      "brand",
      "d1",
      { ocr_model: "openrouter/vision" },
    );
    const overridden = {
      ...scanned,
      ocr: { ...scanned.ocr!, model_override: "openrouter/vision" },
    } as KnowledgeDocument;
    rerender(
      <KnowledgeDocumentOcrLine
        key="again"
        org="acme"
        slug="brand"
        document={overridden}
        canEdit
        onChange={onChange}
      />,
    );
    fireEvent.change(screen.getByLabelText("Read the pages again with"), {
      target: { value: "" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Read again" }));
    await waitFor(() =>
      expect(api.convertKnowledgeDocument).toHaveBeenLastCalledWith(
        "acme",
        "brand",
        "d1",
        { ocr_model: null },
      ),
    );
  });
});
