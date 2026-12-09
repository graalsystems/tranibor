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
import { MySources } from "@/components/assistants/my-sources";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/admin/ask" }));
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

const items = [
  {
    connector: "insights360",
    title: "Insights360",
    identity: "user_exchange",
    state: "ready",
    connect_url: null,
    tools: 24,
  },
  {
    connector: "jira",
    title: "Jira",
    identity: "user_consent",
    state: "connect",
    connect_url: "/x",
    tools: 9,
  },
  {
    connector: "ophelie",
    title: "Ophelie",
    identity: "user_exchange",
    state: "connect",
    connect_url: "/y",
    tools: 5,
  },
  {
    connector: "confluence",
    title: "Confluence",
    identity: "user_consent",
    state: "reconnect",
    connect_url: "/z",
    tools: 7,
  },
];

function show() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MySources />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  connection.startConnection.mockResolvedValue(undefined);
  mocks.conversationSources.mockResolvedValue({ items });
});

describe("Sources Ask can use, on my connected accounts (S63-119)", () => {
  it("lists each source with how it is read, its state and the one action that fixes it", async () => {
    show();
    const jira = await screen.findByTestId("my-source-jira");
    expect(mocks.conversationSources).toHaveBeenCalledWith({
      conversation: null,
      org: "northwind",
    });
    expect(within(jira).getByText("Your own account")).toBeInTheDocument();
    expect(within(jira).getByText("Not connected")).toBeInTheDocument();
    expect(
      within(screen.getByTestId("my-source-insights360")).getByText(
        "Connected",
      ),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("my-source-insights360")).queryByRole("button"),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Connect Jira" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Sign in again Ophelie" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Reconnect Confluence" }),
    ).toBeInTheDocument();
  });

  it("starts the connection flow for the source pressed, with no discussion to return to", async () => {
    show();
    fireEvent.click(
      await screen.findByRole("button", { name: "Sign in again Ophelie" }),
    );
    await waitFor(() =>
      expect(connection.startConnection).toHaveBeenCalledWith(
        "ophelie",
        "northwind",
      ),
    );
  });

  it("says why a connection could not start", async () => {
    connection.startConnection.mockRejectedValue(new Error("no audience"));
    show();
    fireEvent.click(
      await screen.findByRole("button", { name: "Connect Jira" }),
    );
    expect(await screen.findByText(/no audience/)).toBeInTheDocument();
  });

  it("shows nothing when no source is open", async () => {
    mocks.conversationSources.mockResolvedValue({ items: [] });
    show();
    await waitFor(() => expect(mocks.conversationSources).toHaveBeenCalled());
    expect(screen.queryByTestId("my-sources")).toBeNull();
  });
});
