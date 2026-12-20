// SPDX-License-Identifier: Apache-2.0
/**
 * A tool offered to groups (S102-11, ADR 0338 §1) in the console: the owner offers the current revision of their
 * automation to groups and sees who took it and on which revision; a member sees the tools offered to them, takes one
 * and lands on their own copy, which says which tool it follows and moves to a newer approved revision; an
 * administrator reads the script, approves it for its digest, refuses or revokes it with a reason.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToolOffersAdmin } from "@/components/admin/tool-offers";
import { OfferedTools } from "@/components/person-artifacts/offered-tools";
import { groupsOf, ToolOffers } from "@/components/person-artifacts/tool-offers";
import { ApiError, api } from "@/lib/api";
import { pick } from "./pick";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/artifacts" }));

const mocks = vi.hoisted(() => ({
  artifactOffers: vi.fn(),
  offerArtifactTool: vi.fn(),
  withdrawToolOffer: vi.fn(),
  followToolOffer: vi.fn(),
  toolsOfferedToMe: vi.fn(),
  takeToolOffer: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, orgGroups: vi.fn(), toolOffers: vi.fn(), approveToolOffer: vi.fn(), refuseToolOffer: vi.fn(), revokeToolOffer: vi.fn() },
  };
});

const DIGEST = `sha256:${"a".repeat(64)}`;
const offer = (over: Record<string, unknown> = {}) => ({
  id: "o1",
  artifact_id: "a9",
  title: "Totals by team",
  description: "The totals of a team, each week",
  owner: "Ana",
  version: 1,
  script_digest: DIGEST,
  script: "print('totals')\n",
  question: "The totals by team",
  tools: [{ connector: "ledger", operations: ["list_lines"] }],
  parameters: { type: "object", properties: { team: { type: "string" } } },
  params: { team: "north" },
  groups: ["finance"],
  state: "approved",
  created_at: "2026-12-18T10:00:00Z",
  decided_by: "admin@example.test",
  decided_at: "2026-12-18T11:00:00Z",
  reason: null,
  withdrawn_at: null,
  takers: [],
  taken_artifact_id: null,
  ...over,
});

function show(node: ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.orgGroups).mockResolvedValue({
    items: [
      { slug: "finance", name: "Finance" },
      { slug: "sales", name: "Sales" },
    ],
    meta: { has_more: false },
  } as never);
});

describe("the owner's offers", () => {
  it("offers the current revision to the groups typed and says who took each offer", async () => {
    mocks.artifactOffers.mockResolvedValue({
      artifact_id: "a9",
      items: [offer({ takers: [{ member: "Carol", version: 1, taken_at: "2026-12-19T08:00:00Z" }] })],
      taken: null,
    });
    mocks.offerArtifactTool.mockResolvedValue(offer({ id: "o2", state: "pending" }));
    show(<ToolOffers artifact="a9" />);
    const section = await screen.findByTestId("tool-offers");
    expect(within(section).getByTestId("tool-offer-takers")).toHaveTextContent("Taken by Carol (revision 1)");
    await pick(within(section).getByLabelText("Groups"), "finance");
    await pick(within(section).getByLabelText("Groups"), "sales");
    fireEvent.change(within(section).getByLabelText("What it does, for the people who take it"), { target: { value: "Totals" } });
    fireEvent.click(within(section).getByRole("button", { name: "Offer the current revision" }));
    await waitFor(() => expect(mocks.offerArtifactTool).toHaveBeenCalledWith("a9", { groups: ["finance", "sales"], description: "Totals" }));
    expect(await within(section).findByText("Offered: it waits for an administrator's approval.")).toBeInTheDocument();
  });

  it("withdraws an open offer", async () => {
    mocks.artifactOffers.mockResolvedValue({ artifact_id: "a9", items: [offer()], taken: null });
    mocks.withdrawToolOffer.mockResolvedValue(offer({ state: "withdrawn" }));
    show(<ToolOffers artifact="a9" />);
    fireEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
    await waitFor(() => expect(mocks.withdrawToolOffer).toHaveBeenCalledWith("a9", "o1"));
  });

  it("draws nothing for an artifact without a recipe", async () => {
    mocks.artifactOffers.mockRejectedValue(new ApiError(409, { title: "no recipe", code: "no_recipe" } as never));
    const { container } = show(<ToolOffers artifact="a9" />);
    await waitFor(() => expect(mocks.artifactOffers).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("keeps each group picked once, blanks dropped", () => {
    expect(groupsOf([" finance", "sales", " ", "finance"])).toEqual(["finance", "sales"]);
  });
});

describe("a member's copy", () => {
  it("says which tool it follows and moves to a newer approved revision, saying what to fix", async () => {
    mocks.artifactOffers.mockResolvedValue({
      artifact_id: "c1",
      items: [],
      taken: { offer: offer(), newer: offer({ id: "o2", version: 3 }), revoked: false },
    });
    mocks.followToolOffer.mockResolvedValue({
      artifact_id: "c1",
      offer_id: "o2",
      version: 3,
      params_kept: false,
      params_problem: "`region` is required",
    });
    show(<ToolOffers artifact="c1" />);
    const taken = await screen.findByTestId("taken-tool");
    expect(taken).toHaveTextContent("Ana's tool \"Totals by team\", revision 1");
    expect(screen.queryByTestId("tool-offer-form")).toBeNull();
    fireEvent.click(within(taken).getByRole("button", { name: "Move to revision 3" }));
    await waitFor(() => expect(mocks.followToolOffer).toHaveBeenCalledWith("c1", "o2"));
    expect(await screen.findByTestId("taken-tool-followed")).toHaveTextContent("Its form changed: `region` is required.");
  });

  it("says a revoked approval and offers no move", async () => {
    mocks.artifactOffers.mockResolvedValue({
      artifact_id: "c1",
      items: [],
      taken: { offer: offer({ state: "revoked" }), newer: offer({ id: "o2", version: 3 }), revoked: true },
    });
    show(<ToolOffers artifact="c1" />);
    expect(await screen.findByTestId("taken-tool-revoked")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Move to revision/ })).toBeNull();
  });
});

describe("tools offered to the person", () => {
  it("takes one and opens the copy; one already taken is opened", async () => {
    mocks.toolsOfferedToMe.mockResolvedValue({ items: [offer(), offer({ id: "o3", title: "Other", taken_artifact_id: "c7" })] });
    mocks.takeToolOffer.mockResolvedValue({ artifact_id: "c1", offer_id: "o1", version: 1 });
    show(<OfferedTools />);
    const first = await screen.findByTestId("offered-tool-o1");
    expect(first).toHaveTextContent("ledger: list_lines");
    expect(within(screen.getByTestId("offered-tool-o3")).getByRole("link", { name: "Open yours" })).toHaveAttribute("href", "/artifacts/c7");
    fireEvent.click(within(first).getByRole("button", { name: "Take it" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/artifacts/c1"));
  });

  it("says the server's refusal, naming the connectors", async () => {
    mocks.toolsOfferedToMe.mockResolvedValue({ items: [offer()] });
    mocks.takeToolOffer.mockRejectedValue(new ApiError(422, { detail: "you do not reach ledger", code: "offer_out_of_reach" } as never));
    show(<OfferedTools />);
    fireEvent.click(await screen.findByRole("button", { name: "Take it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("you do not reach ledger");
  });

  it("draws nothing when nothing is offered", async () => {
    mocks.toolsOfferedToMe.mockResolvedValue({ items: [] });
    const { container } = show(<OfferedTools />);
    await waitFor(() => expect(mocks.toolsOfferedToMe).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the administrator's list", () => {
  it("shows the script, approves it for its digest and revokes an approval with a reason", async () => {
    vi.mocked(api.toolOffers).mockResolvedValue({
      items: [offer({ state: "pending" }), offer({ id: "o2", title: "Approved one" })],
      can_decide: true,
    } as never);
    vi.mocked(api.approveToolOffer).mockResolvedValue(offer() as never);
    vi.mocked(api.revokeToolOffer).mockResolvedValue(offer({ id: "o2", state: "revoked" }) as never);
    show(<ToolOffersAdmin org="northwind" />);
    const pending = await screen.findByTestId("tool-offer-admin-o1");
    expect(within(pending).getByTestId("tool-offer-script")).toHaveTextContent("print('totals')");
    expect(pending).toHaveTextContent("Its form asks for: team");
    fireEvent.click(within(pending).getByRole("button", { name: "Approve this script" }));
    await waitFor(() => expect(api.approveToolOffer).toHaveBeenCalledWith("northwind", "o1", { script_digest: DIGEST, reason: null }));

    const approved = screen.getByTestId("tool-offer-admin-o2");
    expect(within(approved).queryByRole("button", { name: "Approve this script" })).toBeNull();
    fireEvent.change(within(approved).getByRole("textbox"), { target: { value: "reads too much" } });
    fireEvent.click(within(approved).getByRole("button", { name: "Revoke the approval" }));
    await waitFor(() =>
      expect(api.revokeToolOffer).toHaveBeenCalledWith("northwind", "o2", { script_digest: DIGEST, reason: "reads too much" }),
    );
  });
});
