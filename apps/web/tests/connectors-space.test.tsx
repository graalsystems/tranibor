import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ConnectorsLayout from "@/app/connectors/layout";
import { loadCatalogue, setLocale } from "@/lib/i18n";

const where = vi.hoisted(() => ({ path: "/connectors/mcp-servers" }));
vi.mock("next/navigation", () => ({ usePathname: () => where.path }));

afterEach(() => setLocale("en"));

describe("one Connectors space (2026-12-02)", () => {
  it("shows four tabs, the plugins last (S91-33), and marks the one open", () => {
    render(<ConnectorsLayout>page</ConnectorsLayout>);
    const tabs = screen.getByRole("navigation", { name: "Connectors" });
    expect(within(tabs).getAllByRole("link").map((l) => [l.textContent, l.getAttribute("href")])).toEqual([
      ["Installed", "/connectors/installed"],
      ["MCP servers", "/connectors/mcp-servers"],
      ["Connector types", "/connectors/types"],
      ["Plugins", "/library/plugins"],
    ]);
    expect(within(tabs).getByRole("link", { name: "MCP servers" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Installed" })).not.toHaveAttribute("aria-current");
  });

  it("speaks French from the catalogue", async () => {
    await loadCatalogue("fr");
    setLocale("fr");
    where.path = "/connectors/installed";
    render(<ConnectorsLayout>page</ConnectorsLayout>);
    const tabs = screen.getByRole("navigation", { name: "Connecteurs" }); // lang: fr-ok
    expect(within(tabs).getByRole("link", { name: "Installés" })).toHaveAttribute("aria-current", "page"); // lang: fr-ok
    expect(within(tabs).getByRole("link", { name: "Serveurs MCP" })).toBeInTheDocument(); // lang: fr-ok
  });
});
