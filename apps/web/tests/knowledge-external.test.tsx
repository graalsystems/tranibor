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
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import KnowledgeBasePage from "@/app/knowledge/[slug]/page";
import NewKnowledgeBasePage from "@/app/knowledge/new/page";
import NewProjectKnowledgePage from "@/app/p/[slug]/knowledge/new/page";
import { KnowledgeResult } from "@/components/knowledge-search";
import { api } from "@/lib/api";
import {
  baseHealth,
  externalStatsOf,
  indexConfigOf,
  indexFieldsOf,
  indexLine,
  linkableUrl,
  searchModeLabel,
  splitList,
} from "@/lib/knowledge";
import type {
  KnowledgeBase,
  KnowledgeCitation,
  KnowledgeSearchResult,
} from "@/lib/types";
import { pageOf } from "./page";

const push = vi.hoisted(() => vi.fn());
// A base's page is in tabs (OR-1222-knowledge-page): the overview unless a test opens another.
const query = vi.hoisted(() => ({ current: new URLSearchParams("") }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/knowledge",
  useSearchParams: () => query.current,
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    me: { memberships: [{ org: "northwind", role: "org_admin" }] },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      knowledgeBase: vi.fn(),
      knowledgeDocuments: vi.fn(),
      createKnowledgeBase: vi.fn(),
      createProjectKnowledgeBase: vi.fn(),
      updateKnowledgeBase: vi.fn(),
      searchKnowledgeBase: vi.fn(),
      orgConnectors: vi.fn(),
      projects: vi.fn(),
      project: vi.fn(),
      members: vi.fn(),
      exportKnowledgeBase: vi.fn(),
    },
  };
});

const client = () =>
  new QueryClient({ defaultOptions: { queries: { retry: false } } });
async function wrap(node: React.ReactNode) {
  await act(async () => {
    render(
      <QueryClientProvider client={client()}>
        <Suspense fallback="…">{node}</Suspense>
      </QueryClientProvider>,
    );
  });
}

const connector = (name: string) => ({
  name,
  kind: "knowledge-index",
  type: "ecphoria",
  status: "ok",
});

const external: KnowledgeBase = {
  slug: "estate",
  name: "Estate wiki",
  scope: "org",
  serving_mode: "index",
  index_backend: "external",
  index_connector: "company-index",
  index_config: {
    project: "kb",
    sources: ["confluence"],
    containers: ["ENG"],
    everyone_principal: "org:all",
  },
  language: "simple",
  status: "active",
  document_count: 0,
  documents_by_status: {},
  index: {
    chunks: 41200,
    documents: 9100,
    mode: "external",
    restricted_documents: 310,
    last_ingest_at: "2026-12-11T22:00:00Z",
  },
  can: { edit: true, distill: true, share: true, archive: true, widen: true },
  my_role: "owner",
  grants: [],
  used_by: [],
};

const builtin: KnowledgeBase = {
  slug: "handbook",
  name: "Handbook",
  scope: "org",
  serving_mode: "index",
  status: "active",
  language: "simple",
  document_count: 1,
  documents_by_status: { ready: 1 },
  index: { chunks: 3, documents: 1, mode: "full-text" },
  can: { edit: true, distill: true, share: true, archive: true, widen: true },
  grants: [],
  used_by: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.orgConnectors).mockResolvedValue(
    pageOf([connector("company-index")]) as never,
  );
  vi.mocked(api.projects).mockResolvedValue({ items: [] } as never);
  vi.mocked(api.members).mockResolvedValue(pageOf([]) as never);
  vi.mocked(api.knowledgeDocuments).mockResolvedValue(pageOf([]) as never);
});

describe("creating a base: where is the index? (ADR 0291)", () => {
  it("a built-in base is the default, with a search language, and sends the language only when it is not the default", async () => {
    vi.mocked(api.createKnowledgeBase).mockResolvedValue({
      ...builtin,
      slug: "policy",
    });
    await wrap(<NewKnowledgeBasePage />);
    expect(screen.getByRole("radio", { name: /Built in/ })).toBeChecked();
    expect(
      screen.queryByTestId("knowledge-index-fields"),
    ).not.toBeInTheDocument();
    // The ceiling and its setting are said where the choice is made.
    expect(
      screen.getByText(/TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS/),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), {
      target: { value: "policy" },
    });
    fireEvent.change(screen.getByLabelText(/Search language/), {
      target: { value: "french" },
    });
    expect(
      screen.getByText(/re-indexes the base's passages in the background/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    await waitFor(() => expect(api.createKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.createKnowledgeBase).mock.calls[0]![1]).toEqual({
      slug: "policy",
      name: "policy",
      scope: "org",
      serving_mode: "files",
      language: "french",
      projects: [],
      groups: [],
    });
  });

  it("an external base asks for a connector, the index's project and filters, hides what it does not have and sends them", async () => {
    vi.mocked(api.createKnowledgeBase).mockResolvedValue(external);
    await wrap(<NewKnowledgeBasePage />);
    expect(screen.getByText(/A base starts empty/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /External index/ }));
    // The page no longer promises documents and sources to a base that has neither.
    expect(screen.queryByText(/A base starts empty/)).not.toBeInTheDocument();
    expect(
      screen.getByText(/its page shows what the index holds/),
    ).toBeInTheDocument();
    // What an external base is, and who decides what each person sees.
    expect(screen.getByTestId("knowledge-external-what")).toHaveTextContent(
      "holds no document",
    );
    expect(screen.getByTestId("knowledge-external-what")).toHaveTextContent(
      "The index decides, document by document, what each person sees",
    );
    // Nothing an external base does not have: no files/index choice, no search language.
    expect(screen.queryByLabelText("Served as")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Search language/)).not.toBeInTheDocument();
    // The connector is a select of the organisation's knowledge-index connectors.
    expect(api.orgConnectors).toHaveBeenCalledWith(
      "northwind",
      expect.objectContaining({ kind: "knowledge-index" }),
    );
    const select = await screen.findByLabelText("Index connector");
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Choose a connector", "company-index"]);
    const submit = screen.getByRole("button", { name: "Create" });
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), {
      target: { value: "estate" },
    });
    // No connector chosen: nothing can be sent.
    expect(submit).toBeDisabled();
    fireEvent.change(select, { target: { value: "company-index" } });
    expect(submit).toBeEnabled();
    // The index's project is required: the browser refuses it empty, the form refuses it blank.
    expect(screen.getByLabelText("Project in the index")).toBeRequired();
    fireEvent.change(screen.getByLabelText("Project in the index"), {
      target: { value: "  " },
    });
    fireEvent.click(submit);
    expect(
      await screen.findByText(
        "An external base needs a connector and the index's project.",
      ),
    ).toBeInTheDocument();
    expect(api.createKnowledgeBase).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Project in the index"), {
      target: { value: "kb" },
    });
    fireEvent.change(screen.getByLabelText("Sources (optional)"), {
      target: { value: "confluence, sharepoint, confluence" },
    });
    fireEvent.change(screen.getByLabelText("Containers (optional)"), {
      target: { value: " ENG ,OPS," },
    });
    fireEvent.change(screen.getByLabelText("Everyone principal (optional)"), {
      target: { value: "org:all" },
    });
    fireEvent.click(submit);
    await waitFor(() => expect(api.createKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.createKnowledgeBase).mock.calls[0]![1]).toEqual({
      slug: "estate",
      name: "estate",
      scope: "org",
      // Forced: an external base is read through its index.
      serving_mode: "index",
      index_backend: "external",
      index_connector: "company-index",
      index_config: {
        project: "kb",
        sources: ["confluence", "sharepoint"],
        containers: ["ENG", "OPS"],
        everyone_principal: "org:all",
      },
      projects: [],
      groups: [],
    });
    await waitFor(() => expect(push).toHaveBeenCalledWith("/knowledge/estate"));
  });

  it("without a connector says so and leads to the connectors page, not to an empty select", async () => {
    vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([]) as never);
    await wrap(<NewKnowledgeBasePage />);
    fireEvent.click(screen.getByRole("radio", { name: /External index/ }));
    const note = await screen.findByTestId("knowledge-no-index-connector");
    expect(note).toHaveTextContent(
      "Your organisation has no knowledge-index connector yet.",
    );
    expect(
      within(note).getByRole("link", {
        name: "Declare one on the connectors page",
      }),
    ).toHaveAttribute(
      "href",
      "/connectors/installed/new?type=knowledge-index/ecphoria",
    );
    expect(screen.queryByLabelText("Index connector")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create" })).toBeDisabled();
  });

  it("shows the server's refusal as it gives it", async () => {
    vi.mocked(api.createKnowledgeBase).mockRejectedValue(
      new Error("the knowledge-index connector `company-index` does not exist"),
    );
    await wrap(<NewKnowledgeBasePage />);
    fireEvent.click(screen.getByRole("radio", { name: /External index/ }));
    fireEvent.change(await screen.findByLabelText("Index connector"), {
      target: { value: "company-index" },
    });
    fireEvent.change(screen.getByPlaceholderText("architecture-framework"), {
      target: { value: "estate" },
    });
    fireEvent.change(screen.getByLabelText("Project in the index"), {
      target: { value: "kb" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(
      await screen.findByText(
        "the knowledge-index connector `company-index` does not exist",
      ),
    ).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("a project's page creates an external base with the same fields, owned by the project", async () => {
    vi.mocked(api.project).mockResolvedValue({
      slug: "billing-api",
      name: "Billing API",
    } as never);
    vi.mocked(api.createProjectKnowledgeBase).mockResolvedValue({
      ...external,
      slug: "estate",
    });
    await wrap(
      <NewProjectKnowledgePage
        params={Promise.resolve({ slug: "billing-api" })}
      />,
    );
    expect(
      screen.queryByTestId("knowledge-external-elsewhere"),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Built in/ })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /External index/ }));
    expect(screen.getByTestId("knowledge-external-what")).toHaveTextContent(
      "holds no document",
    );
    expect(screen.queryByLabelText("Served as")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Search language/)).not.toBeInTheDocument();
    const submit = screen.getByRole("button", { name: "Create" });
    fireEvent.change(screen.getByPlaceholderText("runbooks"), {
      target: { value: "estate" },
    });
    fireEvent.change(await screen.findByLabelText("Index connector"), {
      target: { value: "company-index" },
    });
    fireEvent.change(screen.getByLabelText("Project in the index"), {
      target: { value: "kb" },
    });
    fireEvent.change(screen.getByLabelText("Containers (optional)"), {
      target: { value: "ENG" },
    });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(api.createProjectKnowledgeBase).toHaveBeenCalled(),
    );
    const [project, body] = vi.mocked(api.createProjectKnowledgeBase).mock
      .calls[0]!;
    expect(project).toBe("billing-api");
    expect(body).toEqual({
      slug: "estate",
      name: "estate",
      serving_mode: "index",
      index_backend: "external",
      index_connector: "company-index",
      index_config: {
        project: "kb",
        sources: [],
        containers: ["ENG"],
        everyone_principal: null,
      },
    });
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/p/billing-api/knowledge/estate"),
    );
  });

  it("a project's page shows the server's refusal as the form error", async () => {
    vi.mocked(api.project).mockResolvedValue({
      slug: "billing-api",
      name: "Billing API",
    } as never);
    vi.mocked(api.createProjectKnowledgeBase).mockRejectedValue(
      new Error("creating an external knowledge base needs the org_admin role"),
    );
    await wrap(
      <NewProjectKnowledgePage
        params={Promise.resolve({ slug: "billing-api" })}
      />,
    );
    fireEvent.click(screen.getByRole("radio", { name: /External index/ }));
    fireEvent.change(screen.getByPlaceholderText("runbooks"), {
      target: { value: "estate" },
    });
    fireEvent.change(await screen.findByLabelText("Index connector"), {
      target: { value: "company-index" },
    });
    fireEvent.change(screen.getByLabelText("Project in the index"), {
      target: { value: "kb" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(
      await screen.findByText(
        "creating an external knowledge base needs the org_admin role",
      ),
    ).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });
});

describe("the page of an external base", () => {
  async function show(value: KnowledgeBase) {
    vi.mocked(api.knowledgeBase).mockResolvedValue(value);
    await wrap(
      <KnowledgeBasePage params={Promise.resolve({ slug: value.slug })} />,
    );
    return screen.findByTestId("knowledge-external");
  }

  it("shows where it points and what the index holds, and offers none of the built-in controls", async () => {
    await show(external);
    const points = screen.getByTestId("external-points-at");
    expect(points).toHaveTextContent("company-index");
    expect(points).toHaveTextContent("kb");
    expect(points).toHaveTextContent("confluence");
    expect(points).toHaveTextContent("ENG");
    expect(points).toHaveTextContent("org:all");
    expect(screen.getByTestId("external-documents")).toHaveTextContent("9100");
    expect(screen.getByTestId("external-sections")).toHaveTextContent("41200");
    expect(screen.getByTestId("external-restricted")).toHaveTextContent("310");
    expect(screen.getByTestId("external-last-ingest")).not.toHaveTextContent(
      "never",
    );
    expect(screen.getByTestId("knowledge-status")).toHaveAttribute(
      "data-state",
      "ready",
    );
    // None of what an external base does not have: the API would answer 409 for each.
    expect(
      screen.queryByLabelText("Documents to upload"),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("knowledge-documents")).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("knowledge-distillation"),
    ).not.toBeInTheDocument();
    expect(screen.queryByTestId("knowledge-serving")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", {
        name: /Reindex|Sync|Distil|Measure recall|Upload/i,
      }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Eval set")).not.toBeInTheDocument();
    expect(screen.getByTestId("external-no-controls")).toBeInTheDocument();
    // The listing of documents is not even asked for.
    expect(api.knowledgeDocuments).not.toHaveBeenCalled();
  });

  it("shows the index's own error as an error state, never as zeros", async () => {
    await show({
      ...external,
      index: {
        chunks: 0,
        documents: 0,
        mode: "external",
        error: "the index of the knowledge base `estate` is not answering",
      } as KnowledgeBase["index"],
    });
    expect(screen.getByTestId("knowledge-status")).toHaveAttribute(
      "data-state",
      "attention",
    );
    expect(screen.getByTestId("knowledge-status")).toHaveTextContent(
      "The index does not answer as it should",
    );
    expect(screen.getByTestId("external-error")).toHaveTextContent(
      "is not answering",
    );
    expect(screen.queryByTestId("external-documents")).not.toBeInTheDocument();
  });

  it("changes the connector and the configuration for someone who may widen the base, and says the server's refusal", async () => {
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue(external);
    await show(external);
    const form = screen.getByRole("form", { name: "Change what it points at" });
    fireEvent.change(
      await within(form).findByLabelText("Project in the index"),
      { target: { value: "kb2" } },
    );
    fireEvent.change(
      within(form).getByLabelText("Everyone principal (optional)"),
      { target: { value: "" } },
    );
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateKnowledgeBase).toHaveBeenCalled());
    expect(vi.mocked(api.updateKnowledgeBase).mock.calls[0]).toEqual([
      "northwind",
      "estate",
      {
        index_connector: "company-index",
        index_config: {
          project: "kb2",
          sources: ["confluence"],
          containers: ["ENG"],
          everyone_principal: null,
        },
      },
    ]);
    expect(await within(form).findByText("Saved.")).toBeInTheDocument();

    vi.mocked(api.updateKnowledgeBase).mockRejectedValue(
      new Error("only an administrator may widen a knowledge base"),
    );
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(
      await within(form).findByText(
        "only an administrator may widen a knowledge base",
      ),
    ).toBeInTheDocument();
  });

  it("offers no editing to someone who may not widen the base", async () => {
    await show({
      ...external,
      can: {
        edit: true,
        distill: false,
        share: false,
        archive: false,
        widen: false,
      },
    });
    expect(
      screen.queryByRole("form", { name: "Change what it points at" }),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("external-read-only")).toBeInTheDocument();
  });

  it("searches the index and links each citation to its source, with the notice of an index that did not answer", async () => {
    vi.mocked(api.searchKnowledgeBase).mockResolvedValue({
      mode: "external",
      unavailable: ["archive"],
      hits: [hit({ source_url: "https://wiki.example.com/pages/42" })],
    });
    await show(external);
    fireEvent.change(screen.getByLabelText("Search the knowledge base"), {
      target: { value: "retention" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByTestId("knowledge-hit-source")).toHaveAttribute(
      "href",
      "https://wiki.example.com/pages/42",
    );
    expect(screen.getByTestId("knowledge-unavailable")).toHaveTextContent(
      "the index of archive did not answer",
    );
  });
});

describe("the search language of a built-in base", () => {
  // The language is set where the index is read: the Index tab of an `index` base.
  beforeEach(() => {
    query.current = new URLSearchParams("tab=index");
  });
  afterEach(() => {
    query.current = new URLSearchParams();
  });
  it("is shown, editable, and says that changing it re-indexes in the background", async () => {
    vi.mocked(api.knowledgeBase).mockResolvedValue(builtin);
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue({
      ...builtin,
      language: "german",
    });
    await wrap(
      <KnowledgeBasePage params={Promise.resolve({ slug: "handbook" })} />,
    );
    const select = await screen.findByLabelText("Search language");
    expect(select).toHaveValue("simple");
    expect(
      screen.queryByRole("button", { name: "Change language" }),
    ).not.toBeInTheDocument();
    fireEvent.change(select, { target: { value: "german" } });
    fireEvent.click(screen.getByRole("button", { name: "Change language" }));
    await waitFor(() =>
      expect(api.updateKnowledgeBase).toHaveBeenCalledWith(
        "northwind",
        "handbook",
        { language: "german" },
      ),
    );
    expect(
      await screen.findByText(/Re-indexing in the background/),
    ).toBeInTheDocument();
  });

  it("is read-only for someone who may not edit the base", async () => {
    vi.mocked(api.knowledgeBase).mockResolvedValue({
      ...builtin,
      can: {
        edit: false,
        distill: false,
        share: false,
        archive: false,
        widen: false,
      },
    });
    await wrap(
      <KnowledgeBasePage params={Promise.resolve({ slug: "handbook" })} />,
    );
    expect(await screen.findByLabelText("Search language")).toBeDisabled();
  });
});

function hit(extra: Partial<KnowledgeCitation> = {}): KnowledgeCitation {
  return {
    knowledge_base: "estate",
    document_id: "ENG/retention",
    document: "Retention policy",
    filename: "retention.md",
    heading_path: ["Retention", "Logs"],
    excerpt: "Logs are kept 90 days.",
    score: 0.04,
    status: "stable",
    stale: false,
    ...extra,
  };
}

function renderResult(result: KnowledgeSearchResult) {
  return render(<KnowledgeResult result={result} />);
}

describe("a citation and its source", () => {
  it("links a citation with an https source to it, in a new tab that cannot reach the console", () => {
    renderResult({
      mode: "external",
      hits: [hit({ source_url: "https://wiki.example.com/pages/42" })],
    });
    const link = screen.getByRole("link", { name: "Open at the source" });
    expect(link).toHaveAttribute("href", "https://wiki.example.com/pages/42");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link.getAttribute("rel")).toContain("noreferrer");
  });

  it("links an http source too", () => {
    renderResult({
      mode: "external",
      hits: [hit({ source_url: "http://intranet.example/pages/42" })],
    });
    expect(
      screen.getByRole("link", { name: "Open at the source" }),
    ).toHaveAttribute("href", "http://intranet.example/pages/42");
  });

  it("has no link without a source", () => {
    renderResult({ mode: "hybrid", hits: [hit(), hit({ source_url: null })] });
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("knowledge-hit-source-text"),
    ).not.toBeInTheDocument();
  });

  it("never makes a link of a script, a data or a relative address: it is shown as text", () => {
    for (const bad of [
      "javascript:alert(1)",
      " JavaScript:alert(1)",
      "data:text/html,<b>x</b>",
      "//evil.example/x",
      "/pages/42",
      "ftp://x/y",
      "not a url",
    ]) {
      const { unmount } = renderResult({
        mode: "external",
        hits: [hit({ source_url: bad })],
      });
      expect(screen.queryByRole("link"), bad).not.toBeInTheDocument();
      expect(
        screen.getByTestId("knowledge-hit-source-text"),
        bad,
      ).toHaveTextContent(bad.trim());
      unmount();
    }
  });

  it("names the bases whose index did not answer and says the result is incomplete, also with no hit", () => {
    renderResult({
      mode: "external",
      hits: [],
      unavailable: ["estate", "archive"],
    });
    const notice = screen.getByTestId("knowledge-unavailable");
    expect(notice).toHaveTextContent("Incomplete result");
    expect(notice).toHaveTextContent("estate, archive");
    expect(screen.getByText("Nothing matches")).toBeInTheDocument();
  });

  it("shows no notice when every index answered", () => {
    renderResult({ mode: "external", hits: [hit()], unavailable: [] });
    expect(
      screen.queryByTestId("knowledge-unavailable"),
    ).not.toBeInTheDocument();
    renderResult({ mode: "hybrid", hits: [hit()] });
    expect(
      screen.queryByTestId("knowledge-unavailable"),
    ).not.toBeInTheDocument();
  });
});

describe("what the knowledge helpers say of an external base", () => {
  it("links only http and https addresses", () => {
    expect(linkableUrl("https://a.example/x")).toBe("https://a.example/x");
    expect(linkableUrl("http://a.example/x")).toBe("http://a.example/x");
    for (const bad of [
      null,
      undefined,
      "",
      "javascript:alert(1)",
      "data:x",
      "/relative",
      "//host/x",
      "mailto:a@b.c",
    ]) {
      expect(linkableUrl(bad), String(bad)).toBeNull();
    }
  });

  it("reads a comma list without blanks or repeats, and writes the configuration the API takes", () => {
    expect(splitList(" a, b ,, a ")).toEqual(["a", "b"]);
    expect(
      indexConfigOf({
        connector: "c",
        project: " kb ",
        sources: "",
        containers: "ENG",
        everyone: "  ",
      }),
    ).toEqual({
      project: "kb",
      sources: [],
      containers: ["ENG"],
      everyone_principal: null,
    });
    expect(indexFieldsOf(external)).toEqual({
      connector: "company-index",
      project: "kb",
      sources: "confluence",
      containers: "ENG",
      everyone: "org:all",
    });
  });

  it("labels the external mode and its line, and reads the stats the API adds", () => {
    expect(searchModeLabel("external")).toMatch(/external index/);
    expect(indexLine(external.index)).toBe(
      "9100 documents in 41200 passages · external index",
    );
    expect(externalStatsOf(external)).toEqual({
      documents: 9100,
      sections: 41200,
      restricted_documents: 310,
      last_ingest_at: "2026-12-11T22:00:00Z",
      error: null,
    });
    expect(
      externalStatsOf({
        index: {
          chunks: 0,
          documents: 0,
          error: "x",
        } as KnowledgeBase["index"],
      })?.error,
    ).toBe("x");
    expect(externalStatsOf({})).toBeNull();
  });

  it("is attention with the index's reason when it does not answer, ready otherwise, and archived still wins", () => {
    expect(baseHealth(external)).toMatchObject({ state: "ready", tone: "ok" });
    const down = baseHealth({
      ...external,
      index: {
        chunks: 0,
        documents: 0,
        error: "refused its key",
      } as KnowledgeBase["index"],
    });
    expect(down).toMatchObject({
      state: "attention",
      tone: "danger",
      detail: "refused its key",
    });
    expect(baseHealth({ ...external, status: "archived" }).state).toBe(
      "archived",
    );
  });
});
