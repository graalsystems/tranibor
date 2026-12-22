import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KnowledgeBasePage from "@/app/knowledge/[slug]/page";
import { DOCUMENTS_PAGE, linksOf } from "@/components/knowledge-base-view";
import { KnowledgeDocuments } from "@/components/knowledge-documents";
import { api } from "@/lib/api";
import {
  SERVING_MODES,
  baseHealth,
  indexLine,
  okfBadge,
  readersLabel,
  servedRunsLabel,
} from "@/lib/knowledge";
import type {
  KnowledgeBase,
  KnowledgeDocument,
  KnowledgeSource,
} from "@/lib/types";
import { documentsServer, pageOf } from "./page";

// The page is in tabs (OR-1222-knowledge-page): a test opens the one it reads with `show(base, tab)`.
const query = vi.hoisted(() => ({ current: new URLSearchParams() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/knowledge/handbook",
  useSearchParams: () => query.current,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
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
      getKnowledgeHealth: vi.fn(),
      listKnowledgeConflicts: vi.fn(),
      orgConnectors: vi.fn(),
      members: vi.fn(),
      projects: vi.fn(),
      exportKnowledgeBase: vi.fn(),
    },
  };
});

const doc = (
  id: string,
  status: KnowledgeDocument["status"],
  extra: Partial<KnowledgeDocument> = {},
): KnowledgeDocument => ({
  id,
  filename: `${id}.md`,
  title: `Document ${id}`,
  mime: "text/markdown",
  size_bytes: 2048,
  digest: `sha256:${id}`,
  source: "upload",
  status,
  ...extra,
});

const source = (extra: Partial<KnowledgeSource> = {}): KnowledgeSource => ({
  id: "src-1",
  kind: "web",
  name: "Public handbook",
  connector: null,
  config: { url: "https://example.com/handbook" },
  interval_minutes: 60,
  status: "idle",
  last_synced_at: "2026-11-01T08:00:00Z",
  last_summary: { added: 1 },
  document_count: 1,
  ...extra,
});

const base: KnowledgeBase = {
  slug: "handbook",
  name: "Handbook",
  scope: "org",
  projects: [],
  groups: [],
  serving_mode: "files",
  status: "active",
  document_count: 2,
  documents_by_status: { ready: 2 },
  documents: [doc("a", "ready"), doc("b", "ready")],
  sources: [],
  restricted: false,
  can: { edit: true, distill: true, share: true, archive: true, widen: true },
  my_role: "owner",
  grants: [],
  used_by: [],
};

async function show(
  value: KnowledgeBase,
  tab?: string,
  search: string = tab ? `tab=${tab}` : "",
) {
  query.current = new URLSearchParams(search);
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
  return screen.findByTestId("knowledge-status");
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([]));
  vi.mocked(api.members).mockResolvedValue({
    items: [],
    meta: { has_more: false, next_cursor: null },
  });
  vi.mocked(api.projects).mockResolvedValue({ items: [] } as never);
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

describe("whether the base can be used now", () => {
  it("is ready when every document is converted and no source failed", () => {
    expect(baseHealth(base)).toMatchObject({
      state: "ready",
      tone: "ok",
      title: "Ready",
    });
    expect(baseHealth({ ...base, serving_mode: "index" }).detail).toMatch(
      /searched as an index/,
    );
  });

  it("is converting while documents wait or convert, with how many are ready out of all", () => {
    const health = baseHealth({
      ...base,
      documents_by_status: { ready: 3, pending: 1, converting: 1 },
    });
    expect(health).toMatchObject({
      state: "converting",
      tone: "running",
      title: "Converting: 3 of 5 documents ready",
    });
    expect(health.progress).toEqual({ done: 3, total: 5 });
    expect(health.detail).toMatch(/3 ready documents are served/);
    expect(
      baseHealth({ ...base, sources: [source({ status: "syncing" })] }),
    ).toMatchObject({
      state: "converting",
      title: "Syncing Public handbook",
    });
  });

  it("needs attention for a failed document or a source whose sync failed, worst first", () => {
    const failed = baseHealth({
      ...base,
      documents_by_status: { ready: 2, failed: 1, converting: 1 },
    });
    expect(failed).toMatchObject({
      state: "attention",
      tone: "danger",
      title: "Needs attention",
    });
    expect(failed.detail).toMatch(
      /^1 document failed to convert\. The 2 ready documents are served/,
    );
    const broken = baseHealth({
      ...base,
      sources: [source({ status: "failed", last_error: "401" })],
    });
    expect(broken.detail).toMatch(
      /1 source failed to sync \(Public handbook\)/,
    );
  });

  it("is empty with the next step, and archived serves nothing", () => {
    expect(baseHealth({ ...base, documents_by_status: {} })).toMatchObject({
      state: "empty",
      tone: "neutral",
    });
    expect(baseHealth({ ...base, documents_by_status: {} }).detail).toMatch(
      /upload files or add a source/,
    );
    expect(baseHealth({ ...base, status: "archived" })).toMatchObject({
      state: "archived",
      title: "Archived",
    });
  });

  it("the page opens on the banner, in the state's colour, with a progress bar while converting", async () => {
    const banner = await show({
      ...base,
      documents_by_status: { ready: 1, converting: 1 },
      documents: [doc("a", "ready"), doc("b", "converting")],
    });
    expect(banner).toHaveAttribute("data-state", "converting");
    expect(banner.className).toContain("bg-running-soft");
    expect(
      within(banner).getByTestId("knowledge-status-title"),
    ).toHaveTextContent("Converting: 1 of 2 documents ready");
    expect(within(banner).getByRole("progressbar")).toHaveAttribute(
      "aria-valuenow",
      "1",
    );
  });

  it("reads the same from a listing, which counts its sources without naming them (S88-23)", () => {
    const listed = { ...base, sources: undefined };
    expect(baseHealth({ ...listed, sources_failing: 2 })).toMatchObject({
      state: "attention",
      tone: "danger",
    });
    expect(baseHealth({ ...listed, sources_failing: 2 }).detail).toMatch(
      /^2 sources failing\./,
    );
    expect(baseHealth({ ...listed, sources_overdue: 1 }).detail).toMatch(
      /^1 source late\./,
    );
    expect(baseHealth({ ...listed, conflicts_open: 1 })).toMatchObject({
      state: "attention",
      tone: "warn",
      title: "To settle",
    });
    expect(baseHealth({ ...listed, conflicts_open: 0 })).toMatchObject({
      state: "ready",
    });
  });

  it("four measures at the top of the overview lead to what they measure, and none is a score (S88-23)", async () => {
    vi.mocked(api.getKnowledgeHealth).mockResolvedValue({
      computed_at: "2026-12-22T00:00:00Z",
      documents: 2,
      ready: 1,
      indexed: true,
      chunks: 3,
      eval: { questions: 0 },
      lines: [],
    });
    await show({
      ...base,
      document_count: 2,
      documents_by_status: { ready: 1, failed: 1 },
      documents: [
        doc("a", "ready"),
        doc("b", "failed", {
          error: "the document holds no text",
          needs_new_file: true,
        }),
      ],
      sources_count: 3,
      sources_failing: 1,
      sources_overdue: 1,
      eval_set: [],
      eval_result: null,
      audit: null,
    });
    const tile = (key: string) => screen.getByTestId(`indicator-${key}`);
    expect(tile("documents")).toHaveTextContent("Documents ready1 / 21 failed");
    expect(tile("sources")).toHaveTextContent("2 / 31 failing, 1 late");
    expect(tile("search")).toHaveTextContent("not measured");
    // Never audited is not "no contradiction".
    expect(tile("conflicts")).toHaveTextContent("never audited");
    expect(tile("documents")).toHaveAttribute("data-tone", "danger");
    expect(tile("search")).not.toHaveAttribute("data-tone");
    const page = "/knowledge/handbook";
    expect(tile("documents")).toHaveAttribute(
      "href",
      `${page}?tab=documents&status=failed`,
    );
    expect(tile("sources")).toHaveAttribute("href", `${page}?tab=sources`);
    expect(tile("conflicts")).toHaveAttribute("href", `${page}?tab=quality`);
    // Served as files: no index tab, its eval is in the quality tab.
    expect(tile("search")).toHaveAttribute("href", `${page}?tab=quality`);
    expect(
      linksOf({ ...base, serving_mode: "index" }, page).place("search"),
    ).toBe(`${page}?tab=index`);
  });

  it("the measures are on the overview alone, and an external base has none (S88-23)", async () => {
    await show(base, "documents");
    expect(screen.queryByTestId("knowledge-indicators")).toBeNull();
    cleanup();
    await show({ ...base, index_backend: "external" });
    expect(screen.queryByTestId("knowledge-indicators")).toBeNull();
  });

  it("the address filters the documents and opens the one it names, which says why it cannot be read (S88-23)", async () => {
    const failed = doc("b", "failed", {
      error: "took longer than 60 s",
      source_url: "https://files.example/b.pdf",
    });
    const scan = doc("c", "failed", {
      error: "the document holds no text",
      needs_new_file: true,
    });
    const read = vi
      .spyOn(api, "knowledgeDocument")
      .mockImplementation(async (_org, _slug, id) =>
        id === "c" ? scan : failed,
      );
    const value = {
      ...base,
      document_count: 3,
      documents_by_status: { ready: 1, failed: 2 },
      documents: [doc("a", "ready"), failed, scan],
    };
    const at = "tab=documents&status=failed&document=b";
    window.history.replaceState(null, "", `/knowledge/handbook?${at}`);
    await show(value, undefined, at);
    const unread = await screen.findByTestId("knowledge-document-unread");
    expect(unread).toHaveTextContent("took longer than 60 s");
    expect(within(unread).getByRole("link")).toHaveAttribute(
      "href",
      "https://files.example/b.pdf",
    );
    expect(vi.mocked(api.knowledgeDocuments)).toHaveBeenLastCalledWith(
      "northwind",
      base.slug,
      expect.objectContaining({ status: ["failed", "index_failed"] }),
    );
    // Closing it keeps the filter in the address, and only the failure a retry can repair offers one.
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(window.location.search).toBe("?tab=documents&status=failed");
    const documents = await screen.findByTestId("knowledge-documents");
    expect(documents).toHaveTextContent("Converting it again changes nothing");
    expect(
      screen.getAllByRole("button", { name: "Convert again" }),
    ).toHaveLength(1);
    fireEvent.click(
      within(screen.getByTestId("knowledge-document-filter")).getByRole(
        "button",
        { name: /Ready/ },
      ),
    );
    expect(window.location.search).toBe("?tab=documents&status=ready");
    read.mockRestore();
    window.history.replaceState(null, "", "/");
  });

  it("an address that changes under the open tab changes the list, as the browser's Back does (S88-23)", async () => {
    const failed = doc("b", "failed", { error: "took longer than 60 s" });
    const page = (search: string) => {
      query.current = new URLSearchParams(search);
      return (
        <QueryClientProvider client={client}>
          <KnowledgeDocuments
            org="northwind"
            slug="handbook"
            base={{
              ...base,
              documents_by_status: { ready: 1, failed: 1 },
            }}
            onChange={async () => undefined}
          />
        </QueryClientProvider>
      );
    };
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    vi.mocked(api.knowledgeDocuments).mockImplementation(
      documentsServer([doc("a", "ready"), failed]),
    );
    const view = render(page("tab=documents"));
    expect(await screen.findByText("Document a")).toBeInTheDocument();
    view.rerender(page("tab=documents&status=failed"));
    expect(await screen.findByText("Document b")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("Document a")).toBeNull());
  });

  it("a failed document turns the banner red", async () => {
    const banner = await show({
      ...base,
      documents_by_status: { ready: 1, failed: 1 },
      documents: [
        doc("a", "ready"),
        doc("b", "failed", { error: "the document holds no text" }),
      ],
    });
    expect(banner).toHaveAttribute("data-state", "attention");
    expect(banner.className).toContain("bg-failed-soft");
    expect(banner).toHaveTextContent("1 document failed to convert");
  });
});

describe("who uses it", () => {
  it("names the agents whose current revision reads it, each a link", async () => {
    await show({
      ...base,
      used_by: [{ agent: "support", display_name: "Support desk", version: 3 }],
    });
    const agents = screen.getByTestId("knowledge-agents");
    expect(
      within(agents).getByRole("link", { name: /Support desk/ }),
    ).toHaveAttribute("href", "/agents/support");
    expect(agents).toHaveTextContent("v3");
    expect(screen.getByTestId("knowledge-used-by")).toHaveTextContent(
      "A run is served this base only when its agent names it. A direct conversation with an agent is not.",
    );
  });

  it("says when no agent reads it, and where to name it", async () => {
    await show(base);
    const none = screen.getByTestId("knowledge-no-agent");
    expect(none).toHaveTextContent("No agent reads it yet");
    expect(within(none).getByRole("link")).toHaveAttribute("href", "/agents");
  });

  it("says which runs may be served it, and never a group's", () => {
    expect(servedRunsLabel(base)).toBe(
      "Runs of every project of the organisation.",
    );
    expect(
      servedRunsLabel({
        ...base,
        scope: "projects",
        projects: ["billing-api"],
      }),
    ).toBe("Runs of project billing-api.");
    expect(servedRunsLabel({ ...base, scope: "groups" })).toMatch(/^No run/);
    expect(servedRunsLabel({ ...base, restricted: true })).toMatch(
      /only for a work item started by someone who reads it/,
    );
  });
});

describe("who reads it", () => {
  it("an organisation base needs an organisation role: members of projects only do not read it", () => {
    expect(readersLabel(base)).toEqual({
      open: true,
      text: "Everyone with a role in the organisation. People who only belong to projects do not read it, unless granted a role below.",
    });
  });

  it("a project base, a group base and a restricted one, said precisely", () => {
    expect(
      readersLabel({
        ...base,
        scope: "projects",
        projects: ["billing-api", "checkout-web"],
      }).text,
    ).toBe(
      "The members of projects billing-api, checkout-web, and everyone with a role in the organisation.",
    );
    expect(
      readersLabel({ ...base, scope: "groups", groups: ["auditors"] }).text,
    ).toBe(
      "People in the identity-provider group auditors who also hold a role in the organisation.",
    );
    expect(readersLabel({ ...base, restricted: true })).toEqual({
      open: false,
      text: "Only the people granted a role below, and the organisation's administrators.",
    });
  });

  it("an open base wears a green badge, a restricted one an amber lock", async () => {
    await show({ ...base, restricted: true });
    const readers = screen.getByTestId("knowledge-readers");
    expect(within(readers).getByText("Restricted").className).toContain(
      "text-waiting-ink",
    );
    // Who reads it is said on the overview; the grants and the switch are on the Access tab.
    cleanup();
    await show({ ...base, restricted: true }, "access");
    expect(screen.getByTestId("knowledge-readable")).toHaveTextContent(
      "Only the people granted a role below",
    );
    expect(screen.getByTestId("knowledge-access")).not.toHaveTextContent(
      "readable by whole organisation",
    );
  });

  it("the grant editor shows each role as a badge with what it lets one do", async () => {
    await show(base, "access");
    const legend = screen.getByTestId("knowledge-role-legend");
    expect(legend).toHaveTextContent("viewer");
    expect(legend).toHaveTextContent("editor");
    expect(legend).toHaveTextContent("feeds, distils, shares and archives");
  });
});

describe("how runs read it", () => {
  it("says both modes as what they do, the 200k tokens as advice, and never as a limit", () => {
    expect(SERVING_MODES.files.text).toMatch(/copied into the run's workspace/);
    expect(SERVING_MODES.files.text).toMatch(/below about 200k tokens/);
    expect(SERVING_MODES.index.text).toMatch(/No size ceiling/);
    expect(SERVING_MODES.index.text).not.toMatch(/200k/);
  });

  it("shows both options, marks the current one, and the index in one line", async () => {
    await show({
      ...base,
      serving_mode: "index",
      index: { chunks: 230, documents: 14, mode: "hybrid" },
    });
    const serving = screen.getByTestId("knowledge-serving");
    expect(serving).not.toHaveTextContent("recommended above");
    expect(screen.getByTestId("serving-index")).toHaveTextContent(
      "Index · current",
    );
    expect(screen.getByTestId("serving-files")).not.toHaveTextContent(
      "current",
    );
    expect(screen.getByTestId("knowledge-index-line")).toHaveTextContent(
      "Index: 14 documents in 230 passages · hybrid search",
    );
    expect(indexLine({ chunks: 1, documents: 1, mode: "full-text" })).toBe(
      "1 document in 1 passage · full-text search only",
    );
  });

  it("a reader cannot switch the mode, and is told why", async () => {
    await show({
      ...base,
      can: {
        edit: false,
        distill: false,
        share: false,
        archive: false,
        widen: false,
        hide_from_ask: false,
      },
      cannot_reason: "Viewers read only.",
    });
    expect(screen.getByLabelText("serving mode")).toBeDisabled();
    expect(screen.getByLabelText("serving mode")).toHaveAttribute(
      "title",
      "Viewers read only.",
    );
  });
});

describe("the documents", () => {
  const mixed: KnowledgeBase = {
    ...base,
    document_count: 4,
    documents_by_status: { ready: 2, failed: 1, pending: 1 },
    documents: [
      doc("a", "ready"),
      doc("b", "ready"),
      doc("c", "failed", { error: "no text" }),
      doc("d", "pending"),
    ],
  };

  it("colours each status and counts them in filters", async () => {
    await show(mixed, "documents");
    const table = await screen.findByTestId("knowledge-documents");
    expect(within(table).getByText("Failed").className).toContain(
      "text-failed-ink",
    );
    expect(within(table).getAllByText("Ready")[0]!.className).toContain(
      "text-succeeded-ink",
    );
    expect(within(table).getByText("Waiting").className).toContain(
      "text-running-ink",
    );
    const filters = screen.getByTestId("knowledge-document-filter");
    expect(
      within(filters).getByRole("button", { name: /All\s*4/ }),
    ).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(
      within(filters).getByRole("button", { name: /Failed\s*1/ }),
    );
    await waitFor(() =>
      expect(
        screen.getByTestId("knowledge-documents").querySelectorAll("tbody tr"),
      ).toHaveLength(1),
    );
    expect(api.knowledgeDocuments).toHaveBeenLastCalledWith(
      "northwind",
      "handbook",
      expect.objectContaining({ status: ["failed", "index_failed"] }),
    );
    expect(screen.getByTestId("knowledge-documents")).toHaveTextContent(
      "no text",
    );
  });

  it("deleting is said in the danger tone, and the main action of the card is the upload", async () => {
    await show(mixed, "documents");
    await screen.findByTestId("knowledge-documents");
    expect(
      screen.getAllByRole("button", { name: "Delete" })[0]!.className,
    ).toContain("text-failed-ink");
    expect(
      screen.getByLabelText("Documents to upload").closest("label")!.className,
    ).toContain("bg-inverse");
  });
});

describe("finding a document in a large base (ADR 0206)", () => {
  // 120 documents: more than two pages of the table, and one of them named apart.
  const many: KnowledgeBase = {
    ...base,
    document_count: 120,
    documents_by_status: { ready: 119, converting: 1 },
    documents: Array.from({ length: 120 }, (_, n) =>
      n === 117
        ? doc("cos-charter", "ready", {
            title: "COS charter",
            filename: "Charte_COS_2026.pdf",
          })
        : doc(`d${n}`, n === 3 ? "converting" : "ready"),
    ),
  };
  const rows = () =>
    screen.getByTestId("knowledge-documents").querySelectorAll("tbody tr");

  it("shows one page, says how many are left, and reads the next one with More", async () => {
    await show(many, "documents");
    await screen.findByTestId("knowledge-documents");
    expect(rows()).toHaveLength(DOCUMENTS_PAGE);
    expect(screen.getByTestId("knowledge-documents-shown")).toHaveTextContent(
      `${DOCUMENTS_PAGE} shown of 120`,
    );
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    await waitFor(() => expect(rows()).toHaveLength(2 * DOCUMENTS_PAGE));
    expect(api.knowledgeDocuments).toHaveBeenLastCalledWith(
      "northwind",
      "handbook",
      expect.objectContaining({ cursor: String(DOCUMENTS_PAGE) }),
    );
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    await waitFor(() => expect(rows()).toHaveLength(120));
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  });

  it("finds a document by its file name, any case, though it is not on the first page", async () => {
    await show(many, "documents");
    await screen.findByTestId("knowledge-documents");
    expect(screen.queryByRole("button", { name: "COS charter" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Search documents by name"), {
      target: { value: "charte_cos" },
    });
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(
      screen.getByRole("button", { name: "COS charter" }),
    ).toBeInTheDocument();
    // the server searched, not the page: the text went with the request
    expect(api.knowledgeDocuments).toHaveBeenLastCalledWith(
      "northwind",
      "handbook",
      expect.objectContaining({ q: "charte_cos" }),
    );
    fireEvent.change(screen.getByLabelText("Search documents by name"), {
      target: { value: "nothing like it" },
    });
    expect(
      await screen.findByText("No document matches “nothing like it”"),
    ).toBeInTheDocument();
  });

  it("asks the server for the work still running when Converting is chosen", async () => {
    await show(many, "documents");
    const filters = await screen.findByTestId("knowledge-document-filter");
    fireEvent.click(
      within(filters).getByRole("button", { name: /Converting\s*1/ }),
    );
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(api.knowledgeDocuments).toHaveBeenLastCalledWith(
      "northwind",
      "handbook",
      expect.objectContaining({ status: ["pending", "converting"] }),
    );
  });
});

describe("the Open Knowledge Format (ADR 0174)", () => {
  it("says what a document's own header declares: withdrawn first, then out of date, then draft", () => {
    expect(okfBadge({ okf: null })).toBeNull();
    expect(
      okfBadge({
        okf: {
          type: "Table",
          status: "stable",
          stale_after: null,
          stale: false,
        },
      }),
    ).toBeNull();
    expect(
      okfBadge({
        okf: {
          type: null,
          status: "deprecated",
          stale_after: "2020-01-01T00:00:00Z",
          stale: true,
        },
      }),
    ).toMatchObject({
      label: "Withdrawn",
    });
    expect(
      okfBadge({
        okf: {
          type: null,
          status: "draft",
          stale_after: "2020-01-01T00:00:00Z",
          stale: true,
        },
      }),
    ).toMatchObject({
      label: "Out of date",
      tone: "warn",
    });
    expect(
      okfBadge({
        okf: { type: null, status: "draft", stale_after: null, stale: false },
      }),
    ).toMatchObject({ label: "Draft" });
  });

  it("badges a withdrawn document in the list and leaves a plain one alone", async () => {
    await show({
      ...base,
      documents: [
        doc("a", "ready"),
        doc("b", "ready", {
          okf: {
            type: "Policy",
            status: "deprecated",
            stale_after: null,
            stale: false,
          },
        }),
      ],
    }, "documents");
    expect(await screen.findByTestId("document-okf-b")).toHaveTextContent(
      "Withdrawn",
    );
    expect(screen.queryByTestId("document-okf-a")).toBeNull();
  });

  it("downloads the base as <slug>.okf.zip, for a reader who cannot edit it too", async () => {
    const created = vi.fn(() => "blob:bundle");
    const revoked = vi.fn();
    Object.assign(URL, { createObjectURL: created, revokeObjectURL: revoked });
    const clicked = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    vi.mocked(api.exportKnowledgeBase).mockResolvedValue(
      new Blob(["zip"], { type: "application/zip" }),
    );
    await show({
      ...base,
      can: {
        edit: false,
        distill: false,
        share: false,
        archive: false,
        widen: false,
        hide_from_ask: false,
      },
      my_role: "viewer",
    }, "documents");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Download \(OKF\)/ }));
    });
    expect(api.exportKnowledgeBase).toHaveBeenCalledWith(
      "northwind",
      "handbook",
    );
    const link = clicked.mock.contexts[0] as HTMLAnchorElement;
    expect(link.download).toBe("handbook.okf.zip");
    expect(revoked).toHaveBeenCalledWith("blob:bundle");
    clicked.mockRestore();
  });

  it("offers no download for an empty base", async () => {
    await show({
      ...base,
      document_count: 0,
      documents_by_status: {},
      documents: [],
    }, "documents");
    expect(
      screen.queryByRole("button", { name: /Download \(OKF\)/ }),
    ).toBeNull();
  });
});

describe("a document the index refused (#3370)", () => {
  it("is not ready: the banner needs attention and says so, before and after an upload", () => {
    const refused = baseHealth({
      ...base,
      documents_by_status: { index_failed: 2 },
    });
    expect(refused).toMatchObject({ state: "attention", tone: "danger" });
    expect(refused.detail).toMatch(/2 documents could not be indexed/);
    const model = baseHealth({
      ...base,
      serving_mode: "index",
      documents_by_status: {},
      index: {
        chunks: 0,
        documents: 0,
        mode: "hybrid",
        embedding_refusal: "not enabled for `embed`",
      },
    });
    expect(model).toMatchObject({ state: "attention", tone: "danger" });
    expect(model.detail).toMatch(
      /embedding model is not allowed for this base.*not enabled for `embed`/,
    );
  });
});
