// SPDX-License-Identifier: Apache-2.0
/**
 * Back to a tool's discussion, and what an approval reads (S102-19, ADR 0341 §4 and §5). The tool's page opens the
 * discussion that wrote its current revision, a copy's own discussion for a copy; when that discussion is gone it says
 * so and starts a new one, which it opens. An offer's approval card shows, before the script, each revision's sentence
 * since the last approved one, the diff against it and the last replay's figures when the server sent them.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToolOffersAdmin } from "@/components/admin/tool-offers";
import { DiscussTool } from "@/components/person-artifacts/discuss-tool";
import { ApiError, api } from "@/lib/api";
import type { ArtifactHeadDetail } from "@/lib/assistants-api";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/artifacts/a9" }));

const mocks = vi.hoisted(() => ({
  artifactRecipe: vi.fn(),
  artifactOffers: vi.fn(),
  startToolDiscussion: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, toolOffers: vi.fn() } };
});

const head = (over: Partial<ArtifactHeadDetail> = {}): ArtifactHeadDetail =>
  ({
    id: "a9",
    org: "northwind",
    name: "totals.html",
    title: "Totals by team",
    origin: "d-current",
    origin_exists: true,
    version: 3,
    created_at: "2026-12-18T10:00:00Z",
    updated_at: "2026-12-19T10:00:00Z",
    versions: { items: [], meta: {} },
    ...over,
  }) as ArtifactHeadDetail;

const RECIPE = { artifact_id: "a9", revisions: [{ version: 1, last_version: 3, tools: [] }], current_version: 3 };

function show(node: ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  mocks.artifactRecipe.mockResolvedValue(RECIPE);
  mocks.artifactOffers.mockResolvedValue({ artifact_id: "a9", items: [], taken: null });
});

describe("Discuss this tool", () => {
  it("opens the discussion that wrote its current revision", async () => {
    show(<DiscussTool head={head()} />);
    const link = await screen.findByRole("link", { name: "Discuss this tool" });
    expect(link).toHaveAttribute("href", "/ask/d-current");
    expect(screen.queryByTestId("discuss-tool-start")).toBeNull();
  });

  it("opens a copy's own discussion, and says its script is not changed there", async () => {
    mocks.artifactOffers.mockResolvedValue({ artifact_id: "c1", items: [], taken: { offer: {}, newer: null, revoked: false } });
    show(<DiscussTool head={head({ id: "c1", origin: "d-copy" })} />);
    await waitFor(() => expect(screen.getByTestId("discuss-tool")).toHaveTextContent("Its script is its owner's"));
    expect(screen.getByRole("link", { name: "Discuss this tool" })).toHaveAttribute("href", "/ask/d-copy");
  });

  it("says a discussion that is gone and starts a new one, which it opens", async () => {
    mocks.startToolDiscussion.mockResolvedValue({ artifact_id: "a9", discussion_id: "d-new", version: 3, taken: false });
    show(<DiscussTool head={head({ origin_exists: false })} />);
    expect(await screen.findByTestId("discuss-tool-gone")).toHaveTextContent("was erased, or is no longer yours");
    expect(screen.queryByRole("link", { name: "Discuss this tool" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Start a new discussion with this tool" }));
    await waitFor(() => expect(mocks.startToolDiscussion).toHaveBeenCalledWith("a9"));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/ask/d-new"));
  });

  it("opens the discussion the server says is still the person's", async () => {
    mocks.startToolDiscussion.mockRejectedValue(new ApiError(409, { title: "open", code: "discussion_open", discussion_id: "d-back" } as never));
    show(<DiscussTool head={head({ origin_exists: false })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Start a new discussion with this tool" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/ask/d-back"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("draws nothing for an artifact without a recipe", async () => {
    mocks.artifactRecipe.mockRejectedValue(new ApiError(409, { title: "no recipe", code: "no_recipe" } as never));
    const { container } = show(<DiscussTool head={head()} />);
    await waitFor(() => expect(mocks.artifactRecipe).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

const offer = (over: Record<string, unknown> = {}) => ({
  id: "o2",
  artifact_id: "a9",
  title: "Totals by team",
  description: "The totals of a team, each week",
  owner: "Ana",
  version: 4,
  script_digest: `sha256:${"b".repeat(64)}`,
  script: "print('totals by team and region')\n",
  question: "The totals by team",
  tools: [],
  parameters: null,
  params: {},
  groups: ["finance"],
  state: "pending",
  created_at: "2026-12-19T10:00:00Z",
  takers: [],
  ...over,
});

describe("the approval card", () => {
  it("shows each revision's sentence, the diff against the approved revision and the replay's figures", async () => {
    vi.mocked(api.toolOffers).mockResolvedValue({
      items: [
        offer({
          review: {
            approved_version: 1,
            approved_offer_id: "o1",
            revisions: [
              { version: 3, script_digest: "sha256:c", summary: "Totals are split by team.", question: "Split by team" },
              { version: 4, script_digest: "sha256:d", summary: null, question: "Add the region" },
            ],
            diff: "--- version 1 (approved)\n+++ version 4 (offered)\n@@ -1 +1 @@\n-print('totals')\n+print('totals by team and region')\n",
            diff_truncated: false,
            replay: { run_id: "r1", figures: [{ name: "total_north", before: 120, after: 118, difference: -2 }] },
          },
        }),
      ],
      can_decide: true,
    } as never);
    show(<ToolOffersAdmin org="northwind" />);
    const card = await screen.findByTestId("tool-offer-review");
    expect(card).toHaveTextContent("Since revision 1, the last one approved:");
    const revisions = within(card).getByTestId("tool-offer-revisions");
    expect(revisions).toHaveTextContent("Revision 3 Totals are split by team.");
    expect(revisions).toHaveTextContent("Revision 4 Asked: Add the region");
    const diff = within(card).getByTestId("tool-offer-diff");
    expect(diff).toHaveTextContent("-print('totals')");
    expect(diff).toHaveTextContent("+print('totals by team and region')");
    expect(within(card).getByTestId("tool-offer-replay")).toHaveTextContent("total_north120118-2");
  });

  it("says a first offer and a revision never replayed; an offer without a review shows none", async () => {
    vi.mocked(api.toolOffers).mockResolvedValue({
      items: [
        offer({ review: { approved_version: null, revisions: [{ version: 1, script_digest: "sha256:c", question: "Totals" }], diff: null, replay: null } }),
        offer({ id: "o3", state: "approved" }),
      ],
      can_decide: true,
    } as never);
    show(<ToolOffersAdmin org="northwind" />);
    const card = await screen.findByTestId("tool-offer-review");
    expect(card).toHaveTextContent("No revision of this tool was approved before");
    expect(card).toHaveTextContent("It was not replayed on a previous run's data.");
    expect(within(card).queryByTestId("tool-offer-diff")).toBeNull();
    expect(within(screen.getByTestId("tool-offer-admin-o3")).queryByTestId("tool-offer-review")).toBeNull();
  });
});
