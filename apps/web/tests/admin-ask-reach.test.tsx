import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AskReachPage from "@/app/admin/ask/page";
import { api } from "@/lib/api";
import { CATALOGUES } from "@/lib/i18n";
import type { AskKnowledge } from "@/lib/types";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, askKnowledge: vi.fn(), updateKnowledgeBase: vi.fn() } };
});

const reach: AskKnowledge = {
  max_bases_per_search: 8,
  bases: [
    { slug: "handbook", name: "Handbook", scope: "org", serving_mode: "index", restricted: false, hidden_from_ask: false, groups: [], projects: [], grants: [], searched_by_ask: true },
    {
      slug: "hr-files",
      name: "HR files",
      scope: "org",
      serving_mode: "files",
      restricted: true,
      hidden_from_ask: true,
      groups: [],
      projects: [],
      grants: [{ subject_type: "group", subject: "hr", display: "hr", role: "viewer", pending: false }],
      searched_by_ask: false,
    },
  ],
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AskReachPage />
    </QueryClientProvider>,
  );
}

describe("What Ask can read", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(api.askKnowledge).mockResolvedValue(reach);
    vi.mocked(api.updateKnowledgeBase).mockResolvedValue({} as never);
  });

  it("shows each base with its real audience, its toggle and the per-base warning", async () => {
    show();
    const open = await screen.findByTestId("ask-reach-handbook");
    expect(within(open).getByText(CATALOGUES.en["askReach.audienceOrg"])).toBeTruthy();
    const closed = screen.getByTestId("ask-reach-hr-files");
    expect(within(closed).getByText(CATALOGUES.en["askReach.audienceRestricted"])).toBeTruthy();
    expect(within(closed).getByText(/Granted: hr/)).toBeTruthy();
    expect((within(closed).getByRole("checkbox") as HTMLInputElement).checked).toBe(true);
    expect(screen.getByTestId("ask-reach-warning").textContent).toContain("per base, not per document");
  });

  it("says each base's searched state as the API reads it", async () => {
    show();
    const open = await screen.findByTestId("ask-reach-handbook");
    expect(within(open).getByTestId("ask-reach-searched").textContent).toBe(CATALOGUES.en["askReach.searchedYes"]);
    const closed = screen.getByTestId("ask-reach-hr-files");
    expect(within(closed).getByTestId("ask-reach-searched").textContent).toBe(CATALOGUES.en["askReach.searchedHidden"]);
    expect(screen.getByText(CATALOGUES.en["askReach.intro"])).toBeTruthy();
    expect(screen.queryByTestId("ask-reach-not-searched")).toBeNull();
  });

  it("does not claim a base is searched when Ask does not reach it, and links Ask's readiness (S63-89)", async () => {
    // Dev on 2026-12-03: Ask 0.3.1 declares no reach, so no discussion is offered `knowledge_search`.
    vi.mocked(api.askKnowledge).mockResolvedValue({
      ...reach,
      ask_installation: "ask",
      bases: reach.bases.map((base) => ({ ...base, searched_by_ask: false })),
    });
    show();
    const open = await screen.findByTestId("ask-reach-handbook");
    expect(within(open).getByTestId("ask-reach-searched").textContent).toBe(CATALOGUES.en["askReach.searchedNo"]);
    expect(screen.queryByText(CATALOGUES.en["askReach.intro"])).toBeNull();
    const notice = screen.getByTestId("ask-reach-not-searched");
    expect(notice.textContent).toContain(CATALOGUES.en["askReach.notSearched"]);
    expect(notice.textContent).toContain("Upgrade the plugin ask");
    const link = within(notice).getByRole("link", { name: CATALOGUES.en["askReach.openReadiness"] });
    expect(link.getAttribute("href")).toBe("/assistants/manage/ask");
  });

  it("says Ask is not installed when there is no installation to link", async () => {
    vi.mocked(api.askKnowledge).mockResolvedValue({
      ...reach,
      ask_installation: null,
      bases: reach.bases.map((base) => ({ ...base, searched_by_ask: false })),
    });
    show();
    const notice = await screen.findByTestId("ask-reach-not-searched");
    expect(notice.textContent).toBe(CATALOGUES.en["askReach.notInstalled"]);
    expect(within(notice).queryByRole("link")).toBeNull();
  });

  it("hides a base from Ask through the API when the toggle is ticked", async () => {
    show();
    const open = await screen.findByTestId("ask-reach-handbook");
    fireEvent.click(within(open).getByRole("checkbox"));
    await waitFor(() => expect(api.updateKnowledgeBase).toHaveBeenCalledWith("northwind", "handbook", { hidden_from_ask: true }));
  });

  it("has the same keys in English and French for every message of the screen", () => {
    const keys = Object.keys(CATALOGUES.en).filter((key) => key.startsWith("askReach."));
    expect(keys.length).toBeGreaterThan(5);
    for (const key of keys) expect((CATALOGUES.fr as Record<string, string>)[key]).toBeTruthy();
  });
});
