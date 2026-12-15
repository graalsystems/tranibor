// SPDX-License-Identifier: Apache-2.0
/**
 * The demo of sharing an artifact (S95-07): the demo's API answers what the real one does, so that the dialog, the
 * artifact's page and "Shared with me" work without a server: the first share publishes and keeps, a restricted
 * version is refused until it is confirmed, the organisation's setting refuses and hides, a subject that does not
 * exist is a 422, and a reader is answered the published version only.
 */
import type { ArtifactGrants, ArtifactHead, ArtifactHeadDetail, SearchResults, SharedArtifactDetail, SharedArtifactPage, SharedOutput, WorkItemArtifactPage } from "@tranibor/contracts/api";
import type { Artifact } from "@tranibor/contracts/schemas";
import { describe, expect, it } from "vitest";
import { ApiError } from "@/lib/api";
import { mockApi, mockArtifactContent, mockArtifactExport } from "@/mocks/data";

const NOTES = "/artifacts/a-release-notes";
const REVIEW = "/artifacts/a-quarterly-review";
const GUIDE = "/artifacts/a-onboarding-guide";
const send = <T>(method: string, path: string, body?: unknown) => mockApi<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
/** The refusal a call is answered: its status and what its problem says. */
async function refusal(call: Promise<unknown>): Promise<{ status: number; code?: string; restricted_sources?: string[] }> {
  try {
    await call;
  } catch (error) {
    if (error instanceof ApiError) return { status: error.status, ...(error.problem as object) };
    throw error;
  }
  throw new Error("the call was not refused");
}
const setting = (artifacts_sharing: string | null) => send("PATCH", "/orgs/acme", { artifacts_sharing });

describe("the demo's sharing of an artifact", () => {
  it("shares, publishes, keeps and unshares as the API does", async () => {
    const before = await mockApi<ArtifactGrants>(`${NOTES}/grants`);
    expect(before).toEqual({ sharing: "all", published_version: null, published_at: null, grants: [] });
    await send("DELETE", `${NOTES}/keep`);

    const after = await send<ArtifactGrants>("POST", `${NOTES}/grants`, { subject_type: "user", subject: "lea@acme.dev", version: 1 });
    expect(after.published_version).toBe(1);
    expect(after.grants.map((grant) => [grant.subject_type, grant.subject, grant.display, grant.role])).toEqual([["user", "u2", "lea@acme.dev", "viewer"]]);
    // Asked again, nothing changes: one grant.
    expect((await send<ArtifactGrants>("POST", `${NOTES}/grants`, { subject_type: "user", subject: "u2" })).grants).toHaveLength(1);
    const head = await mockApi<ArtifactHeadDetail>(NOTES);
    expect([head.shared, head.published_version, head.kept]).toEqual([true, 1, true]);

    // A later share does not move the published version; publishing is its own gesture.
    expect(await refusal(send("POST", `${NOTES}/grants`, { subject_type: "org", version: 2 }))).toMatchObject({ status: 409, code: "already_published", published_version: 1 });
    const published = await send<ArtifactHead>("POST", `${NOTES}/publish`, { version: 2 });
    expect(published.published_version).toBe(2);
    const everyone = await send<ArtifactGrants>("POST", `${NOTES}/grants`, { subject_type: "org" });
    expect(everyone.grants.map((grant) => grant.display)).toEqual(["lea@acme.dev", "Northwind"]);

    for (const grant of everyone.grants) await send("DELETE", `${NOTES}/grants/${grant.id}`);
    const left = await mockApi<ArtifactHeadDetail>(NOTES);
    // Shared with nobody again: nothing is published, and it stays kept.
    expect([left.shared, left.published_version, left.kept]).toEqual([false, null, true]);
    expect(await refusal(send("POST", `${NOTES}/publish`, { version: 2 }))).toMatchObject({ status: 409, code: "not_shared" });
  });

  it("answers 422 for a subject that does not exist, for the person themselves and for no subject, each as the API names it", async () => {
    expect(await refusal(send("POST", `${NOTES}/grants`, { subject_type: "user", subject: "nobody@acme.dev" }))).toMatchObject({ status: 422, code: "unknown_subject" });
    expect(await refusal(send("POST", `${NOTES}/grants`, { subject_type: "user", subject: "u1" }))).toMatchObject({ status: 422, code: "subject_is_owner" });
    expect(await refusal(send("POST", `${NOTES}/grants`, { subject_type: "project", subject: "no-such-project" }))).toMatchObject({ status: 422, code: "unknown_subject" });
    expect((await refusal(send("POST", `${NOTES}/grants`, { subject_type: "group" }))).code).toBeUndefined();
    // A restricted version: an unknown subject is refused before any confirmation is asked for.
    expect(await refusal(send("POST", `${REVIEW}/grants`, { subject_type: "group", subject: "tranibor:elsewhere:finance", version: 1 }))).toMatchObject({ status: 422, code: "unknown_subject" });
    expect((await mockApi<ArtifactGrants>(`${NOTES}/grants`)).grants).toEqual([]);
  });

  it("refuses a restricted version until it is confirmed, naming its restricted sources, and follows the organisation's setting", async () => {
    const version = await mockApi<Artifact>(`${REVIEW}/versions/1`);
    expect(version.restricted).toBe(true);
    const share = { subject_type: "project", subject: "billing-api" };
    expect(await refusal(send("POST", `${REVIEW}/grants`, share))).toMatchObject({ status: 409, code: "restricted_confirmation_required", version: 1, restricted_sources: ["Board minutes"] });
    expect((await mockApi<ArtifactGrants>(`${REVIEW}/grants`)).grants).toEqual([]);

    await setting("not_restricted");
    expect(await refusal(send("POST", `${REVIEW}/grants`, { ...share, version: 1, confirm_restricted: true }))).toMatchObject({ status: 403, code: "restricted_not_shared" });
    await setting("off");
    expect(await refusal(send("POST", `${NOTES}/grants`, { subject_type: "org" }))).toMatchObject({ status: 403, code: "sharing_off" });
    expect((await mockApi<ArtifactGrants>(`${NOTES}/grants`)).sharing).toBe("off");
    await setting(null);

    // A confirmation names the version it confirms.
    expect(await refusal(send("POST", `${REVIEW}/grants`, { ...share, confirm_restricted: true }))).toMatchObject({ status: 422, code: "confirmation_names_no_version" });
    const confirmed = await send<ArtifactGrants>("POST", `${REVIEW}/grants`, { ...share, version: 1, confirm_restricted: true });
    // Others read it: it stays kept until its owner stops sharing it.
    expect(await refusal(send("DELETE", `${REVIEW}/keep`))).toMatchObject({ status: 409, code: "shared" });
    expect(confirmed.grants.map((grant) => [grant.subject, grant.display])).toEqual([["billing-api", "Billing API"]]);
    await send("DELETE", `${REVIEW}/grants/${confirmed.grants[0]!.id}`);
  });

  it("answers a reader the published version and who holds it, and nothing its owner decides", async () => {
    const listed = await mockApi<SharedArtifactPage>("/me/artifacts/shared");
    expect(listed.items.map((item) => [item.id, item.access, item.owner.display_name, item.published_version])).toEqual([["a-onboarding-guide", "reader", "Lea Martin", 3]]);
    expect(listed.items[0]).not.toHaveProperty("revision");
    const detail = await mockApi<SharedArtifactDetail>(GUIDE);
    expect(detail.access).toBe("reader");
    expect(detail.revision.provenance?.sources?.map((source) => source.kind)).toEqual(["knowledge", "connector", "file"]);
    expect(Object.keys(detail)).not.toEqual(expect.arrayContaining(["origin", "kept", "versions", "shared"]));
    expect((await mockApi<Artifact>(`${GUIDE}/versions/3`)).version).toBe(3);
    // Another version, the grants and every gesture are answered as for an artifact that does not exist.
    for (const call of [mockApi(`${GUIDE}/versions/2`), mockApi(`${GUIDE}/grants`), send("POST", `${GUIDE}/grants`, { subject_type: "org" }), send("POST", `${GUIDE}/publish`, { version: 3 }), mockApi("/artifacts/nothing-here")]) {
      expect((await refusal(call)).status).toBe(404);
    }
    // The organisation's setting is read at every read: off, nothing is shared with anyone.
    await setting("off");
    expect((await mockApi<SharedArtifactPage>("/me/artifacts/shared")).items).toEqual([]);
    expect((await refusal(mockApi(GUIDE))).status).toBe(404);
    await setting(null);
    expect((await mockApi<SharedArtifactPage>("/me/artifacts/shared")).items).toHaveLength(1);
  });

  it("finds in the search the artifacts kept and the one shared, by the title each is shown under (S95-16)", async () => {
    const found = async (q: string) =>
      (await mockApi<SearchResults>(`/orgs/acme/search?q=${encodeURIComponent(q)}&limit=5`)).groups?.find((group) => group.kind === "artifact")?.items ?? [];
    expect(await found("onboarding guide")).toEqual([{ kind: "artifact", key: "a-onboarding-guide", title: "Onboarding guide", detail: "Lea Martin", layout: null }]);
    expect(await found("quarterly")).toEqual([{ kind: "artifact", key: "a-quarterly-review", title: "Quarterly review", detail: "slides", layout: "slides" }]);
    // By its title alone: not by who shared it, nor by its id.
    expect([await found("lea martin"), await found("a-onboarding")]).toEqual([[], []]);
    await setting("off");
    expect(await found("onboarding guide")).toEqual([]);
    await setting(null);
    // One the person no longer keeps leaves the search with the list.
    await send("DELETE", `${NOTES}/keep`);
    expect(await found("release notes")).toEqual([]);
    await send("PUT", `${NOTES}/keep`);
    expect(await found("release notes")).toHaveLength(1);
  });

  it("shares an output of a ticket from a copy, publishes a later version of the ticket, and leads back to it", async () => {
    const TICKET = "/work-items/w1/artifacts";
    const before = await mockApi<WorkItemArtifactPage>(TICKET);
    expect(before.my_shares).toEqual([]);
    expect(await refusal(send("POST", `${TICKET}/diff/share`, { subject_type: "org" }))).toMatchObject({ status: 422, code: "type" });
    expect(await refusal(send("POST", `${TICKET}/spec_markdown/share`, { subject_type: "user", subject: "nobody@acme.dev" }))).toMatchObject({ status: 422, code: "unknown_subject" });
    // A refused share leaves no copy behind.
    const held = (await mockApi<{ items: ArtifactHead[] }>("/me/artifacts")).items.length;

    const made = await send<SharedOutput>("POST", `${TICKET}/spec_markdown/share`, { subject_type: "user", subject: "lea@acme.dev", version: 1 });
    expect(made.grants.grants.map((grant) => grant.display)).toEqual(["lea@acme.dev"]);
    expect(made.artifact.source).toMatchObject({ output: "spec_markdown", work_item_id: "w1", latest_version: 2, version: 1, published_version: 1 });
    expect((await mockApi<WorkItemArtifactPage>(TICKET)).my_shares).toEqual([{ output: "spec_markdown", artifact_id: made.artifact.id, published_version: 1, suspended: false }]);
    expect((await mockApi<{ items: ArtifactHead[] }>("/me/artifacts?kept=true")).items).toHaveLength(held + 1);
    // Another ticket says nothing of it.
    expect((await mockApi<WorkItemArtifactPage>("/work-items/w2/artifacts")).my_shares).toEqual([]);

    // Shared again at a later version: the one its readers read is published first, by name.
    expect(await refusal(send("POST", `${TICKET}/spec_markdown/share`, { subject_type: "org", version: 2 }))).toMatchObject({ status: 409, code: "already_published", published_version: 1 });
    const published = await send<ArtifactHead>("POST", `/artifacts/${made.artifact.id}/publish`, { source_version: 2 });
    expect(published.source).toMatchObject({ version: 2, published_version: 2 });
    expect(await (await mockArtifactExport(made.artifact.id, published.published_version!, "md")).text()).toBe(await (await mockArtifactContent("w1", "spec_markdown@2")).text());
    expect(await refusal(send("DELETE", `/artifacts/${made.artifact.id}/keep`))).toMatchObject({ status: 409 });

    for (const grant of made.grants.grants) await send("DELETE", `/artifacts/${made.artifact.id}/grants/${grant.id}`);
    expect((await mockApi<WorkItemArtifactPage>(TICKET)).my_shares).toEqual([]);
    expect(await refusal(send("DELETE", `/artifacts/${made.artifact.id}/keep`))).toMatchObject({ status: 409, code: "from_a_work_item" });
  });
});
