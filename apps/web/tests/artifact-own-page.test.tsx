// SPDX-License-Identifier: Apache-2.0
/**
 * An artifact's own page (S95-07, ADR 0295 §9 and §11), where the notice of a share leads: a reader is shown the
 * published version, who shared it and what it was made from, and none of what its owner decides; its owner gets
 * the viewer they have everywhere; what does not exist and what is not shared are said alike.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ArtifactPage } from "@/components/person-artifacts/artifact-page";
import { ApiError } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/artifacts/a9", useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: [{ slug: "northwind", name: "Northwind" }], moreOrgs: false }) }));

const mocks = vi.hoisted(() => ({
  artifact: vi.fn(),
  artifactVersion: vi.fn(),
  artifactExport: vi.fn(),
  artifactContent: vi.fn(),
  openArtifactPage: vi.fn(),
  artifactGrants: vi.fn(),
  myArtifacts: vi.fn(),
  sharedArtifacts: vi.fn(),
  keepArtifact: vi.fn(),
  unkeepArtifact: vi.fn(),
  publishArtifact: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const revision = (version: number, more: Record<string, unknown> = {}) => ({
  name: "guide",
  type: "markdown",
  kind: "markdown",
  media_type: "text/markdown",
  version,
  digest: "sha256:0",
  size: 42,
  produced_by: { run_id: "assistant" },
  storage_url: null,
  ...more,
});
/** What `GET /artifacts/{id}` answers a reader: the published version and who holds it, nothing else. */
const SHARED = {
  id: "a9",
  access: "reader",
  title: "Onboarding guide",
  layout: "document",
  owner: { id: "u2", display_name: "Lea Martin" },
  published_version: 3,
  published_at: "2026-12-10T09:30:00Z",
  type: "markdown",
  media_type: "text/markdown",
  size: 42,
  restricted: true,
  revision: revision(3, {
    restricted: true,
    provenance: {
      sources: [
        { kind: "knowledge", ref: { base: "board" }, label: "Board minutes", restricted: true },
        { kind: "connector", ref: { connector: "hris", operation: "list" }, label: "hris · list", restricted: false },
      ],
    },
  }),
};
const OWNED = {
  id: "a9",
  access: "owner",
  name: "guide",
  title: "My guide",
  layout: "document",
  org: "northwind",
  origin: "c1",
  origin_exists: true,
  kept: true,
  version: 2,
  shared: false,
  published_version: null,
  created_at: "2026-12-10T08:00:00Z",
  updated_at: "2026-12-10T09:00:00Z",
  versions: { items: [revision(2), revision(1)], meta: { has_more: false } },
};

function view() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5_000 } } })}>
      <ArtifactPage id="a9" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/artifacts/a9");
  mocks.artifact.mockResolvedValue(SHARED);
  mocks.artifactExport.mockImplementation(async (_id: string, _version: number, format: string) => new Blob(["# The guide\n\nRead me."], { type: format === "md" ? "text/markdown" : "application/octet-stream" }));
  URL.createObjectURL = vi.fn(() => "blob:local/1");
  URL.revokeObjectURL = vi.fn();
});

describe("an artifact's own page, for a reader", () => {
  it("shows its title, who shared it, the published version with its date, the Restricted mark and what it was made from", async () => {
    view();
    expect(await screen.findByRole("heading", { level: 1, name: "Onboarding guide" })).toBeInTheDocument();
    const shown = screen.getByTestId("shared-artifact");
    expect(within(shown).getByTestId("shared-artifact-owner")).toHaveTextContent("Shared by Lea Martin");
    expect(within(shown).getByTestId("shared-artifact-version")).toHaveTextContent(`Version 3, published on ${shortDate(SHARED.published_at)}`);
    const made = within(shown).getByRole("region", { name: "Made from" });
    expect(within(made).getByText("Board minutes")).toBeInTheDocument();
    expect(within(made).getByText("hris · list")).toBeInTheDocument();
    // The version and its restricted source are both marked, in the provenance and in the viewer's head.
    expect(within(shown).getAllByText("Restricted").length).toBeGreaterThanOrEqual(3);
    expect(screen.getByRole("link", { name: "Artifacts" })).toHaveAttribute("href", "/artifacts");
  });

  it("says when the version read was made, with its age when it was made before the day it was published (S108-05)", async () => {
    mocks.artifact.mockResolvedValue({ ...SHARED, published_at: "2026-12-13T10:00:00Z", revision: { ...SHARED.revision, created_at: "2026-12-04T08:00:00Z" } });
    view();
    expect(await screen.findByTestId("shared-artifact-made")).toHaveTextContent(`Made on ${shortDate("2026-12-04T08:00:00Z")} (${relative("2026-12-04T08:00:00Z")})`);
  });

  it("says no age for a version published the day it was made", async () => {
    mocks.artifact.mockResolvedValue({ ...SHARED, published_at: "2026-12-04T12:00:00Z", revision: { ...SHARED.revision, created_at: "2026-12-04T11:00:00Z" } });
    view();
    expect((await screen.findByTestId("shared-artifact-made")).textContent).toBe(` · Made on ${shortDate("2026-12-04T11:00:00Z")}`);
  });

  it("runs a shared page in the frame, on a click, under the rule its owner has (S95-15)", async () => {
    const page = { type: "html", kind: "file", media_type: "text/html" };
    const provenance = { sources: [{ kind: "connector", ref: { connector: "crm" }, label: "crm · list", restricted: false }] };
    mocks.artifact.mockResolvedValue({ ...SHARED, ...page, layout: "page", restricted: false, revision: revision(3, { ...page, provenance }) });
    mocks.openArtifactPage.mockResolvedValue({ url: "https://pages.example.net/s/t", expires_at: "2026-12-14T09:05:00Z" });
    view();
    const shown = await screen.findByTestId("shared-artifact");
    // What it was made from is said once: the page above already does.
    expect(within(shown).getAllByText("crm · list")).toHaveLength(1);
    expect(mocks.openArtifactPage).not.toHaveBeenCalled();
    fireEvent.click(within(shown).getByRole("button", { name: "Run the page" }));
    expect(await within(shown).findByTitle("Onboarding guide, generated content")).toHaveAttribute("src", "https://pages.example.net/s/t");
    expect(mocks.openArtifactPage).toHaveBeenCalledWith("a9", 3);
  });

  it("says that a member shared it when the server names nobody, and never an address in their place", async () => {
    mocks.artifact.mockResolvedValue({ ...SHARED, owner: { id: "u2", display_name: null } });
    view();
    expect(await screen.findByTestId("shared-artifact-owner")).toHaveTextContent(/^Shared by a member of your organisation$/);
  });

  it("shows the title of the published version, which is the one the server answers a reader", async () => {
    // The owner renamed it since: a reader is answered the published version's title, and nothing else is asked.
    mocks.artifact.mockResolvedValue({ ...SHARED, title: "Guide, as published" });
    view();
    expect(await screen.findByRole("heading", { level: 1, name: "Guide, as published" })).toBeInTheDocument();
    expect(mocks.artifact).toHaveBeenCalledTimes(1);
    expect(mocks.myArtifacts).not.toHaveBeenCalled();
  });

  it("reads the published version in the viewer, its source too, and offers its exports", async () => {
    view();
    const shown = await screen.findByTestId("shared-artifact");
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenCalledWith("a9", 3, "docx"));
    expect(within(shown).getByRole("link", { name: "Download Onboarding guide as DOCX" })).toHaveAttribute("href", expect.stringMatching(/\/artifacts\/a9\/versions\/3\/export\?format=docx$/));
    expect(within(shown).getByRole("link", { name: "Download Onboarding guide as MD" })).toHaveAttribute("href", expect.stringMatching(/\/artifacts\/a9\/versions\/3\/export\?format=md$/));
    fireEvent.click(within(shown).getByRole("tab", { name: "Source" }));
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenLastCalledWith("a9", 3, "md"));
    expect(await within(shown).findByRole("heading", { name: "The guide" })).toBeInTheDocument();
  });

  it("draws nothing of what its owner decides: no version to choose, no keeping, no sharing, no list of readers", async () => {
    view();
    const shown = await screen.findByTestId("shared-artifact");
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenCalled());
    expect(screen.queryByLabelText("Version")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Keep" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
    expect(screen.queryByTestId("artifact-shared-state")).not.toBeInTheDocument();
    expect(screen.queryByTestId("share-grants")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Publish/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId("owned-artifact")).not.toBeInTheDocument();
    // The only buttons are the two tabs of the content.
    expect(within(shown).getAllByRole("tab")).toHaveLength(2);
    expect(within(shown).queryAllByRole("button")).toHaveLength(0);
    // And nothing was asked of the server that its owner alone is answered.
    expect(mocks.artifactGrants).not.toHaveBeenCalled();
    expect(mocks.artifactVersion).not.toHaveBeenCalled();
    expect(mocks.artifact).toHaveBeenCalledTimes(1);
  });
});

describe("an artifact's own page, for its owner", () => {
  it("is the viewer they have everywhere, on the latest version, with keeping and sharing, read from the server once", async () => {
    mocks.artifact.mockResolvedValue(OWNED);
    view();
    expect(await screen.findByRole("heading", { level: 1, name: "My guide" })).toBeInTheDocument();
    const owned = screen.getByTestId("owned-artifact");
    const versions = within(owned).getByLabelText("Version");
    expect(within(versions).getAllByRole("option").map((o) => o.textContent)).toEqual(["Version 2 (latest)", "Version 1"]);
    expect(within(owned).getByRole("button", { name: "Keep" })).toHaveAttribute("aria-pressed", "true");
    expect(within(owned).getByRole("button", { name: "Share" })).toBeEnabled();
    expect(screen.queryByTestId("shared-artifact")).not.toBeInTheDocument();
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenCalledWith("a9", 2, "docx"));
    fireEvent.change(versions, { target: { value: "1" } });
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenLastCalledWith("a9", 1, "docx"));
    // The viewer found the page's answer: the head was not asked for twice.
    expect(mocks.artifact).toHaveBeenCalledTimes(1);
  });

  it("opens the version its address names, and its address follows the version chosen (S91-38)", async () => {
    // The link Ask writes when a make ends: `/artifacts/{id}?version=N`.
    window.history.replaceState(null, "", "/artifacts/a9?version=1");
    mocks.artifact.mockResolvedValue(OWNED);
    view();
    const versions = within(await screen.findByTestId("owned-artifact")).getByLabelText("Version");
    expect(versions).toHaveValue("1");
    await waitFor(() => expect(mocks.artifactExport).toHaveBeenCalledWith("a9", 1, "docx"));
    expect(mocks.artifactExport).not.toHaveBeenCalledWith("a9", 2, "docx");
    // The latest needs no version in the address: the page follows it.
    fireEvent.change(versions, { target: { value: "2" } });
    expect(versions).toHaveValue("2");
    expect(window.location.pathname + window.location.search).toBe("/artifacts/a9");
    fireEvent.change(versions, { target: { value: "1" } });
    expect(window.location.pathname + window.location.search).toBe("/artifacts/a9?version=1");
  });

  it.each(["9", "0", "last"])("shows the latest version when the address names one it does not have (%s)", async (asked) => {
    window.history.replaceState(null, "", `/artifacts/a9?version=${asked}`);
    mocks.artifact.mockResolvedValue(OWNED);
    view();
    expect(within(await screen.findByTestId("owned-artifact")).getByLabelText("Version")).toHaveValue("2");
  });

  it("stops keeping it, and the toggle is released once the server answered", async () => {
    mocks.artifact.mockResolvedValue(OWNED);
    mocks.unkeepArtifact.mockResolvedValue({ ...OWNED, kept: false, kept_at: null });
    view();
    const toggle = within(await screen.findByTestId("owned-artifact")).getByRole("button", { name: "Keep" });
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-pressed", "false"));
    expect(mocks.unkeepArtifact).toHaveBeenCalledWith("a9");
  });

  it("shows a revision that is a file as it was written, without an export", async () => {
    const file = { type: "txt", kind: "file", media_type: "text/plain" };
    mocks.artifact.mockResolvedValue({ ...OWNED, ...file, layout: null, version: 1, versions: { items: [revision(1, file)], meta: { has_more: false } } });
    mocks.artifactContent.mockResolvedValue(new Blob(["as it was written"], { type: "text/plain" }));
    view();
    const owned = await screen.findByTestId("owned-artifact");
    await waitFor(() => expect(mocks.artifactContent).toHaveBeenCalledWith("a9", 1));
    expect(mocks.artifactExport).not.toHaveBeenCalled();
    expect(within(owned).getByRole("link", { name: "Download My guide" })).toHaveAttribute("href", expect.stringMatching(/\/artifacts\/a9\/versions\/1\/content\?download=true$/));
    expect(within(owned).queryByRole("tab")).not.toBeInTheDocument();
  });

  it("says that an artifact without a version has none", async () => {
    mocks.artifact.mockResolvedValue({ ...OWNED, version: null, versions: { items: [], meta: { has_more: false } } });
    view();
    expect(await screen.findByText("It has no version yet.")).toBeInTheDocument();
  });
});

/** What a task subscription writes (ADR 0335): shared, its readers on version 1, version 2 written since. */
const WRITTEN_BY_A_TASK = { ...OWNED, origin: "task:s1", origin_exists: false, shared: true, published_version: 1, published_at: "2026-12-10T09:30:00Z" };

describe("an artifact a task writes, for its owner (S103-03, ADR 0335)", () => {
  beforeEach(() => {
    mocks.artifact.mockResolvedValue(WRITTEN_BY_A_TASK);
    mocks.artifactGrants.mockResolvedValue({ sharing: "all", published_version: 1, published_at: "2026-12-10T09:30:00Z", grants: [{ id: "g1", subject_type: "group", subject: "engine-architecture-engineering", label: "engine-architecture-engineering", role: "viewer", created_at: "2026-12-10T09:30:00Z" }] });
    mocks.artifactVersion.mockImplementation(async (_id: string, version: number) => revision(version));
  });

  it("publishes the latest version in one click, and says that the task keeps it", async () => {
    mocks.publishArtifact.mockResolvedValue({ ...WRITTEN_BY_A_TASK, published_version: 2 });
    view();
    const owned = await screen.findByTestId("owned-artifact");
    expect(within(owned).getByTestId("artifact-shared-state")).toHaveTextContent("Shared: its readers see version 1, not this one.");
    expect(within(owned).getByText("Written by one of your tasks: it stays on your Artifacts page until you erase it.")).toBeInTheDocument();
    fireEvent.click(within(owned).getByRole("button", { name: "Publish version 2" }));
    await waitFor(() => expect(mocks.publishArtifact).toHaveBeenCalledWith("a9", { version: 2, confirm_restricted: false }));
    expect(mocks.publishArtifact).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("share-dialog")).not.toBeInTheDocument();
    // The head is read again: what its readers read is the server's to say.
    await waitFor(() => expect(mocks.artifact).toHaveBeenCalledTimes(2));
  });

  it("opens the dialog that asks the confirmation when the version is restricted", async () => {
    mocks.publishArtifact.mockRejectedValue(new ApiError(409, { title: "Conflict", detail: "confirm", code: "restricted_confirmation_required", version: 2, restricted_sources: ["Board minutes"] } as never));
    view();
    const owned = await screen.findByTestId("owned-artifact");
    fireEvent.click(within(owned).getByRole("button", { name: "Publish version 2" }));
    expect(await screen.findByTestId("share-dialog")).toBeInTheDocument();
    expect(screen.queryByText(/It could not be published/)).not.toBeInTheDocument();
  });

  it("offers no such button on an earlier version, nor once the latest is the published one", async () => {
    view();
    const owned = await screen.findByTestId("owned-artifact");
    fireEvent.change(within(owned).getByLabelText("Version"), { target: { value: "1" } });
    await waitFor(() => expect(within(owned).getByTestId("artifact-shared-state")).toHaveTextContent("Shared: its readers see this version."));
    expect(within(owned).queryByRole("button", { name: /Publish version/ })).not.toBeInTheDocument();
  });

  it("offers none when its readers read the latest", async () => {
    mocks.artifact.mockResolvedValue({ ...WRITTEN_BY_A_TASK, published_version: 2 });
    view();
    const owned = await screen.findByTestId("owned-artifact");
    expect(within(owned).getByTestId("artifact-shared-state")).toHaveTextContent("Shared: its readers see this version.");
    expect(within(owned).queryByRole("button", { name: /Publish version/ })).not.toBeInTheDocument();
  });
});

describe("an artifact's own page, for anyone else", () => {
  it("says the same of an artifact that does not exist and of one that is not shared with the person", async () => {
    mocks.artifact.mockRejectedValue(new ApiError(404, { title: "Not Found", detail: "Artifact a9 not found" }));
    view();
    expect(await screen.findByTestId("artifact-missing")).toHaveTextContent("This artifact does not exist or is not shared with you.");
    expect(screen.getByRole("link", { name: "Back to Artifacts" })).toHaveAttribute("href", "/artifacts");
    // The server's words, which would say which of the two it is, are not shown.
    expect(screen.queryByText(/Artifact a9 not found/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("shared-artifact")).not.toBeInTheDocument();
    expect(screen.queryByTestId("owned-artifact")).not.toBeInTheDocument();
  });

  it("says another failure as what it is", async () => {
    mocks.artifact.mockRejectedValue(new ApiError(500, { title: "Server error", detail: "the store is down" }));
    view();
    expect(await screen.findByText(/the store is down/)).toBeInTheDocument();
    expect(screen.queryByTestId("artifact-missing")).not.toBeInTheDocument();
  });
});
