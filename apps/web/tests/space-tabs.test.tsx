import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import KnowledgeLayout from "@/app/knowledge/layout";
import MemoriesLayout from "@/app/memories/layout";
import PluginsLayout from "@/app/library/plugins/layout";
import ConnectorsLayout from "@/app/connectors/layout";

const path = { current: "/" };
vi.mock("next/navigation", () => ({ usePathname: () => path.current }));

beforeEach(() => {
  document.body.innerHTML = "";
});

const tabs = (name: string) =>
  within(screen.getByRole("navigation", { name }))
    .getAllByRole("link")
    .map((link) => [link.textContent, link.getAttribute("href"), link.getAttribute("aria-current")]);

describe("the spaces that gather folded pages (S91-33)", () => {
  it("the knowledge bases and the memories are two tabs of Knowledge, on both lists", () => {
    path.current = "/knowledge";
    render(<KnowledgeLayout>page</KnowledgeLayout>);
    expect(tabs("Knowledge")).toEqual([
      ["Knowledge bases", "/knowledge", "page"],
      ["Memories", "/memories", null],
    ]);
    document.body.innerHTML = "";
    path.current = "/memories";
    render(<MemoriesLayout>page</MemoriesLayout>);
    expect(tabs("Knowledge")).toEqual([
      ["Knowledge bases", "/knowledge", null],
      ["Memories", "/memories", "page"],
    ]);
  });

  it("a base's or a memory's own page carries no tabs", () => {
    path.current = "/knowledge/brand";
    render(<KnowledgeLayout>page</KnowledgeLayout>);
    path.current = "/memories/security-lessons";
    render(<MemoriesLayout>page</MemoriesLayout>);
    expect(screen.queryByTestId("knowledge-tabs")).toBeNull();
    expect(screen.getAllByText("page")).toHaveLength(2);
  });

  it("the plugins are the last tab of Connectors, current on the plugins' pages", () => {
    path.current = "/library/plugins/northwind";
    render(<PluginsLayout>page</PluginsLayout>);
    const names = tabs("Connectors");
    expect(names.at(-1)).toEqual(["Plugins", "/library/plugins", "page"]);
    expect(names.filter(([, , current]) => current === "page")).toHaveLength(1);
    document.body.innerHTML = "";
    path.current = "/connectors/installed";
    render(<ConnectorsLayout>page</ConnectorsLayout>);
    expect(tabs("Connectors").map(([, href]) => href)).toContain("/library/plugins");
  });
});
