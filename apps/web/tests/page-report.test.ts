/**
 * The report's renderer (S97-06, ADR 0309 §3), in jsdom: what it draws from the platform's data, and that every text
 * of a report, which a model wrote or a dataset held, stays a text. The same walls in real browsers, under the page's
 * policy: `e2e-pages/report-page.spec.ts`.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { block, draw, markdown, read, start, ticks, type Block, type ReportData } from "../page-report/report";

const HOSTILE = ["</script><img src=x onerror=alert(1)>", "<b>bold</b><script>alert(2)</script>", "javascript:alert(3)", "<svg onload=alert(4)>"];

const cell = (text: string, value?: string) => (value === undefined ? { text } : { text, value });

function chart(kind: "bar" | "line" | "area" | "stacked" | "doughnut" | "scatter", series = 1): Extract<Block, { type: "chart" }> {
  const values = [
    [cell("3", "3"), cell("—"), cell("4", "4"), cell("2", "2")],
    [cell("1", "1"), cell("5", "5"), cell("−2", "-2"), cell("0", "0")],
  ];
  return {
    type: "chart",
    kind,
    title: "By status",
    show_table: false,
    x: { label: "Status", unit: null },
    y: { label: "Days", unit: null },
    categories: ["Open", "Waiting", "Done", "Late"],
    series: values.slice(0, series).map((v, i) => ({ label: `S${i}`, unit: null, format: "integer", values: v })),
    points: kind === "scatter" ? [{ x: cell("1", "1"), y: cell("2", "2") }, { x: cell("3.5", "3.5"), y: cell("−1", "-1") }, { x: cell("—"), y: cell("4", "4") }] : [],
  };
}

const marks = (drawn: Element) => drawn.querySelectorAll("svg .r-mark");

afterEach(() => {
  document.head.replaceChildren();
  document.body.replaceChildren();
  delete document.documentElement.dataset.report;
});

describe("charts", () => {
  it("draws one mark per value it has, each saying the platform's text", () => {
    // bar: 4 categories x 2 series, one null; stacked: the same; line and area: one per value; doughnut: what is above
    // zero of the first series; scatter: one per point with both coordinates.
    const expected = { bar: 7, stacked: 7, line: 7, area: 7, doughnut: 3, scatter: 2 } as const;
    for (const [kind, count] of Object.entries(expected) as [keyof typeof expected, number][]) {
      const drawn = block(chart(kind, kind === "doughnut" || kind === "scatter" ? 1 : 2));
      expect(marks(drawn), kind).toHaveLength(count);
      for (const mark of marks(drawn)) expect(mark.querySelector("title")?.textContent, kind).toMatch(/: /);
    }
    const bars = block(chart("bar", 1));
    expect([...marks(bars)].map((mark) => mark.getAttribute("data-value"))).toEqual(["3", "4", "2"]);
    expect([...bars.querySelectorAll(".r-value")].map((label) => label.textContent)).toEqual(["3", "4", "2"]);
  });

  it("always offers its values as a table, open when the report asks", () => {
    const drawn = block({ ...chart("line"), show_table: true });
    const details = drawn.querySelector("details");
    expect(details?.open).toBe(true);
    expect([...(details?.querySelectorAll("tbody tr") ?? [])].map((row) => row.textContent)).toEqual(["Open3", "Waiting—", "Done4", "Late2"]);
    expect(block(chart("bar")).querySelector("details")?.open).toBe(false);
  });

  it("a kind it does not know is drawn as bars, and its name never reaches an attribute", () => {
    const drawn = block({ ...chart("bar"), kind: '" onload="alert(1)' as "bar" });
    expect(drawn.getAttribute("data-kind")).toBe("bar");
    expect(marks(drawn)).toHaveLength(3);
  });

  it("puts zero and the extremes on round steps", () => {
    expect(ticks(-45, 182)).toEqual([-50, 0, 50, 100, 150, 200]);
    expect(ticks(0, 0)).toEqual([0, 0.2, 0.4, 0.6, 0.8, 1]);
  });
});

describe("tables", () => {
  const rows = Array.from({ length: 30 }, (_, i) => [cell(`OPS-${100 + i}`), cell(String(30 - i), String(30 - i))]);
  const table: Extract<Block, { type: "table" }> = {
    type: "table",
    title: "All",
    columns: [{ label: "Key", unit: null, numeric: false }, { label: "Days", unit: "d", numeric: true }],
    rows,
    totals: [cell("Total"), cell("465", "465")],
    page_size: 10,
  };
  const body = (drawn: Element) => [...drawn.querySelectorAll("tbody tr")].map((row) => row.firstElementChild?.textContent);

  it("is paged, sorted by a header and filtered by the reader, its total row always shown", () => {
    const drawn = block(table);
    expect(body(drawn)).toHaveLength(10);
    expect(drawn.querySelector(".r-count")?.textContent).toBe("Rows 1–10 of 30");
    expect(drawn.querySelector("tfoot")?.textContent).toBe("Total465");
    drawn.querySelectorAll<HTMLButtonElement>(".r-sort")[1]!.click();
    expect(body(drawn)[0]).toBe("OPS-129");
    expect(drawn.querySelectorAll("th")[1]?.getAttribute("aria-sort")).toBe("ascending");
    [...drawn.querySelectorAll<HTMLButtonElement>("button")].find((button) => button.textContent === "Next")!.click();
    expect(drawn.querySelector(".r-count")?.textContent).toBe("Rows 11–20 of 30");
    const filter = drawn.querySelector<HTMLInputElement>(".r-filter")!;
    filter.value = "ops-12";
    filter.dispatchEvent(new Event("input"));
    // Still in the order the reader chose, fewer days first.
    expect(body(drawn)).toEqual(["OPS-129", "OPS-128", "OPS-127", "OPS-126", "OPS-125", "OPS-124", "OPS-123", "OPS-122", "OPS-121", "OPS-120"]);
  });
});

describe("text is text", () => {
  it("writes every hostile string of every block as text, and makes no element of it", () => {
    for (const hostile of HOSTILE) {
      const data: ReportData = {
        format: 1,
        title: hostile,
        layout: "document",
        blocks: [
          { type: "heading", level: 2, text: hostile },
          { type: "text", markdown: `${hostile} **${hostile}** [x](javascript:alert(5))` },
          { type: "callout", tone: hostile, title: hostile, markdown: hostile },
          { type: "figures", items: [{ label: hostile, text: hostile, value: hostile }] },
          { ...chart("bar"), title: hostile, categories: [hostile, "b", "c", "d"], x: { label: hostile, unit: hostile } },
          { ...chart("doughnut"), categories: [hostile, "b", "c", "d"] },
          { type: "table", title: hostile, columns: [{ label: hostile, unit: null, numeric: false }], rows: [[cell(hostile)]], totals: null, page_size: 25 },
          { type: "timeline", entries: [{ date: hostile, title: hostile, text: hostile }] },
          { type: "columns", columns: [[{ type: "heading", level: 3, text: hostile }], [{ type: "text", markdown: hostile }]] },
        ],
      };
      const root = document.createElement("main");
      draw(data, root);
      expect(root.querySelectorAll("img, script, b, a, iframe, object, embed, foreignObject, svg svg")).toHaveLength(0);
      for (const element of root.querySelectorAll("*")) {
        for (const name of element.getAttributeNames()) expect(name, hostile).not.toMatch(/^on|^href$|^src$|^style$|^xlink:/);
      }
      expect(root.textContent).toContain(hostile);
      expect(root.querySelector(".g-alert")?.className).toBe("g-alert g-alert--info");
    }
  });

  it("knows a tiny Markdown: paragraphs, lists, bold, italic and code, and nothing that leaves the page", () => {
    const drawn = markdown("A **strong** and *soft* `code`\nnext line\n\n- one\n- <i>two</i>\n\n1. first\n2. second\n\n# not a heading [a](https://example.org)");
    expect(drawn.querySelectorAll("p")).toHaveLength(2);
    expect(drawn.querySelector("strong")?.textContent).toBe("strong");
    expect(drawn.querySelector("em")?.textContent).toBe("soft");
    expect(drawn.querySelector("code")?.textContent).toBe("code");
    expect(drawn.querySelector("br")).not.toBeNull();
    expect([...drawn.querySelectorAll("ul li")].map((item) => item.textContent)).toEqual(["one", "<i>two</i>"]);
    expect(drawn.querySelectorAll("ol li")).toHaveLength(2);
    expect(drawn.querySelectorAll("a, i, h1")).toHaveLength(0);
    expect(drawn.textContent).toContain("# not a heading [a](https://example.org)");
  });

  it("refuses data that is not a report's, and says so as text", () => {
    expect(read("{")).toBeNull();
    expect(read(JSON.stringify({ format: 2, blocks: [] }))).toBeNull();
    document.body.innerHTML = '<main id="report"></main><script type="application/json" id="report-data">{"format":9}</script>';
    start();
    expect(document.documentElement.dataset.report).toBe("failed");
    expect(document.getElementById("report")?.textContent).toMatch(/^This report cannot be drawn/);
  });

  it("draws the page it is given and lays slides out by their level-1 headings", () => {
    const data: ReportData = {
      format: 1,
      title: "Two slides",
      layout: "slides",
      blocks: [
        { type: "heading", level: 1, text: "One" },
        { type: "figures", items: [{ label: "Margin", text: "121,450 EUR", value: "121450" }] },
        { type: "heading", level: 1, text: "Two" },
        { type: "divider" },
      ],
    };
    document.body.innerHTML = '<main id="report"></main><script type="application/json" id="report-data"></script>';
    document.getElementById("report-data")!.textContent = JSON.stringify(data);
    start();
    expect(document.documentElement.dataset.report).toBe("drawn");
    expect(document.querySelectorAll(".r-slide")).toHaveLength(2);
    expect(document.querySelector(".g-stat__value")?.getAttribute("data-value")).toBe("121450");
    expect(document.querySelector("h1")?.textContent).toBe("One");
    expect(document.head.querySelectorAll("style")).toHaveLength(1);
  });
});

describe("its source", () => {
  it("names no HTML sink, no eval and nothing that reaches out", () => {
    const source = readFileSync(join(import.meta.dirname, "../page-report/report.ts"), "utf-8");
    const code = source.replace(/\/\*\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
    expect(code).not.toMatch(/innerHTML|outerHTML|insertAdjacentHTML|document\.write|DOMParser|createContextualFragment|\beval\(|\bFunction\(|setTimeout|setInterval|fetch\(|XMLHttpRequest|WebSocket|sendBeacon|localStorage|sessionStorage|\.href\b|\.src\b|location/);
  });
});
