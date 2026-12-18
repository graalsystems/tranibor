// SPDX-License-Identifier: Apache-2.0
/**
 * The share dialog (S95-07, ADR 0295 §7 to §10): which version others read, what it was made from, who reads it,
 * one more subject, the second confirmation of a restricted version as the server asks for it, publishing a later
 * version, and each refusal said in a sentence. Then the gesture that opens it from the viewer.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ArtifactViewer } from "@/components/ask/artifact-viewer";
import { ShareDialog } from "@/components/person-artifacts/share-dialog";
import { ApiError, api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { offered, pick } from "./pick";

const session = vi.hoisted(() => ({ org: "northwind", orgs: [{ slug: "northwind", name: "Northwind" }] as Record<string, unknown>[], moreOrgs: false }));
vi.mock("@/lib/session", () => ({ useSession: () => session }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, members: vi.fn(), allProjects: vi.fn(), orgGroups: vi.fn(), orgs: vi.fn() } };
});
const mocks = vi.hoisted(() => ({
  artifact: vi.fn(),
  artifactVersion: vi.fn(),
  artifactExport: vi.fn(),
  artifactGrants: vi.fn(),
  shareArtifact: vi.fn(),
  unshareArtifact: vi.fn(),
  publishArtifact: vi.fn(),
  keepArtifact: vi.fn(),
  unkeepArtifact: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const grant = (id: string, subject_type: string, subject: string, display: string) => ({ id, subject_type, subject, display, role: "viewer", created_by: "u1", created_at: "2026-12-13T10:00:00Z" });
const LEA = grant("g1", "user", "u2", "Lea Martin");
const FINANCE = grant("g2", "group", "finance", "finance");
/** What `GET /artifacts/{id}/grants` answers. */
const grants = (held: unknown[] = [], more: Record<string, unknown> = {}) => ({
  sharing: "all",
  published_version: held.length ? 2 : null,
  published_at: held.length ? "2026-12-13T10:00:00Z" : null,
  grants: held,
  ...more,
});
const HANDBOOK = { kind: "knowledge", ref: { base: "handbook" }, label: "Handbook", restricted: false };
const MINUTES = { kind: "knowledge", ref: { base: "board" }, label: "Board minutes", restricted: true };
const revision = (version: number, more: Record<string, unknown> = {}) => ({
  name: "plan",
  type: "markdown",
  kind: "markdown",
  media_type: "text/markdown",
  version,
  digest: "sha256:0",
  size: 42,
  produced_by: { run_id: "assistant:c1" },
  restricted: false,
  provenance: { sources: [HANDBOOK, { kind: "web", ref: { host: "example.org" }, label: "example.org", restricted: false }] },
  ...more,
});
const refused = (status: number, code: string | undefined, more: Record<string, unknown> = {}) => new ApiError(status, { title: "Refused", detail: "the server's own words", code, ...more } as never);
const CONFIRM = refused(409, "restricted_confirmation_required", { version: 2, restricted_sources: ["Board minutes", "Payroll"] });

function open(version = 2) {
  const onClose = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ShareDialog id="a1" org="northwind" name="Plan" version={version} onClose={onClose} />
    </QueryClientProvider>,
  );
  return { onClose };
}
const dialog = () => screen.findByRole("dialog", { name: "Share Plan" });
const form = async () => within(await dialog()).findByTestId("share-form");
const shareButton = async () => within(await form()).getByRole("button", { name: "Share" });
/** Presses Share, which waits for what the version was made from. */
async function clickShare() {
  await waitFor(async () => expect(await shareButton()).toBeEnabled());
  fireEvent.click(await shareButton());
}
/** Picks the member the picker found, as a person does: the kind is "a member" by default. */
async function pickLea() {
  await pick(within(await form()).getByLabelText("Member"), "u2");
}
async function shareWithLea() {
  await pickLea();
  await clickShare();
}

beforeEach(() => {
  vi.clearAllMocks();
  session.orgs = [{ slug: "northwind", name: "Northwind" }];
  session.moreOrgs = false;
  vi.mocked(api.members).mockResolvedValue({ items: [{ org: "northwind", role: "contributor", user_id: "u2", email: "lea@northwind.test" }], meta: { has_more: false } } as never);
  vi.mocked(api.orgGroups).mockResolvedValue({ items: [{ slug: "finance", name: "Finance" }] } as never);
  vi.mocked(api.allProjects).mockResolvedValue([{ slug: "billing", name: "Billing" }] as never);
  mocks.artifactGrants.mockResolvedValue(grants());
  mocks.artifactVersion.mockImplementation(async (_id: string, version: number) => revision(version));
  mocks.shareArtifact.mockResolvedValue(grants([LEA]));
  mocks.unshareArtifact.mockResolvedValue(undefined);
  mocks.publishArtifact.mockResolvedValue({});
});

describe("the share dialog", () => {
  it("says which version will be read, the plain fact, and what that version was made from, before anything is shared", async () => {
    open(2);
    const shown = await dialog();
    expect(await within(shown).findByTestId("share-reads")).toHaveTextContent("The people you share it with will read version 2.");
    expect(within(shown).getByText("A reader gets what the artifact says, whatever their own rights at the sources it was made from.")).toBeInTheDocument();
    const made = await within(shown).findByRole("region", { name: "Made from" });
    expect(within(made).getByText("Handbook")).toBeInTheDocument();
    expect(within(made).getByText("example.org")).toBeInTheDocument();
    expect(within(made).queryByText("Restricted")).not.toBeInTheDocument();
    expect(mocks.artifactVersion).toHaveBeenCalledWith("a1", 2);
    expect(within(shown).getByTestId("share-nobody")).toHaveTextContent("Nobody else reads it yet.");
    // Nothing was asked of the server but what is read: no share before the person asks for one.
    expect(mocks.shareArtifact).not.toHaveBeenCalled();
    expect(await shareButton()).toBeDisabled();
  });

  it("shares with a member: the first share names the version in view, and the list is read again", async () => {
    open(2);
    await dialog();
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    await shareWithLea();
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "viewer" }));
    const list = await within(await dialog()).findByTestId("share-grants");
    expect(within(list).getByText("Lea Martin")).toBeInTheDocument();
    expect(list).toHaveTextContent("person");
    expect(await within(await dialog()).findByTestId("share-reads")).toHaveTextContent(`Its readers read version 2, published on ${shortDate("2026-12-13T10:00:00Z")}.`);
    expect(mocks.artifactGrants).toHaveBeenCalledTimes(2);
  });

  it("names the published version and what IT was made from when the one in view is later, and a later share does not move it", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    mocks.artifactVersion.mockImplementation(async (_id: string, version: number) => revision(version, version === 2 ? { restricted: true, provenance: { sources: [MINUTES] } } : {}));
    open(3);
    const made = await within(await dialog()).findByRole("region", { name: "Made from" });
    // Its readers read version 2: its sources are the ones named, not those of the version in view.
    expect(mocks.artifactVersion).toHaveBeenCalledWith("a1", 2);
    expect(within(made).getByText("Board minutes")).toBeInTheDocument();
    expect(within(made).getAllByText("Restricted")).toHaveLength(2);
    await shareWithLea();
    // A later share names the published version, not the one in view: a confirmation that names none is refused.
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "viewer" }));
  });

  it("confirms a later share of a restricted version by naming the published version", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([FINANCE]));
    mocks.shareArtifact.mockRejectedValueOnce(CONFIRM);
    open(3);
    await shareWithLea();
    fireEvent.click(await within(await dialog()).findByRole("button", { name: "Share anyway" }));
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenLastCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: true, role: "viewer" }));
  });

  it("shows a group under the spelling the server keeps, not the one typed", async () => {
    open(1);
    const within_ = within(await form());
    fireEvent.change(within_.getByLabelText("Share with"), { target: { value: "group" } });
    fireEvent.change(within_.getByLabelText("Group"), { target: { value: "FINANCE" } });
    mocks.artifactGrants.mockResolvedValue(grants([FINANCE], { published_version: 1 }));
    await clickShare();
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: "group", subject: "FINANCE", version: 1, confirm_restricted: false, role: "viewer" }));
    const held = await within(await dialog()).findByTestId("share-grants");
    expect(within(held).getByText("finance")).toBeInTheDocument();
    expect(within(held).queryByText("FINANCE")).not.toBeInTheDocument();
  });

  it.each([
    ["group", "Group", "finance"],
    ["project", "Project", "billing"],
  ])("shares with a %s the organisation lists", async (kind, field, subject) => {
    open(1);
    const within_ = within(await form());
    fireEvent.change(within_.getByLabelText("Share with"), { target: { value: kind } });
    await pick(within_.getByLabelText(field), subject);
    await clickShare();
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: kind, subject, version: 1, confirm_restricted: false, role: "viewer" }));
  });

  it("finds a member by name or address in one field, and shares with nobody the organisation does not know", async () => {
    open(1);
    const field = within(await form()).getByLabelText("Member");
    fireEvent.click(field);
    fireEvent.change(field, { target: { value: "ana@example.org" } });
    // The server searches; an address it does not know is never a subject, so there is nothing to share with.
    await waitFor(() => expect(vi.mocked(api.members).mock.calls.some((call) => JSON.stringify(call).includes("ana@example.org"))).toBe(true));
    expect(offered(field)).not.toContain("ana@example.org");
    fireEvent.blur(field);
    expect(field).toHaveValue("");
    expect(await shareButton()).toBeDisabled();
  });

  it("shares with the whole organisation without naming anyone", async () => {
    open(2);
    const within_ = within(await form());
    expect([...(within_.getByLabelText("Share with") as HTMLSelectElement).options].map((o) => o.textContent)).toEqual(["a member", "a group", "a project", "the organisation"]);
    fireEvent.change(within_.getByLabelText("Share with"), { target: { value: "org" } });
    expect(within_.getByText("Every member of the organisation.")).toBeInTheDocument();
    await clickShare();
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: "org", version: 2, confirm_restricted: false, role: "viewer" }));
  });

  it("asks again for a restricted version when the server says so, names its restricted sources, and shares once confirmed", async () => {
    mocks.shareArtifact.mockRejectedValueOnce(CONFIRM);
    open(2);
    await dialog();
    await shareWithLea();
    const step = await within(await dialog()).findByTestId("share-confirm");
    expect(step).toHaveTextContent("Version 2 is restricted");
    expect(within(step).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Board minutes", "Payroll"]);
    expect(step).toHaveTextContent("Its readers will get what it says, even those who may not read that content themselves.");
    // The first request was not confirmed, and nothing else was sent while the question stands.
    expect(mocks.shareArtifact).toHaveBeenCalledTimes(1);
    expect(mocks.shareArtifact).toHaveBeenLastCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "viewer" });
    expect(within(await dialog()).queryByTestId("share-form")).not.toBeInTheDocument();
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    fireEvent.click(within(step).getByRole("button", { name: "Share anyway" }));
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenLastCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: true, role: "viewer" }));
    expect(mocks.shareArtifact).toHaveBeenCalledTimes(2);
    expect(await within(await dialog()).findByTestId("share-grants")).toHaveTextContent("Lea Martin");
    expect(within(await dialog()).queryByTestId("share-confirm")).not.toBeInTheDocument();
  });

  it("shares nothing when the person does not confirm, and says so plainly when the restricted read names no source", async () => {
    mocks.shareArtifact.mockRejectedValueOnce(refused(409, "restricted_confirmation_required", { version: 2, restricted_sources: [] }));
    open(2);
    await dialog();
    await shareWithLea();
    const step = await within(await dialog()).findByTestId("share-confirm");
    expect(step).toHaveTextContent("It was written after its discussion read restricted content.");
    expect(within(step).queryByRole("listitem")).not.toBeInTheDocument();
    fireEvent.click(within(step).getByRole("button", { name: "Cancel" }));
    expect(await form()).toBeInTheDocument();
    expect(mocks.shareArtifact).toHaveBeenCalledTimes(1);
  });

  it.each([
    [403, "sharing_off", {}, "Your organisation does not let its members share artifacts: nobody else reads this one."],
    [403, "restricted_not_shared", { version: 2 }, "Version 2 is restricted, and your organisation does not let a restricted version be shared."],
    [409, "already_published", { published_version: 1 }, "Version 1 is the one its readers see: publish this version first, then share."],
    [409, "too_many_grants", {}, "It is already shared with as many people, groups and projects as an artifact takes: share it with a group, a project or the organisation instead."],
    [409, "nothing_to_share", {}, "It has no version to share yet."],
    [409, "not_shared", {}, "It is shared with nobody: share it, and this version is published."],
    [422, "subject_is_owner", {}, "It is yours: you already read it, so it is not shared with you."],
    // Another 422 is not about the subject: the server's own words, never "no such person".
    [422, "confirmation_names_no_version", {}, "It could not be done: the server's own words"],
    [422, undefined, {}, "It could not be done: the server's own words"],
    [422, "unknown_subject", {}, "It cannot be shared with that name: no such person, group or project exists in this organisation, or it is one you may not name."],
    [500, undefined, {}, "It could not be done: the server's own words"],
  ])("says a refusal in one sentence (%i %s)", async (status, code, more, sentence) => {
    mocks.shareArtifact.mockRejectedValueOnce(refused(status, code, more));
    open(2);
    await dialog();
    await shareWithLea();
    expect(await within(await dialog()).findByText(sentence)).toBeInTheDocument();
    // A refusal is not a question: nothing is asked again, and the form is still there.
    expect(within(await dialog()).queryByTestId("share-confirm")).not.toBeInTheDocument();
    expect(mocks.shareArtifact).toHaveBeenCalledTimes(1);
    expect(await form()).toBeInTheDocument();
  });

  it("removes a grant and reads the list again", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA, FINANCE]));
    open(2);
    const list = await within(await dialog()).findByTestId("share-grants");
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    mocks.artifactGrants.mockResolvedValue(grants([FINANCE]));
    fireEvent.click(within(list).getByRole("button", { name: "Remove Lea Martin" }));
    await waitFor(() => expect(mocks.unshareArtifact).toHaveBeenCalledWith("a1", "g1"));
    await waitFor(() => expect(within(list).queryByText("Lea Martin")).not.toBeInTheDocument());
    expect(within(list).getByText("finance")).toBeInTheDocument();
  });

  it("offers to publish the version in view when the readers see another, and publishes it", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    open(3);
    const state = await within(await dialog()).findByTestId("share-publish");
    expect(state).toHaveTextContent("Readers see version 2: you are on version 3.");
    await waitFor(() => expect(within(state).getByRole("button", { name: "Publish version 3" })).toBeEnabled());
    mocks.artifactGrants.mockResolvedValue(grants([LEA], { published_version: 3 }));
    fireEvent.click(within(state).getByRole("button", { name: "Publish version 3" }));
    await waitFor(() => expect(mocks.publishArtifact).toHaveBeenCalledWith("a1", { version: 3, confirm_restricted: false }));
    // Published: the readers see the version in view, and there is nothing left to publish.
    await waitFor(async () => expect(within(await dialog()).queryByTestId("share-publish")).not.toBeInTheDocument());
    expect(within(await dialog()).getByTestId("share-reads")).toHaveTextContent("Its readers read version 3");
  });

  it("names what the version to publish was made from before it is published, apart from what the readers read now", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    let answer: (value: unknown) => void = () => {};
    mocks.artifactVersion.mockImplementation((_id: string, version: number) =>
      version === 3 ? new Promise((resolve) => (answer = resolve)) : Promise.resolve(revision(version)),
    );
    open(3);
    const state = await within(await dialog()).findByTestId("share-publish");
    await waitFor(() => expect(mocks.artifactVersion).toHaveBeenCalledWith("a1", 3));
    // Not before its sources are named.
    expect(within(state).getByRole("button", { name: "Publish version 3" })).toBeDisabled();
    answer(revision(3, { restricted: true, provenance: { sources: [MINUTES] } }));
    const made = await within(state).findByRole("region", { name: "Version 3 was made from" });
    expect(within(made).getByText("Board minutes")).toBeInTheDocument();
    expect(within(made).queryByText("Handbook")).not.toBeInTheDocument();
    expect(within(state).getByRole("button", { name: "Publish version 3" })).toBeEnabled();
    expect(within(await within(await dialog()).findByRole("region", { name: "Made from" })).getByText("Handbook")).toBeInTheDocument();
  });

  it("does not offer to publish a restricted version where none may be shared, and still shares the published one", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA], { sharing: "not_restricted" }));
    mocks.artifactVersion.mockImplementation(async (_id: string, version: number) => revision(version, version === 3 ? { restricted: true, provenance: { sources: [MINUTES] } } : {}));
    open(3);
    const state = await within(await dialog()).findByTestId("share-publish");
    expect(await within(state).findByRole("note")).toHaveTextContent("Version 3 is restricted, and your organisation does not let a restricted version be shared.");
    expect(within(state).getByRole("button", { name: "Publish version 3" })).toBeDisabled();
    expect(screen.queryByTestId("share-forbidden")).not.toBeInTheDocument();
    await pickLea();
    expect(await shareButton()).toBeEnabled();
  });

  it("does not share before what the version was made from is named", async () => {
    let answer: (value: unknown) => void = () => {};
    mocks.artifactVersion.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    open(2);
    await dialog();
    await pickLea();
    expect(await shareButton()).toBeDisabled();
    answer(revision(2));
    await waitFor(async () => expect(await shareButton()).toBeEnabled());
  });

  it("offers nothing to publish while the readers see the version in view, or while nobody reads it", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    open(2);
    await within(await dialog()).findByTestId("share-grants");
    expect(screen.queryByTestId("share-publish")).not.toBeInTheDocument();
  });

  it("asks again before publishing a restricted version, as for a share", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA]));
    mocks.publishArtifact.mockRejectedValueOnce(refused(409, "restricted_confirmation_required", { version: 3, restricted_sources: ["Board minutes"] }));
    open(3);
    const publish = await within(await dialog()).findByRole("button", { name: "Publish version 3" });
    await waitFor(() => expect(publish).toBeEnabled());
    fireEvent.click(publish);
    const step = await within(await dialog()).findByTestId("share-confirm");
    expect(step).toHaveTextContent("Version 3 is restricted");
    expect(step).toHaveTextContent("Board minutes");
    expect(mocks.publishArtifact).toHaveBeenCalledTimes(1);
    fireEvent.click(within(step).getByRole("button", { name: "Publish anyway" }));
    await waitFor(() => expect(mocks.publishArtifact).toHaveBeenLastCalledWith("a1", { version: 3, confirm_restricted: true }));
    expect(mocks.shareArtifact).not.toHaveBeenCalled();
  });

  it("does not offer a share the organisation forbids: the setting off, said before a click", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA], { sharing: "off" }));
    open(3);
    expect(await within(await dialog()).findByTestId("share-forbidden")).toHaveTextContent("Your organisation does not let its members share artifacts: nobody else reads this one.");
    const within_ = within(await form());
    expect(within_.getByLabelText("Share with")).toBeDisabled();
    expect(await shareButton()).toBeDisabled();
    expect(within(await dialog()).getByRole("button", { name: "Publish version 3" })).toBeDisabled();
    // Who it was shared with is kept, and can still be removed.
    expect(within(await dialog()).getByRole("button", { name: "Remove Lea Martin" })).toBeEnabled();
    expect(within_.queryByRole("combobox", { name: "Member" })).not.toBeInTheDocument();
    expect(api.members).not.toHaveBeenCalled();
  });

  it("does not offer to share a restricted version where only what is not restricted may be shared, and offers the others", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([], { sharing: "not_restricted" }));
    mocks.artifactVersion.mockResolvedValue(revision(2, { restricted: true, provenance: { sources: [MINUTES] } }));
    open(2);
    expect(await within(await dialog()).findByTestId("share-forbidden")).toHaveTextContent("Version 2 is restricted, and your organisation does not let a restricted version be shared.");
    expect(await shareButton()).toBeDisabled();
  });

  it("offers a version that is not restricted under the same setting", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([], { sharing: "not_restricted" }));
    open(2);
    await within(await dialog()).findByRole("region", { name: "Made from" });
    expect(screen.queryByTestId("share-forbidden")).not.toBeInTheDocument();
    await pickLea();
    expect(await shareButton()).toBeEnabled();
  });

  it("leaves Escape to the list of suggestions while one is open, and stays open behind it", async () => {
    const { onClose } = open(2);
    const field = within(await form()).getByLabelText("Member");
    fireEvent.click(field);
    expect(field).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(field, { key: "Escape" });
    expect(field).toHaveAttribute("aria-expanded", "false");
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on its button and on Escape, which it keeps from whatever is open behind it", async () => {
    const { onClose } = open(2);
    const shown = await dialog();
    const behind = vi.fn();
    document.addEventListener("keydown", (event) => behind(event.defaultPrevented), { once: true });
    fireEvent.keyDown(shown, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(behind).toHaveBeenLastCalledWith(true);
    // The focus left the dialog (a button it was on was disabled): Escape is still the dialog's.
    document.addEventListener("keydown", (event) => behind(event.defaultPrevented), { once: true });
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(2);
    expect(behind).toHaveBeenCalledTimes(2);
    expect(behind).toHaveBeenLastCalledWith(true);
    // Another key is nobody's business.
    document.addEventListener("keydown", (event) => behind(event.defaultPrevented), { once: true });
    fireEvent.keyDown(document.body, { key: "a" });
    expect(behind).toHaveBeenLastCalledWith(false);
    fireEvent.click(within(shown).getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(3);
  });
});

describe("the role a grant holds (S97-09c, ADR 0314 §3)", () => {
  const editor = (held: ReturnType<typeof grant>) => ({ ...held, role: "editor" });

  it("offers viewer or editor, a viewer by default, and shares under the role chosen", async () => {
    open(2);
    const role = within(await form()).getByLabelText("Role");
    expect(role).toHaveValue("viewer");
    expect([...role.querySelectorAll("option")].map((option) => option.textContent)).toEqual(["viewer", "editor"]);
    fireEvent.change(role, { target: { value: "editor" } });
    expect(within(await dialog()).getByTestId("share-editor")).toHaveTextContent("An editor also changes the records the page keeps for everyone.");
    await shareWithLea();
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "editor" }));
  });

  it("shows each reader's role, and changes it by sharing again under the other role", async () => {
    mocks.artifactGrants.mockResolvedValue(grants([LEA, editor(FINANCE)]));
    open(2);
    const list = await within(await dialog()).findByTestId("share-grants");
    expect(within(list).getByLabelText("Role of Lea Martin")).toHaveValue("viewer");
    expect(within(list).getByLabelText("Role of finance")).toHaveValue("editor");
    fireEvent.change(within(list).getByLabelText("Role of Lea Martin"), { target: { value: "editor" } });
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenCalledWith("a1", { subject_type: "user", subject: "u2", version: 2, confirm_restricted: false, role: "editor" }));
    fireEvent.change(within(list).getByLabelText("Role of finance"), { target: { value: "viewer" } });
    await waitFor(() => expect(mocks.shareArtifact).toHaveBeenLastCalledWith("a1", { subject_type: "group", subject: "finance", version: 2, confirm_restricted: false, role: "viewer" }));
  });
});

/** The head as `GET /artifacts/{id}` gives it to its owner. */
const head = (more: Record<string, unknown> = {}) => ({
  id: "a1",
  org: "northwind",
  name: "plan",
  title: "Plan",
  layout: "document",
  origin: "c1",
  origin_exists: true,
  kept: false,
  version: 3,
  shared: false,
  published_version: null,
  created_at: "2026-12-13T08:00:00Z",
  updated_at: "2026-12-13T08:00:00Z",
  versions: { items: [3, 2, 1].map((version) => revision(version)), meta: { has_more: false } },
  ...more,
});

function viewer(version = 3) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ArtifactViewer artifact={{ id: "a1", name: "plan", title: "Plan", layout: "document" }} version={version} latest={3} onSelect={vi.fn()} />
    </QueryClientProvider>,
  );
}
const gesture = () => screen.findByRole("button", { name: "Share" });
const state = () => screen.getByTestId("artifact-shared-state");

describe("sharing from the viewer", () => {
  beforeEach(() => {
    mocks.artifact.mockResolvedValue(head());
    mocks.artifactExport.mockResolvedValue(new Blob(["# Plan"], { type: "text/markdown" }));
  });

  it("says that only its owner reads an artifact nobody was given, and opens the dialog on the version in view", async () => {
    viewer(2);
    await waitFor(async () => expect(await gesture()).toBeEnabled());
    expect(state()).toHaveTextContent("Only you read it.");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(await gesture());
    expect(await within(await dialog()).findByTestId("share-reads")).toHaveTextContent("The people you share it with will read version 2.");
  });

  it("says which version the readers see, whether or not it is the one in view", async () => {
    mocks.artifact.mockResolvedValue(head({ shared: true, published_version: 2, kept: true }));
    viewer(3);
    await waitFor(() => expect(state()).toHaveTextContent("Shared: its readers see version 2, not this one."));
  });

  it("says that the readers see the version in view when they do", async () => {
    mocks.artifact.mockResolvedValue(head({ shared: true, published_version: 3, kept: true }));
    viewer(3);
    await waitFor(() => expect(state()).toHaveTextContent("Shared: its readers see this version."));
  });

  it("keeps the artifact once it is shared: the head is read again, and Keep is pressed", async () => {
    viewer(3);
    await waitFor(async () => expect(await gesture()).toBeEnabled());
    expect(screen.getByRole("button", { name: "Keep" })).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(await gesture());
    await dialog();
    mocks.artifact.mockResolvedValue(head({ shared: true, published_version: 3, kept: true, kept_at: "2026-12-13T10:00:00Z" }));
    mocks.artifactGrants.mockResolvedValue(grants([LEA], { published_version: 3 }));
    await shareWithLea();
    await waitFor(() => expect(screen.getByRole("button", { name: "Keep" })).toHaveAttribute("aria-pressed", "true"));
    expect(state()).toHaveTextContent("Shared: its readers see this version.");
  });

  it("does not offer to stop keeping what others read, and says what to do first", async () => {
    mocks.artifact.mockResolvedValue(head({ shared: true, published_version: 3, kept: true }));
    viewer(3);
    const keep = await screen.findByRole("button", { name: "Keep" });
    await waitFor(() => expect(keep).toHaveAttribute("aria-pressed", "true"));
    expect(keep).toBeDisabled();
    expect(keep).toHaveAccessibleDescription("Kept while others read it: stop sharing it before you stop keeping it.");
    fireEvent.click(keep);
    expect(mocks.unkeepArtifact).not.toHaveBeenCalled();
  });

  it("says to stop sharing first when the server refuses to stop keeping an artifact it knows shared", async () => {
    // The head read before a share made elsewhere: the server knows better, and says so (409 `shared`).
    mocks.artifact.mockResolvedValue(head({ kept: true }));
    mocks.unkeepArtifact.mockRejectedValue(refused(409, "shared"));
    viewer(3);
    const keep = await screen.findByRole("button", { name: "Keep" });
    await waitFor(() => expect(keep).toBeEnabled());
    fireEvent.click(keep);
    expect(await screen.findByText("Others read it, so it stays kept: stop sharing it first.")).toBeInTheDocument();
    expect(screen.queryByText(/Its discussion no longer exists/)).not.toBeInTheDocument();
    expect(keep).toHaveAttribute("aria-pressed", "true");
  });

  it("does not offer to share where the person's one organisation lets nothing be shared", async () => {
    session.orgs = [{ slug: "northwind", name: "Northwind", artifacts_sharing: "off" }];
    viewer(3);
    await waitFor(() => expect(mocks.artifact).toHaveBeenCalled());
    await waitFor(() => expect(state()).toHaveTextContent("Your organisation does not let its members share artifacts."));
    expect(await gesture()).toBeDisabled();
  });

  it("reads the setting of the artifact's own organisation, whichever the person has in view", async () => {
    session.org = "northwind";
    session.orgs = [
      { slug: "northwind", name: "Northwind" },
      { slug: "acme", name: "Acme", artifacts_sharing: "off" },
    ];
    mocks.artifact.mockResolvedValue(head({ org: "acme" }));
    viewer(3);
    await waitFor(() => expect(state()).toHaveTextContent("Your organisation does not let its members share artifacts."));
    expect(await gesture()).toBeDisabled();
    expect(api.orgs).not.toHaveBeenCalled();

    // The one in view forbids it, and the artifact's does not.
    session.orgs = [
      { slug: "northwind", name: "Northwind", artifacts_sharing: "off" },
      { slug: "acme", name: "Acme" },
    ];
    viewer(3);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Share" })[1]).toBeEnabled());
  });

  it("asks for the artifact's organisation when the session holds only some of the person's", async () => {
    session.moreOrgs = true;
    vi.mocked(api.orgs).mockResolvedValue({ items: [{ slug: "acme", name: "Acme", artifacts_sharing: "off" }], meta: { has_more: false } } as never);
    mocks.artifact.mockResolvedValue(head({ org: "acme" }));
    viewer(3);
    await waitFor(() => expect(state()).toHaveTextContent("Your organisation does not let its members share artifacts."));
    expect(api.orgs).toHaveBeenCalledWith({ slug: "acme" });
    expect(await gesture()).toBeDisabled();
  });

  it("offers the members of the artifact's organisation, not of the one in view", async () => {
    session.orgs = [{ slug: "northwind", name: "Northwind" }, { slug: "acme", name: "Acme" }];
    mocks.artifact.mockResolvedValue(head({ org: "acme" }));
    viewer(3);
    await waitFor(async () => expect(await gesture()).toBeEnabled());
    fireEvent.click(await gesture());
    await form();
    await waitFor(() => expect(api.members).toHaveBeenCalled());
    expect(vi.mocked(api.members).mock.calls.every(([org]) => org === "acme")).toBe(true);
  });

  it("still opens the dialog for what is shared already where nothing may be shared: its owner may remove who reads it", async () => {
    session.orgs = [{ slug: "northwind", name: "Northwind", artifacts_sharing: "off" }];
    mocks.artifact.mockResolvedValue(head({ shared: true, published_version: 3, kept: true }));
    viewer(3);
    await waitFor(async () => expect(await gesture()).toBeEnabled());
  });

  it("says the server's own words for a refusal to stop keeping that names neither reason", async () => {
    mocks.artifact.mockResolvedValue(head({ kept: true }));
    mocks.unkeepArtifact.mockRejectedValue(refused(409, undefined));
    viewer(3);
    const keep = await screen.findByRole("button", { name: "Keep" });
    await waitFor(() => expect(keep).toBeEnabled());
    fireEvent.click(keep);
    expect(await screen.findByText("It could not be changed: the server's own words")).toBeInTheDocument();
  });
});
