// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * The pages a person reaches signed out are drawn without the console's shell (no sidebar, no top bar, no
 * status bar), in the sign-in frame: the same layout as a companion data console's sign-in, so a company that
 * runs both sees one way in. The shell's parts are stand-ins here: what is checked is which frame a path gets.
 */
const route = { current: "/" };
vi.mock("next/navigation", () => ({
  usePathname: () => route.current,
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/components/shell/sidebar", () => ({
  Sidebar: () => <aside data-testid="console-sidebar" />,
}));
vi.mock("@/components/shell/status-bar", () => ({
  StatusBar: () => <div data-testid="console-status-bar" />,
}));
vi.mock("@/app/top-nav", () => ({
  TopNav: () => <nav data-testid="console-top-nav" />,
}));
vi.mock("@/components/search/global-search", () => ({
  GlobalSearchProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      edition: vi.fn().mockResolvedValue({ edition: "community", version: "9.8.7" }),
    },
  };
});

import { ConsoleShell } from "@/app/console-shell";
import { ServedThemeProvider } from "@/components/served-theme";
import { DEFAULT_SERVED_THEME, type ServedTheme } from "@/lib/served-theme";

function mount(pathname: string, theme: ServedTheme = DEFAULT_SERVED_THEME) {
  route.current = pathname;
  return render(
    <ServedThemeProvider initial={theme}>
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <ConsoleShell demo={false} skipToContent="Skip to content">
          <p>the page</p>
        </ConsoleShell>
      </QueryClientProvider>
    </ServedThemeProvider>,
  );
}

afterEach(() => {
  document.body.innerHTML = "";
});

describe("the sign-in pages stand alone, without the console's shell", () => {
  it.each(["/login", "/auth/owner", "/pair"])("%s: no sidebar, no top bar, no status bar", (path) => {
    const { container } = mount(path);
    expect(screen.getByText("the page")).toBeInTheDocument();
    expect(screen.queryByTestId("console-sidebar")).toBeNull();
    expect(screen.queryByTestId("console-top-nav")).toBeNull();
    expect(screen.queryByTestId("console-status-bar")).toBeNull();
    expect(container.querySelector("[data-top-bar]")).toBeNull();
    expect(screen.queryByRole("link", { name: "Skip to content" })).toBeNull();
    // The sign-in frame instead: the wash and its grain, the page in the one `main`.
    const frame = screen.getByTestId("sign-in-frame");
    expect(frame).toHaveClass("aurora", "grain");
    expect(within(screen.getByRole("main")).getByText("the page")).toBeInTheDocument();
  });

  it("the frame carries the deployment's brand, the product's line and the footer bar", async () => {
    mount("/login", { ...DEFAULT_SERVED_THEME, product_name: "Northwind Agents", footer: { text: "Run by the platform team." } });
    const main = screen.getByRole("main");
    expect(within(main).getByText("Northwind Agents")).toBeInTheDocument();
    expect(within(main).getByText("A ticket goes in, a controlled production release comes out.")).toBeInTheDocument();
    const footer = screen.getByRole("contentinfo");
    expect(within(footer).getByText("Run by the platform team.")).toBeInTheDocument();
    expect(within(footer).getByTestId("footer-foundation")).toHaveTextContent("built on Tranibor by GRAAL.SYSTEMS SAS");
    expect(await within(footer).findByText("v9.8.7")).toBeInTheDocument();
  });

  it("does not repeat the default sentence in the footer: it is the line above the card", () => {
    mount("/login");
    expect(within(screen.getByRole("contentinfo")).queryByTestId("footer-text")).toBeNull();
  });

  it.each(["/", "/projects", "/p/billing-api/board", "/account"])(
    "%s: the console's shell, around the page",
    (path) => {
      const { container } = mount(path);
      expect(screen.getByTestId("console-sidebar")).toBeInTheDocument();
      expect(screen.getByTestId("console-top-nav")).toBeInTheDocument();
      expect(screen.getByTestId("console-status-bar")).toBeInTheDocument();
      expect(container.querySelector("[data-top-bar]")).not.toBeNull();
      expect(screen.queryByTestId("sign-in-frame")).toBeNull();
      expect(within(screen.getByRole("main")).getByText("the page")).toBeInTheDocument();
    },
  );

  it("the root layout draws its chrome through the shell, and nowhere else", () => {
    // The layout's tree for the console, loaded when it is drawn (S112-30).
    const layout = readFileSync(join(import.meta.dirname, "../src/app/console-root.tsx"), "utf8");
    expect(layout).toContain("<ConsoleShell");
    for (const part of ["<Sidebar", "<StatusBar", "<TopNav", "data-top-bar"]) expect(layout).not.toContain(part);
  });
});
