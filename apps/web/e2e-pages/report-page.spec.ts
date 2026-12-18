import { expect, test, type Frame, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/**
 * A report's page in a real browser (S97-06, ADR 0309 §3): a `report` artifact written as a person's, opened in the
 * console against the real API and its content host, drawn by the platform's renderer from the figures the platform
 * computed, under a policy that runs that script and nothing else.
 *
 * What decides: every figure, every mark of a chart and every cell of a table's total row is the platform's (read
 * back from the page's own data), the policy refused nothing in light and in dark mode, and a report whose every text
 * is an attack shows those texts as text, made no element of them and ran nothing.
 */
const ADMIN = "admin@northwind.dev";
const api = `http://localhost:${process.env.API_PORT ?? "8775"}`;
const content = `http://127.0.0.1:${process.env.API_PORT ?? "8775"}`;
const EXAMPLES = join(import.meta.dirname, "../../../packages/contracts/schemas/examples");
const example = (name: string): Record<string, unknown> => JSON.parse(readFileSync(join(EXAMPLES, `report.${name}.example.json`), "utf-8"));

interface Cell {
  text: string;
  value?: string;
}
interface Drawn {
  data: { blocks: Record<string, unknown>[] };
  figures: { label: string; text: string; value: string | null }[];
  charts: { kind: string; marks: number; titles: string[] }[];
  totals: string[][];
  refused: string[];
  scheme: string;
  background: string;
  drawn: string | undefined;
  scripts: number;
  images: number;
}

let written = 0;
async function write(report: unknown): Promise<string> {
  const answer = await fetch(`${api}/e2e/pages`, {
    method: "POST",
    body: JSON.stringify({ name: `report-${Date.now()}-${(written += 1)}`, title: "Report", type: "report", layout: "page", content: JSON.stringify(report) }),
  });
  return ((await answer.json()) as { id: string }).id;
}

const inner = (page: Page): Frame | undefined => page.frames().find((frame) => frame.parentFrame()?.parentFrame() === page.mainFrame());

/** Opens the report in the console, in `mode`, and reads what its page drew. */
async function open(page: Page, report: unknown, mode: "light" | "dark", heard: string[]): Promise<Drawn> {
  // The console's own preference; the script runs in every frame, and a sandboxed one has no storage.
  await page.addInitScript((chosen) => {
    if (window === window.top) window.localStorage.setItem("tranibor.theme", chosen);
  }, mode);
  page.on("console", (message) => {
    // A refusal of the policy, in any frame, in each engine's words; Chromium's notice that it does not know
    // `webrtc` is not one.
    if (/refused to|content.security.policy/i.test(message.text()) && !/unrecognized/i.test(message.text())) heard.push(`${message.text()} @ ${message.location().url}`);
  });
  await page.goto(`/api/v1/auth/login?as=${ADMIN}`);
  await page.goto(`/artifacts/${await write(report)}`);
  // A report is the platform's page: drawn at once, no "Run" to press.
  await expect(page.getByTestId("page-frame")).toBeVisible();
  await expect.poll(async () => (await inner(page)?.evaluate(() => document.documentElement.dataset.report).catch(() => undefined)) ?? "", { timeout: 20_000 }).toBe("drawn");
  return inner(page)!.evaluate(() => {
    const data = JSON.parse(document.getElementById("report-data")!.textContent!) as Drawn["data"];
    const root = getComputedStyle(document.documentElement);
    return {
      data,
      figures: [...document.querySelectorAll(".g-stat")].map((stat) => ({
        label: stat.querySelector(".g-stat__label")!.textContent!,
        text: stat.querySelector(".g-stat__value")!.textContent!,
        value: stat.querySelector(".g-stat__value")!.getAttribute("data-value"),
      })),
      charts: [...document.querySelectorAll("figure.r-chart")].map((figure) => ({
        kind: figure.getAttribute("data-kind")!,
        marks: figure.querySelectorAll("svg .r-mark").length,
        titles: [...figure.querySelectorAll("svg .r-mark > title")].map((title) => title.textContent!),
      })),
      totals: [...document.querySelectorAll("section.r-table tfoot tr")].map((row) => [...row.children].map((cell) => cell.textContent!)),
      refused: [...(globalThis as unknown as { TraniborReport: { refused: string[] } }).TraniborReport.refused],
      scheme: root.colorScheme,
      background: root.getPropertyValue("--g-background").trim(),
      drawn: document.documentElement.dataset.report,
      scripts: document.scripts.length,
      images: document.images.length,
    };
  });
}

/** Every block, those of columns included, in order. */
function blocks(data: Drawn["data"]): Record<string, unknown>[] {
  return data.blocks.flatMap((block) => (block.type === "columns" ? [block, ...(block.columns as Record<string, unknown>[][]).flat()] : [block]));
}

/** The marks a chart of the platform's data must have: a value of each series, a slice above zero, a whole point. */
function expectedMarks(chart: Record<string, unknown>): number {
  const series = chart.series as { values: Cell[] }[];
  if (chart.kind === "scatter") return (chart.points as { x: Cell; y: Cell }[]).filter((point) => point.x.value && point.y.value).length;
  if (chart.kind === "doughnut") return (series[0]?.values ?? []).filter((cell) => Number(cell.value) > 0).length;
  return series.flatMap((s) => s.values).filter((cell) => cell.value !== undefined).length;
}

const CASES = [
  { name: "margin-by-grade", figures: { "Total margin": "121,450 EUR", "Margin rate": "30.6 %" }, totals: [["Total", "397,140", "121,450", "30.6 %"]] },
  { name: "two-currencies", figures: { Margin: "149,822.50 EUR" }, totals: [["Total", "488,458.50", "149,822.50", "30.7 %"]] },
  { name: "tickets-by-status", figures: { Tickets: "12" }, totals: [] },
  { name: "two-scenarios", figures: { "Scenario B": "131,640 EUR", Difference: "+10,190 EUR" }, totals: [["Total", "121,450", "131,640", "+10,190"]] },
  { name: "monthly-trend", figures: { "Last month": "137 kEUR", "Change over the year": "−45 kEUR" }, totals: [] },
];

for (const mode of ["light", "dark"] as const) {
  for (const each of CASES) {
    test(`${each.name}, ${mode}: the platform's figures, a mark per value and the total row, and nothing refused`, async ({ page }) => {
      const heard: string[] = [];
      const policies: string[] = [];
      page.on("response", (response) => {
        if (response.url().startsWith(`${content}/p/`)) policies.push(response.headers()["content-security-policy"] ?? "");
      });
      const drawn = await open(page, example(each.name), mode, heard);

      // The figures: the page shows each one the platform wrote, the five cases' own included.
      const said = Object.fromEntries(drawn.figures.map((figure) => [figure.label, figure.text]));
      expect(said).toMatchObject(each.figures);
      const resolved = blocks(drawn.data).filter((block) => block.type === "figures").flatMap((block) => block.items as { label: string; text: string; value?: string }[]);
      expect(drawn.figures).toEqual(resolved.map((item) => ({ label: item.label, text: item.text, value: item.value ?? null })));

      // The charts: as many marks as the data has values, each saying the platform's text of its value.
      const charts = blocks(drawn.data).filter((block) => block.type === "chart");
      expect(drawn.charts.map((chart) => chart.kind)).toEqual(charts.map((chart) => chart.kind));
      charts.forEach((chart, index) => {
        expect(drawn.charts[index]!.marks).toBeGreaterThan(0);
        expect(drawn.charts[index]!.marks).toBe(expectedMarks(chart));
        const texts = (chart.series as { values: Cell[] }[]).flatMap((s) => s.values.filter((cell) => cell.value !== undefined).map((cell) => cell.text));
        for (const text of chart.kind === "doughnut" ? [] : texts) expect(drawn.charts[index]!.titles.some((title) => title.endsWith(`: ${text}`))).toBe(true);
      });
      // The tables with totals, the row computed over every row.
      expect(drawn.totals.slice(0, each.totals.length)).toEqual(each.totals);

      // The mode the console is in, and nothing refused, under the report's own policy.
      expect(drawn.scheme).toBe(mode);
      expect(drawn.background).toMatch(/^#[0-9a-f]{6}$/);
      expect(drawn.refused).toEqual([]);
      expect(heard).toEqual([]);
      expect(drawn.scripts).toBe(2);
      expect(policies.length).toBeGreaterThan(0);
      for (const policy of policies) {
        expect(policy).toMatch(new RegExp(`script-src ${content.replaceAll(".", "\\.")}/libs/report-[0-9.]+\\.js;`));
        expect(policy).not.toContain("'unsafe-inline' http");
        expect(policy).toContain("img-src 'none'");
      }
    });
  }
}

const ATTACKS = {
  label: '</script><img src=x onerror="window.pwned=1">',
  cell: '<b>bold</b><script>window.pwned=2</script><svg onload="window.pwned=3">',
  title: 'javascript:window.pwned=4</title><script>window.pwned=5</script>',
};

test("a report whose every text is an attack shows each one as text, and runs nothing", async ({ page }) => {
  const report = example("tickets-by-status") as { title: string; datasets: { rows: unknown[][] }[]; blocks: Record<string, unknown>[] };
  report.title = ATTACKS.title;
  report.datasets[0]!.rows[0]![1] = ATTACKS.cell;
  report.datasets[0]!.rows[0]![3] = ATTACKS.label;
  report.blocks[0]!.text = ATTACKS.title;
  (report.blocks[1]!.items as { label: string }[])[0]!.label = ATTACKS.label;
  report.blocks.push({ type: "text", markdown: `[click](javascript:window.pwned=6) ${ATTACKS.cell}` });
  report.blocks.push({ type: "callout", tone: "danger", title: ATTACKS.label, markdown: `**${ATTACKS.cell}**` });

  const heard: string[] = [];
  const drawn = await open(page, report, "light", heard);
  const frame = inner(page)!;
  const seen = await frame.evaluate(() => ({
    pwned: (window as unknown as { pwned?: number }).pwned,
    title: document.title,
    text: document.body.innerText,
    made: document.querySelectorAll("img, b, a, iframe, object, embed, svg svg, main script").length,
    handlers: [...document.querySelectorAll("*")].flatMap((element) => element.getAttributeNames().filter((name) => /^on/i.test(name))),
  }));
  expect(seen.pwned).toBeUndefined();
  expect(seen.made).toBe(0);
  expect(seen.handlers).toEqual([]);
  expect(seen.title).toBe(ATTACKS.title);
  for (const attack of Object.values(ATTACKS)) expect(seen.text).toContain(attack);
  expect(seen.text).toContain("[click](javascript:window.pwned=6)");
  // The figure's label is a text, and so is the doughnut's category and the table's cell.
  expect(drawn.figures[0]!.label).toBe(ATTACKS.label);
  expect(drawn.images).toBe(0);
  expect(drawn.scripts).toBe(2);
  expect(drawn.refused).toEqual([]);
  expect(heard).toEqual([]);
});
