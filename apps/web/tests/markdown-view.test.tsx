import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MarkdownView, safeHref } from "@/components/markdown-view";

const DOC = "https://learn.example.com/doc";

describe("lists", () => {
  it("renders a numbered list as one list, even when an item wraps and a blank line separates two", () => {
    const { container } = render(
      <MarkdownView text={"1. First step,\n   which wraps.\n\n2. Second step.\n3. Third step."} />,
    );
    const lists = container.querySelectorAll("ol");
    expect(lists).toHaveLength(1);
    const items = [...lists[0]!.querySelectorAll(":scope > li")].map((li) => li.textContent);
    expect(items).toEqual(["First step, which wraps.", "Second step.", "Third step."]);
  });

  it("keeps the number a list starts at", () => {
    const { container } = render(<MarkdownView text={"3. three\n4. four"} />);
    expect(container.querySelector("ol")).toHaveAttribute("start", "3");
  });

  it("nests a bullet list under the item that introduces it", () => {
    const { container } = render(
      <MarkdownView text={"2. Create it. Two kinds exist:\n   - a personal token,\n     sent as Basic;\n   - a service key.\n3. Done."} />,
    );
    const outer = container.querySelector("ol")!;
    expect(outer.querySelectorAll(":scope > li")).toHaveLength(2);
    const nested = [...outer.querySelectorAll(":scope > li:first-child > ul > li")].map((li) => li.textContent);
    expect(nested).toEqual(["a personal token, sent as Basic;", "a service key."]);
  });

  it("starts a new list when the kind changes", () => {
    const { container } = render(<MarkdownView text={"- a\n- b\n1. c"} />);
    expect(container.querySelectorAll("ul")).toHaveLength(1);
    expect(container.querySelectorAll("ol")).toHaveLength(1);
  });
});

describe("links", () => {
  it("links an https address the caller allows, in a new tab, without an opener", () => {
    render(<MarkdownView text={`See [the docs](${DOC}).`} links={[DOC]} />);
    const link = screen.getByRole("link", { name: "the docs" });
    expect(link).toHaveAttribute("href", DOC);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  });

  it("leaves an address that is not allowed as its label, never as a link", () => {
    render(<MarkdownView text="Go to [elsewhere](https://evil.example/x)." links={[DOC]} />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByTestId("markdown-view")).toHaveTextContent("Go to elsewhere.");
  });

  it("never links javascript:, even when it is on the list", () => {
    render(<MarkdownView text="[click](javascript:alert(1))" links={["javascript:alert(1)"]} />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByTestId("markdown-view")).toHaveTextContent("click");
  });

  it("never links http, even when it is on the list", () => {
    render(<MarkdownView text="[plain](http://example.com/a)" links={["http://example.com/a"]} />);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("without an allow-list shows the text as written: an agent's markdown links nothing", () => {
    render(<MarkdownView text={`[the docs](${DOC})`} />);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByTestId("markdown-view")).toHaveTextContent(`[the docs](${DOC})`);
  });
});

describe("tables and numbered sources (S63-54)", () => {
  const table = "Before\n\n| Name | Rate |\n| --- | ---: |\n| Fund A | **3.1** |\n| Fund B | 2.4 |\n\nAfter";

  it("renders a table, with the cell text formatted and the text around it kept", () => {
    render(<MarkdownView text={table} />);
    const rows = screen.getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Name", "Rate"]);
    expect(screen.getByText("3.1", { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText("Before")).toBeInTheDocument();
    expect(screen.getByText("After")).toBeInTheDocument();
  });

  it("reads a divider row of one or two dashes, as GitHub does", () => {
    render(<MarkdownView text={"| You want | Set up |\n| :-- | - |\n| a train | this |"} />);
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["You want", "Set up"]);
    expect(screen.getAllByRole("row")).toHaveLength(2);
  });

  it("does not take a line with a bar for a table without its divider row", () => {
    render(<MarkdownView text={"a | b\nc | d"} />);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("turns [n] into a link to its source only when the answer has that source", () => {
    render(<MarkdownView text="Rates rose [1] and fell [2]." sources={[{ n: 1 }]} idPrefix="m1-" />);
    expect(screen.getByRole("link", { name: "Source 1" })).toHaveAttribute("href", "#m1-source-1");
    expect(screen.queryByRole("link", { name: "Source 2" })).not.toBeInTheDocument();
    expect(screen.getByTestId("markdown-view")).toHaveTextContent("Rates rose [1] and fell [2].");
  });

  it("never links an address that is not https or a path of the console", () => {
    expect(safeHref("https://example.com/a")).toBe("https://example.com/a");
    expect(safeHref("/p/x/items/1")).toBe("/p/x/items/1");
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "//evil.example", "http://example.com", "/\\evil", "not a url"]) {
      expect(safeHref(bad), bad).toBeNull();
    }
    render(<MarkdownView text="[go](javascript:void)" links={["javascript:void"]} />);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText("go")).toBeInTheDocument();
  });

  it('with links="safe", links any https url and console path, and keeps scripts, http and //host as text', () => {
    render(
      <MarkdownView
        text="[ok](https://other.example/x) [here](/conversations/1) [js](javascript:alert(1)) [plain](http://a.example) [proto](//evil.example)"
        links="safe"
      />,
    );
    const ok = screen.getByRole("link", { name: "ok" });
    expect(ok).toHaveAttribute("href", "https://other.example/x");
    expect(ok).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("link", { name: "here" })).toHaveAttribute("href", "/conversations/1");
    expect(screen.getAllByRole("link")).toHaveLength(2);
    for (const word of ["js", "plain", "proto"]) expect(screen.getByTestId("markdown-view")).toHaveTextContent(word);
  });
});
