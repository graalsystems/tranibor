import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { Suspense } from "react";
import { describe, expect, it, vi } from "vitest";
import WorkItemPage from "@/app/p/[slug]/items/[id]/page";
import { api } from "@/lib/api";
import { changeBriefOf, verdictPasses, whoSaid } from "@/lib/change-brief";
import type { WorkflowDef, WorkItemDto } from "@/lib/types";

/**
 * A pull request approval says what the steps answered (S101-06, ADR 0331 §5): on 2026-12-17 a maintainer's
 * approval was the longest wait of a work item, and its card said only "Approve the move to …?".
 */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/p/billing-api/items/w1",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      workItem: vi.fn(),
      timeline: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }),
      handOffs: vi.fn().mockResolvedValue([]),
      runs: vi.fn().mockResolvedValue([]),
      connectors: vi.fn().mockResolvedValue([]),
      artifacts: vi.fn().mockResolvedValue([]),
      journey: vi.fn(),
      workflowNamed: vi.fn(),
    },
  };
});
vi.mock("@/lib/sse", () => ({ useEventStream: () => ({ events: [], connected: false, error: null }) }));

const params = Object.assign(Promise.resolve({ slug: "billing-api", id: "w1" }), {
  status: "fulfilled",
  value: { slug: "billing-api", id: "w1" },
});

const BRIEF = {
  risk: "high",
  size: "M",
  verdicts: [
    { step: "t-review", by: "reviewer", output: "verdict", value: "approve" },
    { step: "t-security-review", by: "security-reviewer", output: "verdict", value: "changes_requested" },
  ],
  suggestions: [
    { step: "t-review", by: "reviewer", output: "review_markdown", text: "- Name the retry constant." },
  ],
};

function page(kind: string, payload: Record<string, unknown>) {
  const item = {
    id: "w1",
    project_slug: "billing-api",
    tracker_key: "OPS-7",
    title: "A role change",
    state: "awaiting_pr_approval",
    workflow_name: "dev-complex",
    workflow_version: 2,
    created_at: "2026-12-17T10:00:00Z",
    totals: {},
    fields: {},
    pending_request: { id: "r1", work_item_id: "w1", kind, payload, requested_at: "2026-12-17T11:00:00Z" },
  } as unknown as WorkItemDto;
  vi.mocked(api.workItem).mockResolvedValue(item);
  vi.mocked(api.journey).mockResolvedValue({
    work_item_id: "w1", state: item.state, closed: false, graph: { nodes: [], edges: [] }, process: [], moves: [], steps: [],
  } as never);
  vi.mocked(api.workflowNamed).mockResolvedValue({ name: "dev-complex", version: 2, yaml: "", json: {} } as unknown as WorkflowDef);
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>
        <WorkItemPage params={params} />
      </Suspense>
    </QueryClientProvider>,
  );
}

describe("the brief of a pull request approval", () => {
  it("shows the risk, the size, each verdict and the suggestions above the decision", async () => {
    page("approval", { summary: "Approve the move to Pull request approved?", change_brief: BRIEF });
    const brief = await screen.findByTestId("change-brief");
    expect(within(brief).getByTestId("brief-risk")).toHaveTextContent("High");
    expect(within(brief).getByTestId("brief-size")).toHaveTextContent("M");
    const verdicts = within(brief).getAllByTestId("brief-verdict").map((row) => row.textContent);
    expect(verdicts).toEqual(["Reviewerapprove", "Security reviewerchanges_requested"]);
    const suggestions = within(brief).getByTestId("brief-suggestions");
    expect(suggestions).toHaveTextContent("Reviewer suggests");
    expect(suggestions).toHaveTextContent("Name the retry constant.");
    // Above the decision, inside its card.
    const card = brief.closest("#decision");
    expect(card).not.toBeNull();
    expect(within(card as HTMLElement).getByRole("button", { name: "Approve" })).toBeInTheDocument();
  });

  it("shows it for a task too: a human step with a form approves the pull request (LEARNING-187)", async () => {
    page("task", {
      title: "Approve the pull request",
      summary: "Approve the pull request",
      form: { fields: [{ name: "notes", type: "text", label: "Notes" }] },
      change_brief: BRIEF,
    });
    const brief = await screen.findByTestId("change-brief");
    expect(within(brief).getByTestId("brief-risk")).toHaveTextContent("High");
    expect(within(brief).getAllByTestId("brief-verdict")).toHaveLength(2);
    expect(brief.closest("#decision")).not.toBeNull();
  });

  it("says what the reviewer of a specification recommends, and why, above the decision", async () => {
    page("task", {
      title: "Approve the specification",
      summary: "Approve the specification",
      form: { fields: [{ name: "note", type: "text", label: "Note" }] },
      attest: "I read the specification and its allowed paths",
      change_brief: {
        recommendation: { decision: "approve", by: "spec-reviewer", step: "t-second-review", reason: "No blocking problem left." },
        verdicts: [{ step: "t-second-review", by: "spec-reviewer", output: "spec_verdict", value: "approve" }],
      },
    });
    const advice = await screen.findByTestId("brief-recommendation");
    expect(advice).toHaveTextContent("Recommended by Spec reviewer: approve");
    expect(advice).toHaveTextContent("Why: No blocking problem left.");
    const card = advice.closest("#decision") as HTMLElement;
    // A recommendation ticks nothing: the person still attests they read.
    expect(within(card).getByRole("checkbox")).not.toBeChecked();
  });

  it("never shows one for a question, even when its payload carries one", async () => {
    page("question", { question: "Which host?", options: [], change_brief: BRIEF });
    await screen.findByText("Which host?");
    expect(screen.queryByTestId("change-brief")).toBeNull();
  });

  it("shows nothing for an approval that carries no brief, or a question", async () => {
    page("approval", { summary: "Approve the specification?" });
    await screen.findByRole("button", { name: "Approve" });
    expect(screen.queryByTestId("change-brief")).toBeNull();
  });
});

describe("reading a brief from a free-form payload", () => {
  it("keeps what is well formed and drops the rest", () => {
    const brief = changeBriefOf({
      change_brief: {
        risk: "low",
        size: 3,
        verdicts: [{ value: "approve", by: "reviewer" }, { by: "nobody" }, "approve", null],
        suggestions: [{ output: "review_markdown", text: "  " }, { text: "orphan" }],
      },
    });
    expect(brief).toEqual({
      recommendation: null,
      risk: "low",
      size: null,
      verdicts: [{ step: null, by: "reviewer", output: "verdict", value: "approve" }],
      suggestions: [],
    });
  });

  it("shows no recommendation without its reason, or with a decision it does not know", () => {
    const read = (recommendation: unknown) => changeBriefOf({ change_brief: { risk: "low", recommendation } })?.recommendation;
    expect(read({ decision: "send_back", by: "reviewer", reason: "A floor blocks every leaver." })).toEqual({
      decision: "send_back", by: "reviewer", step: null, reason: "A floor blocks every leaver.",
    });
    expect(read({ decision: "approve", by: "reviewer" })).toBeNull();
    expect(read({ decision: "merge", reason: "x" })).toBeNull();
    expect(read("approve")).toBeNull();
  });

  it("is null when the payload carries none, or an empty one", () => {
    expect(changeBriefOf(undefined)).toBeNull();
    expect(changeBriefOf({ summary: "x" })).toBeNull();
    expect(changeBriefOf({ change_brief: [] })).toBeNull();
    expect(changeBriefOf({ change_brief: { verdicts: [] } })).toBeNull();
  });

  it("names who said it, and tells a passing verdict", () => {
    expect(whoSaid({ by: "security-reviewer", step: "t-x" })).toBe("Security reviewer");
    expect(whoSaid({ by: null, step: "t-security_review" })).toBe("Security review");
    expect(whoSaid({ by: null, step: null })).toBe("");
    expect(verdictPasses(" Approve ")).toBe(true);
    expect(verdictPasses("changes_requested")).toBe(false);
  });
});
