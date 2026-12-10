// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AskReachPage from "@/app/admin/ask/page";
import { ApiError, api } from "@/lib/api";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/admin/ask" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      askKnowledge: vi.fn(),
      askConnectors: vi.fn(),
      offerAskConnector: vi.fn(),
      withdrawAskConnector: vi.fn(),
    },
  };
});

const base = {
  availability: "all_projects",
  offered: false,
  read_operations: 0,
  offered_operations: 0,
  left_out: [],
};
const list = (over: Record<string, unknown> = {}) => ({
  tool_cap: 96,
  can_change: true,
  ask_installation: "ask",
  items: [
    {
      ...base,
      name: "figures",
      description: "Group figures",
      identity: "user_exchange",
      offered: true,
      read_operations: 100,
      offered_operations: 96,
      left_out: [
        { tool: "a", reason: "over_cap" },
        { tool: "b", reason: "bad_name" },
      ],
    },
    {
      ...base,
      name: "jira",
      description: null,
      identity: "user_consent",
      availability: "selected_projects",
      read_operations: 9,
    },
    {
      ...base,
      name: "github",
      description: null,
      identity: null,
      not_offerable: "own_identity_only",
    },
  ],
  ...over,
});

function show() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <AskReachPage />
    </QueryClientProvider>,
  );
}

const tick = (name: string) =>
  within(screen.getByTestId(`ask-source-${name}`)).getByRole("checkbox");

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.askKnowledge).mockResolvedValue({
    max_bases_per_search: 8,
    bases: [],
  } as never);
  vi.mocked(api.askConnectors).mockResolvedValue(list() as never);
  vi.mocked(api.offerAskConnector).mockResolvedValue({} as never);
  vi.mocked(api.withdrawAskConnector).mockResolvedValue(undefined as never);
});

describe("MCP servers Ask can use, on the Ask page of the administration (S63-119)", () => {
  it("shows each server with how it is read, its tools offered, why some are left out, and its state", async () => {
    show();
    const row = await screen.findByTestId("ask-source-figures");
    expect(within(row).getByText("Group figures")).toBeInTheDocument();
    expect(within(row).getByText("Your sign-in")).toBeInTheDocument();
    expect(within(row).getByText("96 of 100")).toBeInTheDocument();
    expect(
      within(row).getByText(
        /2 left out: over the tool limit, name Ask cannot use/,
      ),
    ).toBeInTheDocument();
    expect(within(row).getByText("Open")).toBeInTheDocument();
    const jira = screen.getByTestId("ask-source-jira");
    expect(
      within(jira).getByText("Selected projects (lifted for Ask)"),
    ).toBeInTheDocument();
    expect(within(jira).getByText("Closed")).toBeInTheDocument();
    expect(
      within(row).getByRole("link", { name: "Manage tools" }),
    ).toHaveAttribute("href", "/connectors/installed/figures");
  });

  it("opens the selected servers, one call each, and says each outcome", async () => {
    vi.mocked(api.offerAskConnector).mockImplementation(async (_org, name) => {
      if (name === "jira") throw new Error("not offerable");
      return {} as never;
    });
    show();
    await screen.findByTestId("ask-source-jira");
    fireEvent.click(tick("jira"));
    fireEvent.click(tick("figures"));
    fireEvent.click(screen.getByRole("button", { name: "Open to Ask" }));
    await waitFor(() => expect(api.offerAskConnector).toHaveBeenCalledTimes(2));
    expect(api.offerAskConnector).toHaveBeenCalledWith("northwind", "jira");
    const note = await screen.findByTestId("ask-sources-bulk-outcome");
    expect(within(note).getByText(/jira/)).toBeInTheDocument();
  });

  it("closes the selected servers with a DELETE each", async () => {
    show();
    await screen.findByTestId("ask-source-figures");
    fireEvent.click(tick("figures"));
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() =>
      expect(api.withdrawAskConnector).toHaveBeenCalledWith(
        "northwind",
        "figures",
      ),
    );
  });

  it("says why a server cannot be opened, and keeps Open to Ask disabled for it", async () => {
    show();
    await screen.findByTestId("ask-source-github");
    expect(screen.getByTestId("ask-source-reason-github")).toHaveTextContent(
      "Answers under its own identity only",
    );
    fireEvent.click(tick("github"));
    expect(screen.getByRole("button", { name: "Open to Ask" })).toBeDisabled();
  });

  it("leaves the gestures disabled, and says so, to a caller who cannot change", async () => {
    vi.mocked(api.askConnectors).mockResolvedValue(
      list({ can_change: false }) as never,
    );
    show();
    await screen.findByTestId("ask-source-jira");
    expect(screen.getByTestId("ask-sources-cannot-change")).toBeInTheDocument();
    fireEvent.click(tick("jira"));
    expect(screen.getByRole("button", { name: "Open to Ask" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close" })).toBeDisabled();
  });

  it("says in the person's language why a server was refused, and opens it only once a reason is given", async () => {
    vi.mocked(api.offerAskConnector).mockImplementation(
      async (_org, _name, body) => {
        if (body?.accept_open_listing) return {} as never;
        throw new ApiError(422, {
          code: "identity_not_enforced",
          reason: "forged_token_accepted",
          detail: "English detail of the server",
        });
      },
    );
    show();
    await screen.findByTestId("ask-source-jira");
    fireEvent.click(tick("jira"));
    fireEvent.click(screen.getByRole("button", { name: "Open to Ask" }));
    const note = await screen.findByTestId("ask-sources-bulk-outcome");
    expect(note).toHaveTextContent(/accepted a forged token/);
    expect(api.offerAskConnector).toHaveBeenCalledWith("northwind", "jira");

    const offered = within(screen.getByTestId("ask-sources-open-listing"));
    fireEvent.click(offered.getByRole("button", { name: "Open jira anyway…" }));
    const dialog = await screen.findByTestId("confirmation");
    // No reason: refused here, the call is not made.
    fireEvent.click(within(dialog).getByRole("button", { name: "Open anyway" }));
    await within(dialog).findByText(/Give a reason/);
    expect(api.offerAskConnector).toHaveBeenCalledTimes(1);

    fireEvent.change(screen.getByTestId("ask-sources-override-reason"), {
      target: { value: "  It checks rights on each call.  " },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Open anyway" }));
    await waitFor(() =>
      expect(api.offerAskConnector).toHaveBeenLastCalledWith(
        "northwind",
        "jira",
        { accept_open_listing: true, reason: "It checks rights on each call." },
      ),
    );
    await waitFor(() =>
      expect(
        screen.queryByTestId("ask-sources-open-listing"),
      ).not.toBeInTheDocument(),
    );
  });

  it("says a server that could not be asked was not opened, with no override offered", async () => {
    vi.mocked(api.offerAskConnector).mockRejectedValue(
      new ApiError(502, { code: "probe_failed", detail: "unreachable" }),
    );
    show();
    await screen.findByTestId("ask-source-jira");
    fireEvent.click(tick("jira"));
    fireEvent.click(screen.getByRole("button", { name: "Open to Ask" }));
    expect(await screen.findByTestId("ask-sources-bulk-outcome")).toHaveTextContent(
      /could not be asked/,
    );
    expect(screen.queryByTestId("ask-sources-open-listing")).not.toBeInTheDocument();
  });
});
