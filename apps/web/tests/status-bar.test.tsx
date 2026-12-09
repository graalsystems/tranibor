import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StatusBar } from "@/components/shell/status-bar";
import { ServedThemeProvider } from "@/components/served-theme";
import { api } from "@/lib/api";
import { DEFAULT_SERVED_THEME, type ServedTheme } from "@/lib/served-theme";

const session = vi.hoisted(() => ({ me: { id: "u1" } as unknown }));
const openSearch = vi.hoisted(() => vi.fn());
vi.mock("@/components/search/global-search", () => ({
  useGlobalSearch: () => ({ open: false, openSearch, closeSearch: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ me: session.me, org: "acme", orgs: [], selectOrg: vi.fn(), deconnecter: vi.fn() }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, edition: vi.fn(), activity: vi.fn(), projects: vi.fn() } };
});

const EDITION = { edition: "community" as const, features: [], version: "0.24.3", publisher: null, edition_version: null };

function renderBar(theme: ServedTheme = DEFAULT_SERVED_THEME) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <ServedThemeProvider initial={theme}>
        <StatusBar />
      </ServedThemeProvider>
    </QueryClientProvider>,
  );
}

function answer(inFlight: number, costs: number[]) {
  vi.mocked(api.edition).mockResolvedValue(EDITION as never);
  vi.mocked(api.activity).mockResolvedValue({ in_flight: new Array(inFlight).fill({}), finished: [] } as never);
  vi.mocked(api.projects).mockResolvedValue({
    items: costs.map((c, i) => ({ slug: `p${i}`, stats: { cost_month_eur: c } })),
  } as never);
}

describe("the footer status bar", () => {
  beforeEach(() => {
    session.me = { id: "u1" };
    vi.mocked(api.edition).mockReset();
    vi.mocked(api.activity).mockReset();
    vi.mocked(api.projects).mockReset();
  });

  it("says operational when the API answers, with the version", async () => {
    answer(0, []);
    renderBar();
    expect(await screen.findByText("Operational")).toBeInTheDocument();
    expect(screen.getByTestId("status-dot")).toHaveAttribute("data-health", "ok");
    expect(await screen.findByText("v0.24.3")).toBeInTheDocument();
  });

  it("says the API is unreachable when it does not answer", async () => {
    vi.mocked(api.edition).mockRejectedValue(new TypeError("network"));
    vi.mocked(api.activity).mockRejectedValue(new TypeError("network"));
    vi.mocked(api.projects).mockRejectedValue(new TypeError("network"));
    renderBar();
    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
    expect(screen.getByTestId("status-dot")).toHaveAttribute("data-health", "down");
  });

  it("counts the agents working and links to the activity", async () => {
    answer(3, []);
    renderBar();
    const link = await screen.findByText("3 agents working");
    expect(link.closest("a")).toHaveAttribute("href", "/activity");
  });

  it("uses the singular for one agent", async () => {
    answer(1, []);
    renderBar();
    expect(await screen.findByText("1 agent working")).toBeInTheDocument();
  });

  it("sums the month's spend and links to the costs", async () => {
    answer(0, [10, 5.5]);
    renderBar();
    const link = await screen.findByTestId("status-spend");
    expect(link).toHaveTextContent("15.50 this month");
    expect(link).toHaveAttribute("href", "/costs");
  });

  it("the Ctrl K hint opens the search dialog", async () => {
    answer(0, []);
    renderBar();
    fireEvent.click(await screen.findByRole("button", { name: /Search or ask/ }));
    expect(openSearch).toHaveBeenCalledTimes(1);
  });

  it("always carries the attribution line, and the tagline only for a custom theme text", async () => {
    answer(0, []);
    renderBar();
    expect(screen.getByTestId("footer-foundation")).toHaveTextContent("Tranibor by GRAAL.SYSTEMS SAS");
    expect(screen.queryByTestId("footer-text")).toBeNull();
  });

  it("shows the theme's own footer text", () => {
    answer(0, []);
    renderBar({ ...DEFAULT_SERVED_THEME, footer: { text: "Operated by Acme Labs" } });
    expect(screen.getByTestId("footer-text")).toHaveTextContent("Operated by Acme Labs");
    expect(screen.getByTestId("footer-foundation")).toBeInTheDocument();
  });

  it("does not show the default tagline even when the theme repeats it", () => {
    answer(0, []);
    renderBar({
      ...DEFAULT_SERVED_THEME,
      footer: { text: "A ticket goes in, a controlled production release comes out." },
    });
    expect(screen.queryByTestId("footer-text")).toBeNull();
  });

  it("queries nothing without a session, and still shows the attribution line", () => {
    session.me = null;
    renderBar();
    expect(api.activity).not.toHaveBeenCalled();
    expect(api.projects).not.toHaveBeenCalled();
    expect(screen.getByTestId("footer-foundation")).toBeInTheDocument();
    expect(screen.queryByText("Operational")).toBeNull();
  });
});

describe("the status bar stays quiet for assistive technology", () => {
  it("is no live region and carries no 'Status' label that would collide with a page's own", async () => {
    session.me = { id: "u1" };
    answer(2, [3]);
    const { container } = renderBar();
    await screen.findByTestId("status-health");
    expect(container.querySelector('[role="status"]')).toBeNull();
    expect(container.querySelector("[aria-live]")).toBeNull();
    expect(container.querySelector('[aria-label="Status"]')).toBeNull();
  });
});
