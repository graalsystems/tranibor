import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KnowledgeBasePage from "@/app/knowledge/[slug]/page";
import { tabsOf } from "@/components/knowledge-base-view";
import { api } from "@/lib/api";
import type { KnowledgeBase, KnowledgeDocument } from "@/lib/types";
import { documentsServer, pageOf } from "./page";

// The owner request of 2026-12-22 on /knowledge/brand: the name and the description could not be edited,
// and the page was one long scroll. The page is now a header (name, description, Edit) and tabs.

const query = vi.hoisted(() => ({ current: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/knowledge/brand",
  useSearchParams: () => query.current,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("next/dynamic", () => ({
  default: () =>
    function KnowledgeIndexStub() {
      return <div data-testid="knowledge-index-panel" />;
    },
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      knowledgeBase: vi.fn(),
      knowledgeDocuments: vi.fn(),
      knowledgeDocument: vi.fn(),
      updateKnowledgeBase: vi.fn(),
      getKnowledgeHealth: vi.fn(),
      listKnowledgeConflicts: vi.fn(),
      orgConnectors: vi.fn(),
      members: vi.fn(),
      projects: vi.fn(),
    },
  };
});

const doc = (id: string): KnowledgeDocument => ({
  id,
  filename: `${id}.md`,
  title: `Document ${id}`,
  mime: "text/markdown",
  size_bytes: 2048,
  digest: `sha256:${id}`,
  source: "upload",
  status: "ready",
});

const brand: KnowledgeBase = {
  slug: "brand",
  name: "Brand",
  description: "How we write and draw.",
  scope: "org",
  projects: [],
  groups: [],
  serving_mode: "files",
  status: "active",
  document_count: 2,
  documents_by_status: { ready: 2 },
  documents: [doc("a"), doc("b")],
  sources: [],
  restricted: false,
  can: { edit: true, distill: true, share: true, archive: true, widen: true },
  my_role: "owner",
  grants: [],
  used_by: [],
};

async function show(value: KnowledgeBase, tab?: string) {
  query.current = new URLSearchParams(tab ? { tab } : {});
  vi.mocked(api.knowledgeBase).mockResolvedValue(value);
  vi.mocked(api.knowledgeDocuments).mockImplementation(
    documentsServer(value.documents ?? []),
  );
  await act(async () => {
    render(
      <QueryClientProvider
        client={
          new QueryClient({ defaultOptions: { queries: { retry: false } } })
        }
      >
        <Suspense fallback="…">
          <KnowledgeBasePage params={Promise.resolve({ slug: value.slug })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
  return screen.findByTestId("knowledge-tabs");
}

const tabNames = (tabs: HTMLElement) =>
  within(tabs)
    .getAllByRole("link")
    .map((link) => link.textContent);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([]));
  vi.mocked(api.members).mockResolvedValue({
    items: [],
    meta: { has_more: false, next_cursor: null },
  });
  vi.mocked(api.projects).mockResolvedValue({ items: [] } as never);
  vi.mocked(api.listKnowledgeConflicts).mockResolvedValue(pageOf([]) as never);
  vi.mocked(api.getKnowledgeHealth).mockResolvedValue({
    computed_at: "2026-12-01T00:00:00Z",
    documents: 0,
    ready: 0,
    indexed: false,
    chunks: 0,
    eval: { questions: 0 },
    lines: [],
  });
});

describe("the page is in tabs, not one long scroll", () => {
  it("offers the tabs the base has: an index only to an index base, two to an external one", () => {
    expect(tabsOf(brand)).toEqual([
      "overview",
      "documents",
      "sources",
      "quality",
      "access",
    ]);
    expect(tabsOf({ ...brand, serving_mode: "index" })).toContain("index");
    expect(tabsOf({ ...brand, index_backend: "external" })).toEqual([
      "overview",
      "access",
    ]);
  });

  it("names each tab in the address, counts the documents, and marks the open one", async () => {
    const tabs = await show(brand);
    expect(tabNames(tabs)).toEqual([
      "Overview",
      "Documents2",
      "Sources0",
      "Quality",
      "Access",
    ]);
    expect(
      within(tabs).getByRole("link", { name: "Overview" }),
    ).toHaveAttribute("aria-current", "page");
    expect(
      within(tabs).getByRole("link", { name: /Documents/ }),
    ).toHaveAttribute("href", "/knowledge/brand?tab=documents");
    expect(
      within(tabs).getByRole("link", { name: /Documents/ }),
    ).not.toHaveAttribute("aria-current");
  });

  it("opens on the overview: who uses it and how runs read it, without the documents or the access", async () => {
    await show(brand);
    expect(screen.getByTestId("knowledge-used-by")).toBeInTheDocument();
    expect(screen.getByTestId("knowledge-serving")).toBeInTheDocument();
    expect(screen.queryByTestId("knowledge-documents")).toBeNull();
    expect(screen.queryByTestId("knowledge-access")).toBeNull();
    expect(screen.getByTestId("knowledge-status")).toBeInTheDocument();
  });

  it("?tab=documents shows the documents alone, the banner and the header still above", async () => {
    const tabs = await show(brand, "documents");
    expect(
      await screen.findByTestId("knowledge-documents"),
    ).toBeInTheDocument();
    expect(
      within(tabs).getByRole("link", { name: /Documents/ }),
    ).toHaveAttribute("aria-current", "page");
    expect(screen.queryByTestId("knowledge-serving")).toBeNull();
    expect(screen.getByTestId("knowledge-status")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Brand" })).toBeInTheDocument();
  });

  it("each other tab holds its own section", async () => {
    await show(brand, "access");
    expect(screen.getByTestId("knowledge-access")).toBeInTheDocument();
    expect(screen.queryByTestId("knowledge-used-by")).toBeNull();
  });

  it("an unknown tab, or one the base does not have, opens the overview", async () => {
    await show(brand, "index");
    expect(screen.getByTestId("knowledge-serving")).toBeInTheDocument();
    expect(screen.queryByTestId("knowledge-index-panel")).toBeNull();
  });

  it("an index base has its Index tab", async () => {
    await show({ ...brand, serving_mode: "index" }, "index");
    expect(screen.getByTestId("knowledge-index-panel")).toBeInTheDocument();
  });

  it("a document opens in a drawer beside the list, not at the bottom of the page", async () => {
    vi.mocked(api.knowledgeDocument).mockResolvedValue({
      ...doc("a"),
      markdown: "# A\n\nThe words.",
    });
    await show(brand, "documents");
    fireEvent.click(await screen.findByRole("button", { name: "Document a" }));
    const drawer = await screen.findByRole("dialog");
    expect(
      await within(drawer).findByTestId("knowledge-markdown"),
    ).toHaveTextContent("The words.");
    fireEvent.click(within(drawer).getByRole("button", { name: "Close" }));
    await waitFor(() =>
      expect(screen.queryByTestId("knowledge-markdown")).toBeNull(),
    );
  });
});

describe("the base's name and description are edited on its page", () => {
  it("shows the description under the name, and an Edit button to whoever may edit", async () => {
    await show(brand);
    expect(screen.getByTestId("knowledge-description")).toHaveTextContent(
      "How we write and draw.",
    );
    expect(
      screen.getByRole("button", { name: "Edit details" }),
    ).toBeInTheDocument();
  });

  it("a reader sees no Edit button", async () => {
    await show({
      ...brand,
      can: { ...brand.can!, edit: false },
      cannot_reason: "Viewers read only.",
    });
    expect(screen.queryByRole("button", { name: "Edit details" })).toBeNull();
  });

  it("saves the new name, and an emptied description as null so it is removed", async () => {
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue({
      ...brand,
      name: "Brand book",
      description: null,
    });
    await show(brand);
    fireEvent.click(screen.getByRole("button", { name: "Edit details" }));
    const form = screen.getByRole("form", { name: "Edit details" });
    expect(
      within(form).getByText("Its address, brand, does not change."),
    ).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText("Name"), {
      target: { value: "  Brand book " },
    });
    fireEvent.change(within(form).getByLabelText("Description"), {
      target: { value: "   " },
    });
    vi.mocked(api.knowledgeBase).mockResolvedValue({
      ...brand,
      name: "Brand book",
      description: null,
    });
    await act(async () => {
      fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    });
    expect(api.updateKnowledgeBase).toHaveBeenCalledWith("northwind", "brand", {
      name: "Brand book",
      description: null,
    });
    expect(
      await screen.findByRole("heading", { name: "Brand book" }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("knowledge-description")).toHaveTextContent(
      "No description.",
    );
    expect(screen.queryByRole("form", { name: "Edit details" })).toBeNull();
  });

  it("a blank name cannot be saved, and Cancel leaves the base as it was", async () => {
    await show(brand);
    fireEvent.click(screen.getByRole("button", { name: "Edit details" }));
    const form = screen.getByRole("form", { name: "Edit details" });
    fireEvent.change(within(form).getByLabelText("Name"), {
      target: { value: "  " },
    });
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(within(form).getByRole("button", { name: "Cancel" }));
    expect(api.updateKnowledgeBase).not.toHaveBeenCalled();
    expect(screen.getByTestId("knowledge-description")).toHaveTextContent(
      "How we write and draw.",
    );
  });

  it("says the server's refusal in the form, which stays open", async () => {
    vi.mocked(api.updateKnowledgeBase).mockRejectedValue(
      new Error("editors and owners change it"),
    );
    await show(brand);
    fireEvent.click(screen.getByRole("button", { name: "Edit details" }));
    const form = screen.getByRole("form", { name: "Edit details" });
    await act(async () => {
      fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    });
    expect(
      await within(form).findByText("editors and owners change it"),
    ).toBeInTheDocument();
  });
});
