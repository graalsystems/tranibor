import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Sidebar } from "@/components/shell/sidebar";
import { api, ApiError } from "@/lib/api";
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
      myRunners: vi.fn(),
    },
  };
});

/** The block's name: what it shows, in its order, then what it opens. */
const BLOCK = "Ada Lovelace, Acme: account menu";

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
  beforeEach(() => {
    deconnecter.mockClear();
    // Personal runners are off unless a test turns them on: `GET /me/runners` answers 404 (S89-90).
    vi.mocked(api.myRunners).mockReset().mockRejectedValue(new ApiError(404, { title: "Not Found" }));
  });

  it("is a button with the person and the organisation, closed at first", () => {
    const bar = mount();
    const block = within(bar).getByRole("button", { name: BLOCK });
    expect(block).toHaveAttribute("aria-expanded", "false");
    expect(block).toHaveTextContent("Ada Lovelace");
    expect(block).toHaveTextContent("Acme");
  });

  it("carries its visible words in its name, in their order (WCAG 2.5.3, axe label-content-name-mismatch)", () => {
    const bar = mount();
    const block = within(bar).getByRole("button", { name: BLOCK });
    // What axe reads as the visible text: every text node, aria-hidden or not, glued without a separator.
    const words = (text: string) => text.split(/[^\p{L}\p{N}]+/u).filter(Boolean).map((w) => w.toLowerCase());
    expect(words(block.textContent ?? "")).toEqual(["ada", "lovelace", "acme"]);
    expect(words(block.getAttribute("aria-label") ?? "").join(" ")).toContain("ada lovelace acme");
    // The initial is still there, drawn by CSS.
    expect(block.querySelector("[data-initial]")).toHaveAttribute("data-initial", "A");
    // The header keeps "Account of …": two buttons named alike would be one target for a person and a test.
    expect(within(bar).queryByRole("button", { name: /^Account of/ })).toBeNull();
  });

  it("opens the account menu upwards, and signs out from it", () => {
    const bar = mount();
    fireEvent.click(within(bar).getByRole("button", { name: BLOCK }));
    expect(within(bar).getByRole("link", { name: "My account" })).toHaveAttribute("href", "/account");
    expect(within(bar).getByRole("link", { name: "My access tokens" })).toHaveAttribute("href", "/account#tokens");
    expect(within(bar).getByRole("link", { name: "Connect my assistant" })).toHaveAttribute("href", "/integrations");
    expect(within(bar).getByRole("radio", { name: "Light" })).toBeInTheDocument();
    fireEvent.click(within(bar).getByRole("button", { name: "Sign out" }));
    expect(deconnecter).toHaveBeenCalledTimes(1);
  });

  it("links to My runner where the deployment serves personal runners (S89-90)", async () => {
    vi.mocked(api.myRunners).mockResolvedValue({ items: [] });
    const bar = mount();
    fireEvent.click(within(bar).getByRole("button", { name: BLOCK }));
    expect(await within(bar).findByRole("link", { name: "My runner" })).toHaveAttribute("href", "/me/runners");
  });

  it("closes on a click outside and on Escape", () => {
    const bar = mount();
    const block = within(bar).getByRole("button", { name: BLOCK });
    fireEvent.click(block);
    fireEvent.pointerDown(document.body);
    expect(block).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(block);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(block).toHaveAttribute("aria-expanded", "false");
  });
});
