import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Launcher, scopeOfPath } from "@/components/assistants/launcher";

const path = vi.hoisted(() => ({ current: "/p/alpha" }));
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => path.current }));
const mocks = vi.hoisted(() => ({ myAssistants: vi.fn(), myConversations: vi.fn(), openConversation: vi.fn() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

function wrap() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Launcher />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  path.current = "/p/alpha";
  mocks.myAssistants.mockResolvedValue({ items: [{ org: "northwind", slug: "invest", name: "a", status: "ready" }] });
  mocks.myConversations.mockResolvedValue({ items: [], meta: { has_more: false } });
  mocks.openConversation.mockResolvedValue({ id: "c9" });
});

describe("the scope of a page", () => {
  it("is a ticket, a project, or everything", () => {
    expect(scopeOfPath("/p/alpha/items/w1").scope).toEqual({ kind: "work_item", ref: "w1" });
    expect(scopeOfPath("/p/alpha/board").scope).toEqual({ kind: "project", ref: "alpha" });
    expect(scopeOfPath("/").scope).toEqual({ kind: "organisation" });
  });
});

describe("the launcher", () => {
  it("opens from the button or Ctrl+/ on the page's subject, and asks", async () => {
    wrap();
    fireEvent.keyDown(window, { key: "/", ctrlKey: true });
    const prompt = await screen.findByRole("button", { name: "What is waiting for a decision?" });
    await waitFor(() => expect(prompt).toBeEnabled());
    fireEvent.click(prompt);
    await waitFor(() =>
      expect(mocks.openConversation).toHaveBeenCalledWith("northwind", "invest", undefined, { kind: "project", ref: "alpha" }),
    );
    expect(screen.getByRole("link", { name: "Open full page" })).toHaveAttribute("href", "/conversations");
  });

  it("is absent on the discussion pages", () => {
    path.current = "/conversations/c1";
    wrap();
    expect(screen.queryByRole("button", { name: "Ask the assistant" })).not.toBeInTheDocument();
  });
});
