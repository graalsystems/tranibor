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
import { SourcesChip } from "@/components/ask/sources-chip";

// The sources chip (S63-119, ADR 0277): the MCP servers a discussion may use as the person.

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
const connection = vi.hoisted(() => ({ startConnection: vi.fn() }));
vi.mock("@/components/assistants/connected-accounts", () => ({
  startConnection: connection.startConnection,
}));
const mocks = vi.hoisted(() => ({ conversationSources: vi.fn() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const ready = {
  connector: "insights360",
  title: "Insights360",
  identity: "user_exchange",
  state: "ready",
  connect_url: null,
  tools: 24,
};
const jira = {
  connector: "jira",
  title: "Jira",
  identity: "user_consent",
  state: "connect",
  connect_url: "/x",
  tools: 9,
};
const signin = {
  ...ready,
  connector: "ophelie",
  title: "Ophelie",
  state: "connect",
};
const again = {
  ...jira,
  connector: "confluence",
  title: "Confluence",
  state: "reconnect",
};

function show(props: Parameters<typeof SourcesChip>[0] = {}) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <SourcesChip {...props} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  connection.startConnection.mockResolvedValue(undefined);
});

describe("the sources chip", () => {
  it("asks for the discussion's sources, counts them and shows no warning when all are ready", async () => {
    mocks.conversationSources.mockResolvedValue({ items: [ready] });
    show({ conversation: "c1" });
    const chip = await screen.findByTestId("sources-chip");
    expect(mocks.conversationSources).toHaveBeenCalledWith({
      conversation: "c1",
      org: null,
    });
    expect(chip).toHaveAccessibleName("Sources 1, usable by Ask");
    expect(screen.queryByTestId("sources-warning")).toBeNull();
  });

  it("reads the organisation's sources when there is no discussion yet", async () => {
    mocks.conversationSources.mockResolvedValue({ items: [ready] });
    show();
    await screen.findByTestId("sources-chip");
    expect(mocks.conversationSources).toHaveBeenCalledWith({
      conversation: null,
      org: "northwind",
    });
  });

  it("warns when a source needs connecting and lists each with the right verb", async () => {
    mocks.conversationSources.mockResolvedValue({
      items: [ready, jira, signin, again],
    });
    show({ conversation: "c1" });
    const chip = await screen.findByTestId("sources-chip");
    expect(screen.getByTestId("sources-warning")).toBeInTheDocument();
    expect(chip).toHaveAccessibleName("Sources 4, usable by Ask, 3 to connect");
    fireEvent.click(chip);
    const list = within(screen.getByTestId("sources-list"));
    expect(
      list.getByRole("button", { name: "Connect Jira" }),
    ).toBeInTheDocument();
    expect(
      list.getByRole("button", { name: "Sign in again Ophelie" }),
    ).toBeInTheDocument();
    expect(
      list.getByRole("button", { name: "Reconnect Confluence" }),
    ).toBeInTheDocument();
    // A source already connected has nothing to press.
    expect(
      within(screen.getByTestId("source-insights360")).queryByRole("button"),
    ).toBeNull();
  });

  it("connects a source and brings the person back to this discussion", async () => {
    mocks.conversationSources.mockResolvedValue({ items: [jira] });
    show({ conversation: "c1", returnTo: "/ask/c1" });
    fireEvent.click(await screen.findByTestId("sources-chip"));
    fireEvent.click(screen.getByRole("button", { name: "Connect Jira" }));
    await waitFor(() =>
      expect(connection.startConnection).toHaveBeenCalledWith(
        "jira",
        "northwind",
        "/ask/c1",
      ),
    );
  });

  it("is hidden when the read fails or when there is no source", async () => {
    mocks.conversationSources.mockRejectedValue(new Error("boom"));
    const first = show({ conversation: "c1" });
    await waitFor(() => expect(mocks.conversationSources).toHaveBeenCalled());
    expect(screen.queryByTestId("sources-chip")).toBeNull();
    first.unmount();
    mocks.conversationSources.mockResolvedValue({ items: [] });
    show({ conversation: "c2" });
    await waitFor(() =>
      expect(mocks.conversationSources).toHaveBeenCalledTimes(2),
    );
    expect(screen.queryByTestId("sources-chip")).toBeNull();
  });
});
