// SPDX-License-Identifier: Apache-2.0
/**
 * The report's renderer (S97-06, ADR 0309 §2 and §3): the platform's script that draws a report's page.
 *
 * The content host writes a report's page as its resolved data, inert, in `<script type="application/json"
 * id="report-data">`, then loads this script from `/libs/` (`content/report.py`). Every figure is in that data,
 * computed and written by the platform (`text`, and its exact decimal `value`): this script computes nothing but
 * where to draw it.
 *
 * Every string of the data was written by a model or read from a dataset, so every one is UNTRUSTED. The walls of
 * this script, which `tests/page-report.test.ts` and `e2e-pages/report-page.spec.ts` hold:
 * - a text is only ever a text node (`textContent`, `createTextNode`): no `innerHTML`, `outerHTML`,
 *   `insertAdjacentHTML`, `document.write`, `DOMParser` nor `Range.createContextualFragment`;
 * - an element is created by a name written here, and an attribute is set by a name written here, never one from
 *   the data: no `on*` handler, no `href`, no `src`, no `style` attribute (a style is set through the CSSOM);
 * - no `eval`, no `Function`, no timer given a string, no network, no storage, no link and no image;
 * - Markdown is a tiny subset (paragraphs, lists, bold, italic, code), parsed here into elements: what looks like
 *   HTML or a link stays text.
 *
 * Built into `/libs/report-<version>.js` by `pnpm page:kit` (`scripts/page-kit.mts`), with a drift test; a version
 * once served is never rewritten.
 */

export const FORMAT = 1;

export interface Cell {
  text: string;
  /** The exact decimal of a number; absent for a text or a null. */
  value?: string;
}
export interface Column {
  label: string;
  unit: string | null;
  numeric: boolean;
}
export interface Series {
  label: string;
  unit: string | null;
  format: string;
  values: Cell[];
}
export type ChartKind = "bar" | "line" | "area" | "stacked" | "doughnut" | "scatter";
export type Block =
  | { type: "heading"; level: number; text: string }
  | { type: "text"; markdown: string }
  | { type: "callout"; tone: string; title: string | null; markdown: string }
  | { type: "divider" }
  | { type: "figures"; items: (Cell & { label: string })[] }
  | {
      type: "chart";
      kind: ChartKind;
      title: string | null;
      show_table: boolean;
      x: { label: string; unit: string | null };
      y?: { label: string; unit: string | null };
      categories: string[];
      series: Series[];
      points: { x: Cell; y: Cell }[];
    }
  | { type: "table"; title: string | null; columns: Column[]; rows: Cell[][]; totals: Cell[] | null; page_size: number }
  | { type: "timeline"; entries: { date: string; title: string; text: string | null }[] }
  | { type: "columns"; columns: Block[][] };
export interface ReportData {
  format: number;
  title: string;
  layout: "document" | "slides";
  blocks: Block[];
}

const SVG = "http://www.w3.org/2000/svg";
const TONES = new Set(["info", "success", "warning", "danger"]);
const KINDS = new Set<ChartKind>(["bar", "line", "area", "stacked", "doughnut", "scatter"]);
/** The series a chart may have, each in a colour of the theme. */
const COLOURS = 8;

// ── Elements, by names written here ───────────────────────────────────────────────────────────────────────

/** An HTML element of a tag written here, with its classes and, when given, a text. */
function el<K extends keyof HTMLElementTagNameMap>(tag: K, classes = "", text?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  if (classes) made.className = classes;
  if (text !== undefined) made.textContent = text;
  return made;
}

type SvgAttribute = "viewBox" | "x" | "y" | "x1" | "x2" | "y1" | "y2" | "width" | "height" | "cx" | "cy" | "r" | "d" | "class" | "text-anchor" | "role" | "aria-label" | "data-value" | "data-series";

/** An SVG element of a tag written here; its attributes are among `SvgAttribute`, and none is a handler or an address. */
function svg<K extends keyof SVGElementTagNameMap>(tag: K, attributes: Partial<Record<SvgAttribute, string | number>> = {}): SVGElementTagNameMap[K] {
  const made = document.createElementNS(SVG, tag);
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, String(value));
  return made;
}

/** An SVG text, its words as a text node. */
function svgText(text: string, attributes: Partial<Record<SvgAttribute, string | number>>): SVGTextElement {
  const made = svg("text", attributes);
  made.textContent = text;
  return made;
}

/** What a mark says when it is hovered: an SVG `<title>`, a text. */
function said(mark: SVGElement, text: string): SVGElement {
  const title = svg("title");
  title.textContent = text;
  mark.append(title);
  return mark;
}

const str = (value: unknown): string => (typeof value === "string" ? value : value === null || value === undefined ? "" : String(value));
const num = (cell: Cell | undefined): number | null => {
  if (!cell || typeof cell.value !== "string") return null;
  const read = Number(cell.value);
  return Number.isFinite(read) ? read : null;
};
const headed = (label: string, unit: string | null): string => (unit ? `${label} (${unit})` : label);

// ── Markdown: a tiny subset, parsed into elements ─────────────────────────────────────────────────────────

/** `**bold**`, `*italic*` or `_italic_`, and `` `code` ``; everything else, `<b>` and `[a](b)` included, is text. */
const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\s][^*\n]*\*|_[^_\s][^_\n]*_)/;

function inline(text: string): Node[] {
  const nodes: Node[] = [];
  for (const part of text.split(INLINE)) {
    if (!part) continue;
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) nodes.push(el("strong", "", part.slice(2, -2)));
    else if (part.startsWith("`") && part.endsWith("`") && part.length > 2) nodes.push(el("code", "g-mono", part.slice(1, -1)));
    else if ((part.startsWith("*") || part.startsWith("_")) && part.endsWith(part[0]!) && part.length > 2) nodes.push(el("em", "", part.slice(1, -1)));
    else nodes.push(document.createTextNode(part));
  }
  return nodes;
}

const BULLET = /^\s*[-*+]\s+/;
const NUMBERED = /^\s*\d{1,3}[.)]\s+/;

/** Paragraphs (separated by a blank line), lists (`- ` or `1. `) and the inline subset. A heading's `#` is text. */
export function markdown(text: string): HTMLElement {
  const held = el("div", "r-text");
  for (const chunk of str(text).replace(/\r\n?/g, "\n").split(/\n\s*\n/)) {
    const lines = chunk.split("\n").filter((line) => line.trim() !== "");
    if (lines.length === 0) continue;
    const listed = lines.every((line) => BULLET.test(line)) ? BULLET : lines.every((line) => NUMBERED.test(line)) ? NUMBERED : null;
    if (listed) {
      const list = el(listed === BULLET ? "ul" : "ol");
      for (const line of lines) {
        const item = el("li");
        item.append(...inline(line.replace(listed, "")));
        list.append(item);
      }
      held.append(list);
      continue;
    }
    const paragraph = el("p");
    lines.forEach((line, index) => {
      if (index > 0) paragraph.append(el("br"));
      paragraph.append(...inline(line.trim()));
    });
    held.append(paragraph);
  }
  return held;
}

// ── Charts, as SVG ────────────────────────────────────────────────────────────────────────────────────────

const W = 640;
const H = 300;
const PAD = { left: 64, right: 16, top: 20, bottom: 44 };

/** Round steps for an axis from `low` to `high`, zero included. */
export function ticks(low: number, high: number, count = 5): number[] {
  let lo = Math.min(0, low);
  let hi = Math.max(0, high);
  if (lo === hi) hi = lo + 1;
  const raw = (hi - lo) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
  lo = Math.floor(lo / step) * step;
  hi = Math.ceil(hi / step) * step;
  const out: number[] = [];
  for (let at = lo; at <= hi + step / 2; at += step) out.push(Number(at.toPrecision(12)));
  return out;
}

const TICK = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const tickText = (value: number, format: string): string => (format === "percent" ? `${TICK.format(value * 100)} %` : TICK.format(value));
const short = (text: string, most = 16): string => (text.length > most ? `${text.slice(0, most - 1)}…` : text);

interface Frame {
  plot: SVGSVGElement;
  /** The vertical position of a value. */
  y: (value: number) => number;
}

/** An SVG with its value axis, from the values it will draw. */
function valueAxis(label: string, values: number[], format: string): Frame {
  const plot = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label });
  const steps = ticks(Math.min(...values, 0), Math.max(...values, 0));
  const low = steps[0]!;
  const high = steps[steps.length - 1]!;
  const y = (value: number) => PAD.top + ((high - value) / (high - low)) * (H - PAD.top - PAD.bottom);
  const axis = svg("g", { class: "r-axis" });
  for (const at of steps) {
    axis.append(svg("line", { class: at === 0 ? "r-zero" : "r-grid", x1: PAD.left, x2: W - PAD.right, y1: y(at), y2: y(at) }));
    axis.append(svgText(tickText(at, format), { class: "r-tick", x: PAD.left - 8, y: y(at) + 4, "text-anchor": "end" }));
  }
  plot.append(axis);
  return { plot, y };
}

/** The labels of the categories, under their bands. */
function categoryAxis(plot: SVGSVGElement, categories: string[], centre: (index: number) => number): void {
  const every = Math.max(1, Math.ceil(categories.length / 12));
  const axis = svg("g", { class: "r-axis" });
  categories.forEach((category, index) => {
    if (index % every !== 0) return;
    axis.append(said(svgText(short(category), { class: "r-tick", x: centre(index), y: H - PAD.bottom + 18, "text-anchor": "middle" }), category));
  });
  plot.append(axis);
}

const colour = (index: number): string => `r-s${(index % COLOURS) + 1}`;

/** A mark: one value of one series, with the platform's text of it. */
function mark<K extends "rect" | "circle" | "path">(tag: K, attributes: Partial<Record<SvgAttribute, string | number>>, series: number, value: Cell, words: string): SVGElementTagNameMap[K] {
  const made = svg(tag, { ...attributes, class: `r-mark ${colour(series)}`, "data-series": series, "data-value": value.value ?? "" });
  return said(made, words) as SVGElementTagNameMap[K];
}

function bars(chart: Extract<Block, { type: "chart" }>, stacked: boolean): SVGSVGElement {
  const n = chart.categories.length;
  const present = chart.series.flatMap((s) => s.values.map(num)).filter((v): v is number => v !== null);
  let values = present;
  if (stacked) {
    values = chart.categories.flatMap((_, i) => {
      const at = chart.series.map((s) => num(s.values[i]) ?? 0);
      return [at.filter((v) => v > 0).reduce((a, b) => a + b, 0), at.filter((v) => v < 0).reduce((a, b) => a + b, 0)];
    });
  }
  const { plot, y } = valueAxis(chart.title ?? chart.x.label, values, chart.series[0]?.format ?? "number");
  const band = (W - PAD.left - PAD.right) / Math.max(n, 1);
  const centre = (i: number) => PAD.left + band * (i + 0.5);
  const groups = stacked ? 1 : Math.max(chart.series.length, 1);
  const width = (band * 0.72) / groups;
  const labelled = !stacked && n * chart.series.length <= 24;
  const marks = svg("g");
  chart.categories.forEach((category, i) => {
    let up = 0;
    let down = 0;
    chart.series.forEach((series, s) => {
      const cell = series.values[i];
      const value = num(cell);
      if (value === null || !cell) return;
      let from = 0;
      let to = value;
      if (stacked) {
        from = value >= 0 ? up : down;
        to = from + value;
        if (value >= 0) up = to;
        else down = to;
      }
      const x = stacked ? centre(i) - width / 2 : centre(i) - (band * 0.72) / 2 + width * s;
      const top = Math.min(y(from), y(to));
      const height = Math.max(Math.abs(y(from) - y(to)), 0.5);
      marks.append(mark("rect", { x, y: top, width: Math.max(width - 2, 1), height }, s, cell, `${category} · ${series.label}: ${cell.text}`));
      if (labelled) marks.append(svgText(cell.text, { class: "r-value", x: x + width / 2, y: value >= 0 ? top - 4 : top + height + 12, "text-anchor": "middle" }));
    });
  });
  plot.append(marks);
  categoryAxis(plot, chart.categories, centre);
  return plot;
}

function lines(chart: Extract<Block, { type: "chart" }>, area: boolean): SVGSVGElement {
  const n = chart.categories.length;
  const present = chart.series.flatMap((s) => s.values.map(num)).filter((v): v is number => v !== null);
  const { plot, y } = valueAxis(chart.title ?? chart.x.label, present, chart.series[0]?.format ?? "number");
  const span = W - PAD.left - PAD.right;
  const centre = (i: number) => (n <= 1 ? PAD.left + span / 2 : PAD.left + (span * i) / (n - 1));
  chart.series.forEach((series, s) => {
    // A null breaks the line: the next value starts another stretch.
    const stretches: [number, number][][] = [[]];
    series.values.forEach((cell, i) => {
      const value = num(cell);
      if (value === null) stretches.push([]);
      else stretches[stretches.length - 1]!.push([centre(i), y(value)]);
    });
    for (const stretch of stretches.filter((points) => points.length > 0)) {
      const path = stretch.map(([px, py], i) => `${i === 0 ? "M" : "L"}${px.toFixed(2)},${py.toFixed(2)}`).join("");
      if (area) {
        const base = y(0).toFixed(2);
        const shape = `${path}L${stretch[stretch.length - 1]![0].toFixed(2)},${base}L${stretch[0]![0].toFixed(2)},${base}Z`;
        plot.append(svg("path", { d: shape, class: `r-area ${colour(s)}` }));
      }
      plot.append(svg("path", { d: path, class: `r-line ${colour(s)}` }));
    }
    series.values.forEach((cell, i) => {
      const value = num(cell);
      if (value === null) return;
      plot.append(mark("circle", { cx: centre(i), cy: y(value), r: 4 }, s, cell, `${chart.categories[i] ?? ""} · ${series.label}: ${cell.text}`));
    });
  });
  categoryAxis(plot, chart.categories, centre);
  return plot;
}

/** A slice of the doughnut from `start` to `end`, in turns. */
function slice(start: number, end: number, outer: number, inner: number, cx: number, cy: number): string {
  const at = (turn: number, radius: number) => [cx + radius * Math.sin(turn * 2 * Math.PI), cy - radius * Math.cos(turn * 2 * Math.PI)].map((v) => v.toFixed(3)).join(",");
  if (end - start >= 0.9999) {
    // A whole ring: two halves, since one arc cannot end where it starts.
    return `M${at(0, outer)}A${outer},${outer} 0 1 1 ${at(0.5, outer)}A${outer},${outer} 0 1 1 ${at(0, outer)}M${at(0, inner)}A${inner},${inner} 0 1 0 ${at(0.5, inner)}A${inner},${inner} 0 1 0 ${at(0, inner)}Z`;
  }
  const large = end - start > 0.5 ? 1 : 0;
  return `M${at(start, outer)}A${outer},${outer} 0 ${large} 1 ${at(end, outer)}L${at(end, inner)}A${inner},${inner} 0 ${large} 0 ${at(start, inner)}Z`;
}

function doughnut(chart: Extract<Block, { type: "chart" }>): SVGSVGElement {
  const plot = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": chart.title ?? chart.x.label });
  const series = chart.series[0];
  if (!series) return plot;
  // A share is of what is above zero: a null, a zero or a negative value has no slice, and stays in the table.
  const shares = series.values.map((cell) => Math.max(num(cell) ?? 0, 0));
  const total = shares.reduce((a, b) => a + b, 0);
  if (total <= 0) return plot;
  let turn = 0;
  shares.forEach((share, i) => {
    const cell = series.values[i];
    if (share <= 0 || !cell) return;
    const end = turn + share / total;
    plot.append(mark("path", { d: slice(turn, end, 120, 72, W / 2, H / 2) }, i, cell, `${chart.categories[i] ?? ""}: ${cell.text}`));
    turn = end;
  });
  return plot;
}

function scatter(chart: Extract<Block, { type: "chart" }>): SVGSVGElement {
  const xs = chart.points.map((p) => num(p.x)).filter((v): v is number => v !== null);
  const { plot, y } = valueAxis(chart.title ?? chart.x.label, chart.points.map((p) => num(p.y)).filter((v): v is number => v !== null), "number");
  const steps = ticks(Math.min(...xs, 0), Math.max(...xs, 0));
  const low = steps[0]!;
  const high = steps[steps.length - 1]!;
  const x = (value: number) => PAD.left + ((value - low) / (high - low)) * (W - PAD.left - PAD.right);
  const axis = svg("g", { class: "r-axis" });
  for (const at of steps) axis.append(svgText(tickText(at, "number"), { class: "r-tick", x: x(at), y: H - PAD.bottom + 18, "text-anchor": "middle" }));
  plot.append(axis);
  for (const point of chart.points) {
    const across = num(point.x);
    const up = num(point.y);
    if (across === null || up === null) continue;
    plot.append(mark("circle", { cx: x(across), cy: y(up), r: 4 }, 0, point.y, `${chart.x.label}: ${point.x.text}, ${chart.y?.label ?? ""}: ${point.y.text}`));
  }
  return plot;
}

/** The legend: one entry per series, or per category of a doughnut. */
function legend(entries: string[]): HTMLElement {
  const list = el("ul", "r-legend");
  entries.forEach((entry, i) => {
    const item = el("li");
    item.append(el("span", `r-swatch r-b${(i % COLOURS) + 1}`), document.createTextNode(entry));
    list.append(item);
  });
  return list;
}

/** A chart's values as the table a reader can read instead: the platform's texts, cell by cell. */
function chartTable(chart: Extract<Block, { type: "chart" }>): Extract<Block, { type: "table" }> {
  if (chart.kind === "scatter") {
    const y = chart.y ?? { label: "", unit: null };
    return {
      type: "table",
      title: null,
      columns: [{ label: chart.x.label, unit: chart.x.unit, numeric: true }, { label: y.label, unit: y.unit, numeric: true }],
      rows: chart.points.map((p) => [p.x, p.y]),
      totals: null,
      page_size: 25,
    };
  }
  return {
    type: "table",
    title: null,
    columns: [{ label: chart.x.label, unit: chart.x.unit, numeric: false }, ...chart.series.map((s) => ({ label: s.label, unit: null, numeric: true }))],
    rows: chart.categories.map((category, i) => [{ text: category }, ...chart.series.map((s) => s.values[i] ?? { text: "—" })]),
    totals: null,
    page_size: 25,
  };
}

function chartBlock(chart: Extract<Block, { type: "chart" }>): HTMLElement {
  const figure = el("figure", "g-card r-chart");
  const kind = KINDS.has(chart.kind) ? chart.kind : "bar";
  figure.dataset.kind = kind;
  if (chart.title) figure.append(el("figcaption", "g-card__title", str(chart.title)));
  const plot = kind === "doughnut" ? doughnut(chart) : kind === "scatter" ? scatter(chart) : kind === "line" || kind === "area" ? lines(chart, kind === "area") : bars(chart, kind === "stacked");
  figure.append(plot);
  if (kind === "doughnut") figure.append(legend(chart.categories.map((category, i) => `${category}: ${chart.series[0]?.values[i]?.text ?? "—"}`)));
  else if (chart.series.length > 1) figure.append(legend(chart.series.map((s) => headed(s.label, s.unit))));
  const details = el("details", "r-as-table");
  details.open = chart.show_table === true;
  details.append(el("summary", "g-muted", "Show as a table"), tableBlock(chartTable(chart)));
  figure.append(details);
  return figure;
}

// ── Tables: sorted, filtered and paged by the reader ───────────────────────────────────────────────────────

function tableBlock(table: Extract<Block, { type: "table" }>): HTMLElement {
  const holder = el("section", "r-table");
  if (table.title) holder.append(el("h3", "g-card__title", table.title));
  const size = Math.min(Math.max(Math.trunc(Number(table.page_size)) || 25, 5), 200);
  const columns = Array.isArray(table.columns) ? table.columns : [];
  const rows = Array.isArray(table.rows) ? table.rows : [];
  const state = { column: -1, direction: 1, filter: "", page: 0 };

  const tools = el("div", "g-toolbar r-tools");
  const filter = el("input", "g-input r-filter");
  filter.type = "search";
  filter.placeholder = "Filter the rows";
  filter.setAttribute("aria-label", "Filter the rows");
  const count = el("span", "g-muted r-count");
  const previous = el("button", "g-btn g-btn--sm", "Previous");
  const next = el("button", "g-btn g-btn--sm", "Next");
  previous.type = next.type = "button";
  if (rows.length > 5) tools.append(filter);
  tools.append(count);
  if (rows.length > size) tools.append(previous, next);

  const wrap = el("div", "g-table-wrap");
  const grid = el("table", "g-table");
  const head = el("thead");
  const heading = el("tr");
  const body = el("tbody");
  const sorters: HTMLTableCellElement[] = [];
  columns.forEach((column, index) => {
    const cell = el("th", column.numeric ? "r-num" : "");
    cell.scope = "col";
    const button = el("button", "r-sort", headed(str(column.label), column.unit));
    button.type = "button";
    button.addEventListener("click", () => {
      state.direction = state.column === index ? -state.direction : 1;
      state.column = index;
      state.page = 0;
      draw();
    });
    cell.append(button);
    sorters.push(cell);
    heading.append(cell);
  });
  head.append(heading);
  grid.append(head, body);
  if (table.totals) {
    const foot = el("tfoot");
    const total = el("tr", "r-total");
    table.totals.forEach((cell, index) => total.append(el("td", columns[index]?.numeric ? "r-num" : "", str(cell?.text))));
    foot.append(total);
    grid.append(foot);
  }
  wrap.append(grid);

  const order = (a: Cell[], b: Cell[]): number => {
    const left = a[state.column];
    const right = b[state.column];
    const [x, y] = [num(left), num(right)];
    if (x !== null || y !== null) {
      if (x === null) return 1;
      if (y === null) return -1;
      return (x - y) * state.direction;
    }
    return str(left?.text).localeCompare(str(right?.text)) * state.direction;
  };

  function draw(): void {
    const wanted = state.filter.trim().toLowerCase();
    const kept = wanted ? rows.filter((row) => row.some((cell) => str(cell?.text).toLowerCase().includes(wanted))) : [...rows];
    if (state.column >= 0) kept.sort(order);
    const pages = Math.max(1, Math.ceil(kept.length / size));
    state.page = Math.min(state.page, pages - 1);
    const first = state.page * size;
    const shown = kept.slice(first, first + size);
    body.replaceChildren(
      ...shown.map((row) => {
        const line = el("tr");
        row.forEach((cell, index) => line.append(el("td", columns[index]?.numeric ? "r-num" : "", str(cell?.text))));
        return line;
      }),
    );
    sorters.forEach((cell, index) => cell.setAttribute("aria-sort", index !== state.column ? "none" : state.direction > 0 ? "ascending" : "descending"));
    count.textContent = kept.length === 0 ? "No row" : `Rows ${first + 1}–${first + shown.length} of ${kept.length}`;
    previous.disabled = state.page === 0;
    next.disabled = state.page >= pages - 1;
  }
  filter.addEventListener("input", () => {
    state.filter = filter.value;
    state.page = 0;
    draw();
  });
  previous.addEventListener("click", () => {
    state.page -= 1;
    draw();
  });
  next.addEventListener("click", () => {
    state.page += 1;
    draw();
  });
  draw();
  holder.append(tools, wrap);
  return holder;
}

// ── The other blocks ───────────────────────────────────────────────────────────────────────────────────────

function figuresBlock(block: Extract<Block, { type: "figures" }>): HTMLElement {
  const row = el("div", "g-stats r-figures");
  for (const item of Array.isArray(block.items) ? block.items : []) {
    const stat = el("div", "g-stat");
    const value = el("div", "g-stat__value", str(item.text));
    if (typeof item.value === "string") value.dataset.value = item.value;
    stat.append(el("div", "g-stat__label", str(item.label)), value);
    row.append(stat);
  }
  return row;
}

function timelineBlock(block: Extract<Block, { type: "timeline" }>): HTMLElement {
  const list = el("ol", "g-timeline");
  for (const entry of Array.isArray(block.entries) ? block.entries : []) {
    const item = el("li", "g-timeline__item");
    item.append(el("div", "g-muted", str(entry.date)), el("strong", "", str(entry.title)));
    if (entry.text) item.append(el("p", "", str(entry.text)));
    list.append(item);
  }
  return list;
}

/** One block, drawn; a block of a type this version does not know says so, as text. */
export function block(given: Block): HTMLElement {
  switch (given.type) {
    case "heading": {
      const level = given.level === 1 ? "h1" : given.level === 3 ? "h3" : "h2";
      return el(level, level === "h1" ? "g-title" : "", str(given.text));
    }
    case "text":
      return markdown(given.markdown);
    case "callout": {
      const tone = TONES.has(given.tone) ? given.tone : "info";
      const box = el("div", `g-alert g-alert--${tone}`);
      box.setAttribute("role", "note");
      if (given.title) box.append(el("strong", "", str(given.title)));
      box.append(markdown(given.markdown));
      return box;
    }
    case "divider":
      return el("hr", "g-divider");
    case "figures":
      return figuresBlock(given);
    case "chart":
      return chartBlock(given);
    case "table":
      return tableBlock(given);
    case "timeline":
      return timelineBlock(given);
    case "columns": {
      const columns = Array.isArray(given.columns) ? given.columns : [];
      const row = el("div", `r-columns r-n${Math.min(Math.max(columns.length, 2), 4)}`);
      for (const column of columns) {
        const cell = el("div", "r-column");
        cell.append(...(Array.isArray(column) ? column : []).map(block));
        row.append(cell);
      }
      return row;
    }
    default:
      return el("p", "g-muted", "A block this page cannot draw.");
  }
}

/** The report's look, a stylesheet of this script (the page's policy lets a `<style>` in; its text is written here). */
const LOOK = `
.r-report{max-width:1120px;margin:0 auto;padding:24px 20px 48px;display:flex;flex-direction:column;gap:20px;
  font-family:var(--g-font-sans,system-ui,sans-serif);color:var(--g-foreground,#1a1a1a);overflow-wrap:anywhere}
.r-slide{display:flex;flex-direction:column;gap:16px;padding:24px}
.r-text p{margin:0 0 .6em}.r-text ul,.r-text ol{margin:0 0 .6em;padding-left:1.4em}
.r-columns{display:grid;gap:16px;grid-template-columns:repeat(2,minmax(0,1fr))}
.r-n3{grid-template-columns:repeat(3,minmax(0,1fr))}.r-n4{grid-template-columns:repeat(4,minmax(0,1fr))}
.r-column{display:flex;flex-direction:column;gap:16px;min-width:0}
@media (max-width:720px){.r-columns,.r-n3,.r-n4{grid-template-columns:minmax(0,1fr)}}
.r-chart{margin:0;display:flex;flex-direction:column;gap:8px}
.r-chart svg{display:block;width:100%;height:auto}
.r-tick{fill:var(--g-muted-foreground,#666);font-size:11px}
.r-grid{stroke:var(--g-border,#ddd);stroke-width:1}.r-zero{stroke:var(--g-muted-foreground,#888);stroke-width:1}
.r-value{fill:var(--g-foreground,#1a1a1a);font-size:11px}
.r-line{fill:none!important;stroke-width:2}.r-area{stroke:none!important;opacity:.22}
.r-mark{stroke:var(--g-background,#fff);stroke-width:1}
.r-s1{fill:var(--g-chart-1,#4f6bed);stroke:var(--g-chart-1,#4f6bed)}.r-b1{background:var(--g-chart-1,#4f6bed)}
.r-s2{fill:var(--g-chart-2,#2f9e8f);stroke:var(--g-chart-2,#2f9e8f)}.r-b2{background:var(--g-chart-2,#2f9e8f)}
.r-s3{fill:var(--g-chart-3,#d9488f);stroke:var(--g-chart-3,#d9488f)}.r-b3{background:var(--g-chart-3,#d9488f)}
.r-s4{fill:var(--g-chart-4,#e8a33d);stroke:var(--g-chart-4,#e8a33d)}.r-b4{background:var(--g-chart-4,#e8a33d)}
.r-s5{fill:var(--g-chart-5,#5bb6d6);stroke:var(--g-chart-5,#5bb6d6)}.r-b5{background:var(--g-chart-5,#5bb6d6)}
.r-s6{fill:color-mix(in oklab,var(--g-chart-1,#4f6bed) 55%,var(--g-foreground,#000));stroke:color-mix(in oklab,var(--g-chart-1,#4f6bed) 55%,var(--g-foreground,#000))}.r-b6{background:color-mix(in oklab,var(--g-chart-1,#4f6bed) 55%,var(--g-foreground,#000))}
.r-s7{fill:color-mix(in oklab,var(--g-chart-2,#2f9e8f) 55%,var(--g-foreground,#000));stroke:color-mix(in oklab,var(--g-chart-2,#2f9e8f) 55%,var(--g-foreground,#000))}.r-b7{background:color-mix(in oklab,var(--g-chart-2,#2f9e8f) 55%,var(--g-foreground,#000))}
.r-s8{fill:color-mix(in oklab,var(--g-chart-3,#d9488f) 55%,var(--g-foreground,#000));stroke:color-mix(in oklab,var(--g-chart-3,#d9488f) 55%,var(--g-foreground,#000))}.r-b8{background:color-mix(in oklab,var(--g-chart-3,#d9488f) 55%,var(--g-foreground,#000))}
.r-legend{display:flex;flex-wrap:wrap;gap:6px 16px;list-style:none;margin:0;padding:0;font-size:13px}
.r-swatch{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:baseline}
.r-as-table summary{cursor:pointer;font-size:13px}
.r-table{display:flex;flex-direction:column;gap:8px;min-width:0}
.r-tools{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.r-filter{max-width:260px}.r-count{font-size:13px;margin-right:auto}
.r-num{text-align:right;font-variant-numeric:tabular-nums}
.r-sort{all:unset;cursor:pointer}.r-sort:focus-visible{outline:2px solid var(--g-ring,#4f6bed);outline-offset:2px}
.r-total td{font-weight:600;border-top:2px solid var(--g-border,#ddd)}
.r-refused{white-space:pre-wrap}
`;

/** What the platform's page holds, read and checked for its shape; `null` when it is not a report's data. */
export function read(text: string): ReportData | null {
  try {
    const data = JSON.parse(text) as ReportData;
    if (!data || typeof data !== "object" || data.format !== FORMAT || !Array.isArray(data.blocks)) return null;
    return data;
  } catch {
    return null;
  }
}

/** The report's blocks, as slides (each level-1 heading starts one) or one flow. */
export function draw(data: ReportData, root: HTMLElement): void {
  root.className = "r-report";
  const blocks = data.blocks;
  const first = blocks[0];
  // The title is the document's; it is drawn again only when no heading of level 1 opens the report.
  const titled = first?.type === "heading" && first.level === 1;
  const drawn: HTMLElement[] = titled ? [] : [el("h1", "g-title", str(data.title))];
  if (data.layout === "slides") {
    let slide: HTMLElement | null = null;
    for (const given of blocks) {
      if (!slide || (given.type === "heading" && given.level === 1)) {
        slide = el("section", "g-card r-slide");
        drawn.push(slide);
      }
      slide.append(block(given));
    }
  } else {
    drawn.push(...blocks.map(block));
  }
  root.replaceChildren(...drawn);
}

/** The policy's refusals this page met, for whoever checks it (the render check, ADR 0309 §6, and the tests). */
const refused: string[] = [];

export function start(): void {
  document.addEventListener("securitypolicyviolation", (event) => refused.push(`${event.effectiveDirective} ${event.blockedURI}`));
  if (!Object.hasOwn(globalThis, "TraniborReport")) Object.defineProperty(globalThis, "TraniborReport", { value: Object.freeze({ refused }) });
  const look = el("style");
  look.textContent = LOOK;
  document.head.append(look);
  const root = document.getElementById("report") ?? document.body.appendChild(el("main"));
  const source = document.getElementById("report-data");
  const data = source ? read(source.textContent ?? "") : null;
  try {
    if (!data) throw new Error("its data is not a report's");
    draw(data, root);
    document.documentElement.dataset.report = "drawn";
  } catch (error) {
    root.replaceChildren(el("p", "g-muted r-refused", `This report cannot be drawn: ${error instanceof Error ? error.message : str(error)}`));
    document.documentElement.dataset.report = "failed";
  }
  root.removeAttribute("aria-busy");
}
