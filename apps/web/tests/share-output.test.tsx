// SPDX-License-Identifier: Apache-2.0
/**
 * Sharing an output of a ticket (S95-11, ADR 0295 §14): the Share button of the ticket's artifact tab opens the same
 * dialog as any artifact, which names the TICKET's versions, shares through the ticket's route and publishes a later
 * version of the ticket; then what the copy's own viewer says of the ticket it came from.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ArtifactViewer } from "@/components/ask/artifact-viewer";
import { isSharedOutput, ShareOutput } from "@/components/person-artifacts/share-output";
import { ApiError, api } from "@/lib/api";
import type { Artifact } from "@/lib/types";
import { offered, pick } from "./pick";

const session = vi.hoisted(() => ({ org: "northwind", orgs: [] as Record<string, unknown>[], moreOrgs: false }));
vi.mock("@/lib/session", () => ({ useSession: () => session }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, members: vi.fn(), allProjects: vi.fn(), orgGroups: vi.fn(), orgs: vi.fn(), artifactShares: vi.fn() } };
});
const mocks = vi.hoisted(() => ({
  artifact: vi.fn(),
  artifactVersion: vi.fn(),
  artifactExport: vi.fn(),
  artifactGrants: vi.fn(),
  shareArtifact: vi.fn(),
  shareOutput: vi.fn(),
  unshareArtifact: vi.fn(),
  publishArtifact: vi.fn(),
  keepArtifact: vi.fn(),
  unkeepArtifact: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const LEA = { id: "g1", subject_type: "user", subject: "u2", display: "Lea Martin", role: "viewer", created_by: "u1", created_at: "2026-12-13T10:00:00Z" };
const grants = (held: unknown[]) => ({ sharing: "all", published_version: held.length ? 1 : null, published_at: null, grants: held });
/** The person's share of `spec`: the copy's version is its own, and never shown for the ticket's. */
const mine = (more: Record<string, unknown> = {}) => ({ output: "spec", artifact_id: "a9", published_version: 2, suspended: false, ...more });
/** What the ticket's list of artifacts says of the person's shares, and of the ticket's own organisation. */
const shares = (...held: ReturnType<typeof mine>[]) => vi.mocked(api.artifactShares).mockResolvedValue({ org: "acme", shares: held });
const output = (version: number, more: Partial<Artifact> = {}) =>
  ({ name: "spec", type: "markdown", kind: "markdown", media_type: "text/markdown", version, digest: "sha256:0", size: 4, produced_by: { run_id: "r1" }, ...more }) as Artifact;
const refused = (status: number, code: string, more: Record<string, unknown> = {}) => new ApiError(status, { title: "Refused", detail: "the server's own words", code, ...more } as never);

const inClient = (children: React.ReactNode) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{children}</QueryClientProvider>);
const fromTicket = (version = 4) => inClient(<ShareOutput itemId="w1" artifact={output(version)} latest={4} />);
const button = () => screen.findByRole("button", { name: "Share" });
async function open() {
  await waitFor(async () => expect(await button()).toBeEnabled());
  fireEvent.click(await button());
  return within(await screen.findByRole("dialog"));
}
async function shareWithLea(dialog: Awaited<ReturnType<typeof open>>) {
  await pick(dialog.getByLabelText("Member"), "u2");
  fireEvent.click(within(dialog.getByTestId("share-form")).getByRole("button", { name: "Share" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  session.orgs = [{ slug: "northwind", name: "Northwind" }, { slug: "acme", name: "Acme" }];
  // The ticket belongs to another organisation than the one in view.
  shares();
  vi.mocked(api.members).mockResolvedValue({ items: [{ org: "acme", role: "contributor", user_id: "u2", email: "lea@acme.test" }], meta: { has_more: false } } as never);
  vi.mocked(api.allProjects).mockResolvedValue([] as never);
  vi.mocked(api.orgGroups).mockResolvedValue({ items: [], meta: { has_more: false } } as never);
  mocks.artifactGrants.mockResolvedValue(grants([LEA]));
  mocks.shareOutput.mockResolvedValue({});
  mocks.publishArtifact.mockResolvedValue({});
});

describe("sharing an output from its ticket", () => {
  it("opens the dialog on an output not shared yet, says what a reader is told, and shares the version in view through the ticket", async () => {
    fromTicket(4);
    expect(screen.getByTestId("output-shared-state")).toHaveTextContent("Only people who read the ticket read it.");
    const dialog = await open();
    expect(dialog.getByTestId("share-reads")).toHaveTextContent("The people you share it with will read version 4.");
    expect(dialog.getByText(/is told that it comes from a ticket: not which one, nor its project/)).toBeInTheDocument();
    // There is no artifact yet: nothing of one is asked.
    expect(mocks.artifactGrants).not.toHaveBeenCalled();

    shares(mine({ published_version: 4 }));
    await shareWithLea(dialog);
    await waitFor(() => expect(mocks.shareOutput).toHaveBeenCalledWith("w1", "spec", { subject_type: "user", subject: "u2", version: 4, confirm_restricted: false, role: "viewer" }));
    // The first share made the artifact: the dialog now says who reads it.
    expect(await dialog.findByText("Lea Martin")).toBeInTheDocument();
    expect(mocks.artifactGrants).toHaveBeenCalledWith("a9");
    expect(mocks.shareArtifact).not.toHaveBeenCalled();
    expect(screen.getByTestId("output-shared-state")).toHaveTextContent("You share it: its readers see version 4.");
  });

  it("offers the members of the ticket's organisation, not of the one in view", async () => {
    fromTicket();
    const field = (await open()).getByLabelText("Member");
    fireEvent.click(field);
    await waitFor(() => expect(offered(field)).toContain("u2"));
    expect(vi.mocked(api.members).mock.calls.every(([org]) => org === "acme")).toBe(true);
  });

  it("says the readers see version 2 while the ticket is at version 4, and publishes the ticket's version", async () => {
    shares(mine());
    fromTicket(4);
    expect(await screen.findByText("You share it: its readers see version 2, the ticket is at version 4.")).toBeInTheDocument();
    const dialog = await open();
    expect(await dialog.findByText("Readers see version 2, the ticket is at version 4.")).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Publish version 4" }));
    await waitFor(() => expect(mocks.publishArtifact).toHaveBeenCalledWith("a9", { source_version: 4, confirm_restricted: false }));
  });

  it("asks twice for a restricted ticket, and names the ticket's restricted sources", async () => {
    mocks.shareOutput.mockRejectedValueOnce(refused(409, "restricted_confirmation_required", { version: 4, restricted_sources: ["Payroll"] }));
    fromTicket(4);
    const dialog = await open();
    await shareWithLea(dialog);
    const confirm = within(await dialog.findByTestId("share-confirm"));
    expect(confirm.getByText("The ticket read restricted content from:")).toBeInTheDocument();
    expect(confirm.getByRole("listitem")).toHaveTextContent("Payroll");
    fireEvent.click(confirm.getByRole("button", { name: "Share anyway" }));
    await waitFor(() => expect(mocks.shareOutput).toHaveBeenLastCalledWith("w1", "spec", { subject_type: "user", subject: "u2", version: 4, confirm_restricted: true, role: "viewer" }));
  });

  it("says that its readers read nothing once the ticket was marked, and lets the owner confirm the version again", async () => {
    shares(mine({ published_version: 4, suspended: true }));
    fromTicket(4);
    expect(await screen.findByText(/its readers read nothing: the ticket read restricted content since/)).toBeInTheDocument();
    const dialog = await open();
    expect(await dialog.findByTestId("share-suspended")).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Confirm version 4" }));
    await waitFor(() => expect(mocks.publishArtifact).toHaveBeenCalledWith("a9", { source_version: 4, confirm_restricted: false }));
  });

  it.each([
    ["organisation_role_required", "You only hold a role in this project"],
    ["too_large", "It is too large to share"],
    ["too_many", "You already hold a copy of as many outputs"],
    ["source_not_readable", "You no longer read the ticket it comes from"],
  ])("says %s in a sentence", async (code, words) => {
    mocks.shareOutput.mockRejectedValueOnce(refused(422, code));
    fromTicket();
    const dialog = await open();
    await shareWithLea(dialog);
    expect(await dialog.findByText(new RegExp(words))).toBeInTheDocument();
  });

  it("is off before a click when the ticket's organisation shares nothing, not when the one in view does not", async () => {
    session.orgs = [{ slug: "northwind", name: "Northwind", artifacts_sharing: "off" }, { slug: "acme", name: "Acme" }];
    const { unmount } = fromTicket();
    await waitFor(async () => expect(await button()).toBeEnabled());
    unmount();
    session.orgs = [{ slug: "northwind", name: "Northwind" }, { slug: "acme", name: "Acme", artifacts_sharing: "off" }];
    fromTicket();
    expect(await screen.findByText("Your organisation does not let its members share artifacts.")).toBeInTheDocument();
    expect(await button()).toBeDisabled();
  });

  it("is not offered for what the server makes no copy of", () => {
    expect(isSharedOutput(output(1))).toBe(true);
    for (const type of ["level", "metric", "keyvalue", "diff"] as const) expect(isSharedOutput(output(1, { type }))).toBe(false);
    expect(isSharedOutput(output(1, { handed_by: "person" }))).toBe(false);
  });
});

describe("the copy's own viewer", () => {
  const source = (more: Record<string, unknown> = {}) => ({ output: "spec", readable: true, work_item_id: "w1", key: "PAY-42", title: "Refunds", project: "billing-api", latest_version: 4, version: 2, published_version: 2, suspended: false, ...more });
  const head = (more: Record<string, unknown> = {}) => ({
    id: "a9",
    name: "spec",
    title: "spec",
    layout: "document",
    org: "acme",
    origin: "work-item:w1",
    origin_exists: false,
    kept: true,
    kept_at: "2026-12-13T10:00:00Z",
    version: 1,
    type: "markdown",
    media_type: "text/markdown",
    size: 4,
    restricted: false,
    shared: true,
    published_version: 1,
    published_at: "2026-12-13T10:00:00Z",
    versions: { items: [output(1)], meta: { has_more: false } },
    source: source(),
    ...more,
  });
  const view = async (more: Record<string, unknown> = {}) => {
    mocks.artifact.mockResolvedValue(head(more));
    mocks.artifactExport.mockResolvedValue(new Blob(["spec"]));
    inClient(<ArtifactViewer artifact={{ id: "a9", name: "spec" }} version={1} latest={1} onSelect={() => {}} />);
    return screen.findByTestId("copied-from");
  };

  it("leads back to the ticket and publishes in the ticket's numbers", async () => {
    const from = await view();
    expect(from).toHaveTextContent("Copied from spec, version 2, of a ticket.");
    expect(within(from).getByRole("link", { name: "Open ticket PAY-42" })).toHaveAttribute("href", "/p/billing-api/items/w1");
    expect(screen.getByTestId("artifact-shared-state")).toHaveTextContent("its readers see version 2, the ticket is at version 4.");
    // Its own toggle would be refused: a copy belongs to no discussion.
    expect(screen.getByRole("button", { name: "Keep" })).toBeDisabled();
    const dialog = await open();
    fireEvent.click(await dialog.findByRole("button", { name: "Publish version 4" }));
    await waitFor(() => expect(mocks.publishArtifact).toHaveBeenCalledWith("a9", { source_version: 4, confirm_restricted: false }));
  });

  it("names no ticket its owner no longer reads: nothing more is shared from it, and a reader is still removed", async () => {
    const from = await view({ source: source({ readable: false, work_item_id: null, key: null, title: null, project: null, latest_version: null }) });
    expect(from).toHaveTextContent("A ticket you no longer read");
    expect(within(from).queryByRole("link")).toBeNull();
    const dialog = await open();
    expect(await dialog.findByTestId("share-forbidden")).toHaveTextContent("You no longer read the ticket it comes from");
    expect(within(dialog.getByTestId("share-form")).getByRole("button", { name: "Share" })).toBeDisabled();
    fireEvent.click(dialog.getByRole("button", { name: "Remove Lea Martin" }));
    await waitFor(() => expect(mocks.unshareArtifact).toHaveBeenCalledWith("a9", "g1"));
  });
});
