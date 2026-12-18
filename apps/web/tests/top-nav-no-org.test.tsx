// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * The top bar names the current organisation. A person in none was shown "Org default", the slug of an
 * organisation they cannot open: they now read "No organisation", and nothing is named signed out or while
 * the organisations are read.
 */
type Fake = { me: unknown; orgs: { slug: string }[]; chargement: boolean };
const session: { current: Fake } = { current: { me: null, orgs: [], chargement: false } };
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    ...session.current,
    moreOrgs: false,
    org: "default",
    selectOrg: vi.fn(),
    deconnecter: vi.fn(),
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const empty = { items: [], meta: { has_more: false, next_cursor: null } };
  return {
    ...real,
    api: {
      ...real.api,
      edition: vi.fn().mockResolvedValue({ edition: "community" }),
      projects: vi.fn().mockResolvedValue(empty),
      workItems: vi.fn().mockResolvedValue(empty),
      orgActions: vi.fn().mockResolvedValue(empty),
      myPending: vi.fn().mockResolvedValue({ items: [] }),
    },
  };
});

import { TopNav } from "@/app/top-nav";
import { ThemeProvider } from "@/lib/theme";

const ME = { email: "ada@example.test", display_name: "Ada", memberships: [] };

function bar(fake: Fake) {
  session.current = fake;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ThemeProvider>
        <TopNav />
      </ThemeProvider>
    </QueryClientProvider>,
  );
  // Below 1280 px the organisation is in the menu's panel: open it, so both places are in the document.
  fireEvent.click(screen.getByRole("button", { name: /^Menu/ }));
  return document.body;
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("the top bar's organisation", () => {
  it("never names the default organisation to a person who has none", () => {
    const page = bar({ me: ME, orgs: [], chargement: false });
    expect(within(page).queryByText(/Org default/)).toBeNull();
    expect(within(page).getAllByText("No organisation").length).toBeGreaterThan(0);
  });

  it("names nothing signed out, nor while the organisations are read", () => {
    for (const fake of [
      { me: null, orgs: [], chargement: false },
      { me: ME, orgs: [], chargement: true },
    ]) {
      const page = bar(fake);
      expect(within(page).queryByText(/Org default/)).toBeNull();
      expect(within(page).queryByText("No organisation")).toBeNull();
      document.body.innerHTML = "";
    }
  });

  it("still names a person's one organisation", () => {
    const page = bar({ me: ME, orgs: [{ slug: "default" }], chargement: false });
    expect(within(page).getAllByText("Org default").length).toBeGreaterThan(0);
    expect(within(page).queryByText("No organisation")).toBeNull();
  });
});
