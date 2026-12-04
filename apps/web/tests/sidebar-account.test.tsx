import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Sidebar } from "@/components/shell/sidebar";
import { ThemeProvider } from "@/lib/theme";

/**
 * The person's block at the bottom left of the sidebar opens their account menu (owner review of
 * 2026-12-04, item 20: a click on "my profile" did nothing).
 */
const deconnecter = vi.hoisted(() => vi.fn().mockResolvedValue(undefined));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    me: { id: "u1", display_name: "Ada Lovelace", email: "ada@globex.test", memberships: [] },
    orgs: [{ slug: "acme", name: "Acme" }],
    org: "acme",
    selectOrg: vi.fn(),
    deconnecter,
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      myPending: vi.fn().mockResolvedValue({ items: [] }),
      edition: vi.fn().mockResolvedValue({ edition: "community" }),
    },
  };
});

function mount() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ThemeProvider>
        <Sidebar />
      </ThemeProvider>
    </QueryClientProvider>,
  );
  return screen.getByRole("complementary", { name: "Sidebar" });
}

describe("the sidebar's account block", () => {
  beforeEach(() => deconnecter.mockClear());

  it("is a button with the person and the organisation, closed at first", () => {
    const bar = mount();
    const block = within(bar).getByRole("button", { name: "Account of Ada Lovelace" });
    expect(block).toHaveAttribute("aria-expanded", "false");
    expect(block).toHaveTextContent("Ada Lovelace");
    expect(block).toHaveTextContent("Acme");
  });

  it("opens the account menu upwards, and signs out from it", () => {
    const bar = mount();
    fireEvent.click(within(bar).getByRole("button", { name: "Account of Ada Lovelace" }));
    expect(within(bar).getByRole("link", { name: "My account" })).toHaveAttribute("href", "/account");
    expect(within(bar).getByRole("link", { name: "My access tokens" })).toHaveAttribute("href", "/account#tokens");
    expect(within(bar).getByRole("radio", { name: "Light" })).toBeInTheDocument();
    fireEvent.click(within(bar).getByRole("button", { name: "Sign out" }));
    expect(deconnecter).toHaveBeenCalledTimes(1);
  });

  it("closes on a click outside and on Escape", () => {
    const bar = mount();
    const block = within(bar).getByRole("button", { name: "Account of Ada Lovelace" });
    fireEvent.click(block);
    fireEvent.pointerDown(document.body);
    expect(block).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(block);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(block).toHaveAttribute("aria-expanded", "false");
  });
});
