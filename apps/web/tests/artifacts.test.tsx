import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { Artifacts } from "@/components/artifacts";
import { MarkdownView } from "@/components/markdown-view";
import { api, ApiError, artifactExportUrl } from "@/lib/api";
import { exportable, exportNameOf, filenameOf, firstToOpen, groupArtifacts, readersOf, viewerOf } from "@/lib/artifacts";
import { sarifRows } from "@/lib/sarif";
import type { Artifact, HandOff } from "@/lib/types";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: [{ slug: "northwind", name: "Northwind" }] }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const shares = { artifactShares: vi.fn().mockResolvedValue({ org: "northwind", shares: [] }) };
  return { ...real, api: { ...real.api, ...shares, artifactContent: vi.fn(), openArtifactPage: vi.fn() } };
});
// Sharing an output (S95-11) reads the person's organisations; its own tests are `share-output.test.tsx`.
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: [{ slug: "northwind", name: "Northwind" }] }) }));

beforeAll(() => {
  // jsdom has no object URLs.
  URL.createObjectURL = vi.fn(() => "blob:artifact");
  URL.revokeObjectURL = vi.fn();
});

const A = `sha256:${"a".repeat(64)}`;
const B = `sha256:${"b".repeat(64)}`;

function artifact(name: string, version: number, extra: Partial<Artifact> = {}): Artifact {
  return {
    name,
    type: "markdown",
    kind: "markdown",
    media_type: "text/markdown",
    version,
    digest: version === 1 ? A : B,
    size: 10,
    produced_by: { run_id: `r${version}`, stage: "refine", attempt: 1, agent: "analyst", agent_version: 3 },
    storage_url: null,
    ...extra,
  };
}

const HAND_OFFS: HandOff[] = [
  {
    output: "spec_markdown",
    current_digest: A,
    events: [
      { kind: "produced", digest: A, run_id: "r1", stage: "refine", attempt: 1, at: "2026-10-12T10:00:00Z" },
      { kind: "read", digest: A, run_id: "r9", stage: "implement", attempt: 1, at: "2026-10-12T11:00:00Z" },
    ],
  },
];

function renderArtifacts(artifacts: Artifact[]) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <Artifacts itemId="w1" slug="billing-api" artifacts={artifacts} handOffs={HAND_OFFS} />
    </QueryClientProvider>,
  );
}

describe("the artifacts of a work item (S31-04)", () => {
  it("groups revisions by name, latest last, and picks a safe viewer", () => {
    const groups = groupArtifacts([artifact("spec_markdown", 2), artifact("spec_markdown", 1), artifact("a", 1)]);
    expect(groups.map((g) => [g.name, g.latest.version, g.revisions.length])).toEqual([
      ["a", 1, 1],
      ["spec_markdown", 2, 2],
    ]);
    expect(viewerOf({ type: "sarif", kind: "report", media_type: "application/sarif+json" })).toBe("sarif");
    expect(viewerOf({ type: "svg", kind: "file", media_type: "image/svg+xml" })).toBe("image");
    expect(viewerOf({ type: "html", kind: "file", media_type: "text/html" })).toBe("download");
    expect(filenameOf({ name: "deck", type: "pptx" })).toBe("deck.pptx");
    expect(filenameOf({ name: "chart.png", type: "png" })).toBe("chart.png");
  });

  it("names the runs that read a revision, from the hand-off receipts", () => {
    expect(readersOf(artifact("spec_markdown", 1), HAND_OFFS)).toEqual([{ run_id: "r9", stage: "implement" }]);
    expect(readersOf(artifact("spec_markdown", 2), HAND_OFFS)).toEqual([]);
  });

  it("reads a SARIF report as rows", () => {
    const rows = sarifRows(
      JSON.stringify({
        runs: [
          {
            tool: { driver: { name: "semgrep" } },
            results: [
              {
                ruleId: "sqli",
                level: "error",
                message: { text: "SQL from input" },
                locations: [{ physicalLocation: { artifactLocation: { uri: "a.py" }, region: { startLine: 3 } } }],
              },
            ],
          },
        ],
      }),
    );
    expect(rows).toEqual([{ tool: "semgrep", rule: "sqli", level: "error", message: "SQL from input", location: "a.py:3" }]);
  });

  it("renders markdown as elements, never as HTML", () => {
    const { container } = render(<MarkdownView text={"# Title\n\nSome **bold** and `code`.\n\n- one\n- two\n\n<img src=x onerror=alert(1)>"} />);
    expect(screen.getByRole("heading", { level: 3, name: "Title" })).toBeInTheDocument();
    expect(container.querySelector("strong")).toHaveTextContent("bold");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
    expect(container.querySelector("img")).toBeNull();
    expect(container).toHaveTextContent("<img src=x onerror=alert(1)>");
  });

  it("shows the latest revision, its producer and readers, and switches revisions", async () => {
    vi.mocked(api.artifactContent).mockImplementation(async (_id, ref) =>
      new Blob([ref.endsWith("@1") ? "# First" : "# Second"], { type: "text/markdown" }),
    );
    renderArtifacts([artifact("spec_markdown", 1), artifact("spec_markdown", 2)]);
    expect(await screen.findByRole("heading", { name: "Second" })).toBeInTheDocument();
    expect(screen.getByTestId("artifact-producer")).toHaveTextContent("Produced by refine · attempt 1 · agent analyst@3");
    fireEvent.change(screen.getByLabelText("revision"), { target: { value: "1" } });
    expect(await screen.findByRole("heading", { name: "First" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("artifact-reader")).toHaveAttribute("href", "/p/billing-api/runs/r9"));
  });

  it("previews a PDF, plays a video, offers the download of an office file it cannot read", async () => {
    expect(viewerOf({ type: "pdf", kind: "file", media_type: "application/pdf" })).toBe("pdf");
    expect(viewerOf({ type: "mp4", kind: "file", media_type: "video/mp4" })).toBe("video");
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["x"], { type: "application/octet-stream" }));
    const file = (name: string, type: Artifact["type"], media_type: string) =>
      artifact(name, 1, { type, kind: "file", media_type, storage_url: `s3://tranibor/${name}` });
    renderArtifacts([
      file("report", "pdf", "application/pdf"),
      file("demo", "mp4", "video/mp4"),
      file("deck", "pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    ]);
    expect(await screen.findByTestId("office-refused")).toHaveTextContent("not an Office file");
    expect(await screen.findByTestId("artifact-download-only")).toHaveTextContent("download it to read it");
    expect(screen.getByTestId("artifact-download")).toHaveAttribute("download", "deck.pptx");
    fireEvent.click(screen.getByRole("tab", { name: "demo" }));
    expect(await screen.findByTestId("artifact-video")).toHaveAttribute("controls");
    fireEvent.click(screen.getByRole("tab", { name: "report" }));
    expect(await screen.findByTestId("artifact-pdf")).toHaveAttribute("src", "blob:artifact");
  });

  it("exports a Markdown output to Word, PowerPoint and Excel, the revision in view, beside its download (S95-13)", async () => {
    vi.mocked(api.artifactContent).mockImplementation(async () => new Blob(["# Spec"], { type: "text/markdown" }));
    renderArtifacts([artifact("spec_markdown", 1), artifact("spec_markdown", 2)]);
    const panel = await screen.findByRole("tabpanel");
    const links = within(await within(panel).findByTestId("export-links")).getAllByRole("link");
    // The row of links the preview of an artifact Ask wrote offers, named for a ticket's reader.
    expect(links.map((link) => [link.textContent, link.getAttribute("aria-label"), link.getAttribute("download")])).toEqual([
      ["Word", "Export spec_markdown to Word", "spec_markdown.docx"],
      ["PowerPoint", "Export spec_markdown to PowerPoint", "spec_markdown.pptx"],
      ["Excel", "Export spec_markdown to Excel", "spec_markdown.xlsx"],
    ]);
    // Served by the work item's own route, for the revision in view: the latest, then the one chosen.
    expect(links.map((link) => link.getAttribute("href"))).toEqual(
      ["docx", "pptx", "xlsx"].map((format) => `/api/v1/work-items/w1/artifacts/spec_markdown%402/export?format=${format}`),
    );
    expect(within(panel).getByTestId("artifact-download")).toHaveAttribute("download", "spec_markdown.md");
    fireEvent.change(screen.getByLabelText("revision"), { target: { value: "1" } });
    await waitFor(() =>
      expect(within(screen.getByTestId("export-links")).getByRole("link", { name: "Export spec_markdown to Word" })).toHaveAttribute(
        "href",
        "/api/v1/work-items/w1/artifacts/spec_markdown%401/export?format=docx",
      ),
    );
    expect(artifactExportUrl("BILLING-1", "notes.md@3", "xlsx")).toBe("/api/v1/work-items/BILLING-1/artifacts/notes.md%403/export?format=xlsx");
  });

  it("exports nothing that is not Markdown, nor a revision whose content is refused", async () => {
    expect([exportable({ type: "markdown" }), exportable({ type: "json" }), exportable({ type: "pptx" })]).toEqual([true, false, false]);
    // The file's own extension is not kept under the format's, as the API names the download.
    expect([exportNameOf({ name: "notes.md", type: "markdown" }), exportNameOf({ name: "spec_markdown", type: "markdown" })]).toEqual([
      "notes",
      "spec_markdown",
    ]);
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["{}"], { type: "application/json" }));
    const first = renderArtifacts([artifact("facts", 1, { type: "json", kind: "json", media_type: "application/json", size: 900 })]);
    expect(await screen.findByTestId("artifact-download")).toHaveAttribute("download", "facts.json");
    expect(screen.queryByTestId("export-links")).toBeNull();
    first.unmount();
    vi.mocked(api.artifactContent).mockRejectedValue(new ApiError(409, { detail: "its content no longer matches its digest" }));
    renderArtifacts([artifact("budget", 1)]);
    expect(await screen.findByTestId("artifact-refused")).toBeInTheDocument();
    expect(screen.queryByTestId("export-links")).toBeNull();
  });

  it("runs a step's page in the frame on a click, and shows why one does not run (S95-15)", async () => {
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["<h1>Coverage</h1>"], { type: "text/html" }));
    vi.mocked(api.openArtifactPage).mockResolvedValue({ url: "https://pages.example.net/s/t", expires_at: "2026-12-14T09:05:00Z" });
    const page = { type: "html", kind: "file", media_type: "text/html" } as Partial<Artifact>;
    const { unmount } = renderArtifacts([artifact("coverage", 1, page)]);
    const before = await screen.findByTestId("page-before");
    expect(before).toHaveTextContent("A step of this ticket’s workflow wrote this page.");
    expect(api.openArtifactPage).not.toHaveBeenCalled();
    fireEvent.click(within(before).getByRole("button", { name: "Run the page" }));
    expect(await screen.findByTitle("coverage, generated content")).toHaveAttribute("src", "https://pages.example.net/s/t");
    expect(api.openArtifactPage).toHaveBeenCalledWith("w1", "coverage@1");
    unmount();

    vi.mocked(api.openArtifactPage).mockRejectedValue(new ApiError(409, { title: "The page does not run", detail: "handed", code: "handed_file" } as never));
    renderArtifacts([artifact("flow", 1, { ...page, type: "mermaid" })]);
    expect(await screen.findByText(/A file was handed to this ticket/)).toBeInTheDocument();
    expect(screen.getByText("<h1>Coverage</h1>")).toBeInTheDocument();
  });

  it("says a refused read instead of showing anything", async () => {
    vi.mocked(api.artifactContent).mockRejectedValue(new ApiError(409, { detail: "its content no longer matches its digest" }));
    renderArtifacts([artifact("budget", 1)]);
    const refused = await screen.findByTestId("artifact-refused");
    expect(refused).toHaveTextContent("no longer matches its digest");
    expect(within(screen.getByRole("tabpanel")).queryByTestId("markdown-view")).toBeNull();
  });

  it("orders the tabs as the steps produced them, and opens the latest document, not a word", () => {
    const at = (day: number) => `2026-11-0${day}T10:00:00Z`;
    const groups = groupArtifacts([
      artifact("allowed_paths", 1, { created_at: at(1), size: 13, kind: "json", type: "json" }),
      artifact("verdict", 1, { created_at: at(4), size: 7 }),
      artifact("spec_markdown", 1, { created_at: at(2), size: 3000 }),
      artifact("test_report", 1, { created_at: at(3), size: 1700 }),
    ]);
    expect(groups.map((g) => g.name)).toEqual(["allowed_paths", "spec_markdown", "test_report", "verdict"]);
    expect(firstToOpen(groups)?.name).toBe("test_report");
    expect(firstToOpen(groupArtifacts([artifact("verdict", 1, { size: 7 })]))?.name).toBe("verdict");
    expect(firstToOpen([])).toBeUndefined();
  });

  it("reads a one-word value above the tabs, not in one of them", async () => {
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["# Spec"], { type: "text/markdown" }));
    const level: Artifact["display"] = { type: "level", show: "tab", levels: [{ value: "approve", tone: "ok" }] };
    renderArtifacts([artifact("verdict", 1, { value: "approve", display: level }), artifact("spec_markdown", 1, { size: 900 })]);
    expect(screen.getByTestId("artifact-values")).toHaveTextContent("Approve");
    expect(screen.queryByRole("tab", { name: "verdict" })).toBeNull();
    expect(await screen.findByRole("heading", { name: "Spec" })).toBeInTheDocument();
  });

  it("does not repeat what the facts card shows, nor what the workflow hides", () => {
    const facts: Artifact["display"] = { type: "level", show: "facts", levels: [{ value: "S" }] };
    const hidden: Artifact["display"] = { type: "markdown", show: "hidden" };
    renderArtifacts([artifact("severity", 1, { value: "S", display: facts }), artifact("notes", 1, { size: 900, display: hidden })]);
    expect(screen.queryByTestId("artifact-values")).toBeNull();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("offers to share an output from its tab, and not the diff, which is read on the ticket (S95-11)", async () => {
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["x"], { type: "text/plain" }));
    renderArtifacts([artifact("spec_markdown", 1), artifact("diff", 1, { type: "diff", kind: "diff", media_type: "text/x-diff" })]);
    fireEvent.click(screen.getByRole("tab", { name: "spec_markdown" }));
    await waitFor(() => expect(within(screen.getByTestId("share-output")).getByRole("button", { name: "Share" })).toBeEnabled());
    fireEvent.click(screen.getByRole("tab", { name: "diff" }));
    expect(screen.queryByTestId("share-output")).toBeNull();
  });

  it("opens the tab a fact of the ticket asked for", async () => {
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["# Other"], { type: "text/markdown" }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Artifacts
          itemId="w1"
          slug="billing-api"
          opened="b"
          handOffs={[]}
          artifacts={[artifact("a", 1, { size: 900, created_at: "2026-11-09T00:00:00Z" }), artifact("b", 1, { size: 900 })]}
        />
      </QueryClientProvider>,
    );
    expect(screen.getByRole("tab", { name: "b" })).toHaveAttribute("aria-selected", "true");
  });

  it("keeps what a step proposed for a ticket's size, which a person may have changed", () => {
    const facts: Artifact["display"] = { type: "level", show: "facts", title: "Size", levels: [{ value: "S" }, { value: "M" }] };
    renderArtifacts([artifact("size", 1, { value: "S", display: facts })]);
    expect(screen.getByTestId("artifact-value-row-size")).toHaveTextContent("SizeS");
  });
});
