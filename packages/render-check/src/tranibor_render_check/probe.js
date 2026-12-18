// SPDX-License-Identifier: Apache-2.0
// What the render check reads in a page once it has drawn (ADR 0309 §6). Evaluated by Playwright, from
// outside the page's own script: the page cannot change what this function is, only what it finds.
// It reads, and changes nothing. Bounded: at most MAX_TEXTS elements of text are reported.
(() => {
  const MAX_TEXTS = 1500;
  const SKIPPED = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "TITLE", "HEAD"]);
  const root = document.documentElement;
  const body = document.body;

  const describe = (el) => {
    let name = el.tagName.toLowerCase();
    if (el.id) name += "#" + el.id;
    else if (el.classList && el.classList.length) name += "." + Array.from(el.classList).slice(0, 2).join(".");
    const parent = el.parentElement;
    if (parent && parent !== body && parent !== root) name = describe_short(parent) + " > " + name;
    return name.slice(0, 180);
  };
  const describe_short = (el) => {
    let name = el.tagName.toLowerCase();
    if (el.id) return name + "#" + el.id;
    if (el.classList && el.classList.length) name += "." + el.classList[0];
    return name;
  };
  const shown = (el) => {
    for (let at = el; at && at.nodeType === 1; at = at.parentElement) {
      const style = getComputedStyle(at);
      if (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity) === 0) return false;
    }
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };

  // Overflow: the document wider than the window, and the element that reaches furthest to the right.
  const width = root.clientWidth;
  const scrollWidth = Math.max(root.scrollWidth, body ? body.scrollWidth : 0);
  let widest = null;
  if (scrollWidth > width + 1 && body) {
    let right = width + 1;
    for (const el of body.querySelectorAll("*")) {
      const box = el.getBoundingClientRect();
      if (box.right > right && box.width > 0 && box.height > 0) {
        right = box.right;
        widest = describe(el);
      }
    }
  }

  // Charts: a Chart.js chart with no data point, a canvas with nothing painted, an SVG with no mark.
  const empty = [];
  const charts = window.Chart && typeof window.Chart.getChart === "function" ? window.Chart : null;
  for (const canvas of document.querySelectorAll("canvas")) {
    if (!shown(canvas)) continue;
    const chart = charts ? charts.getChart(canvas) : null;
    if (chart) {
      const datasets = (chart.data && chart.data.datasets) || [];
      const points = datasets.reduce(
        (n, set) => n + ((set && set.data) || []).filter((v) => v !== null && v !== undefined && !Number.isNaN(v)).length,
        0,
      );
      if (points === 0) empty.push({ target: describe(canvas), why: "a chart with no data point" });
      continue;
    }
    let context = null;
    try {
      context = canvas.getContext("2d");
    } catch (error) {
      context = null;
    }
    if (!context || !canvas.width || !canvas.height) continue;
    let pixels;
    try {
      pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
    } catch (error) {
      continue;
    }
    const step = Math.max(4, 4 * Math.floor(pixels.length / 4 / 20000));
    let painted = false;
    for (let i = 0; i + 3 < pixels.length && !painted; i += step) {
      if (pixels[i + 3] !== 0 && (pixels[i] !== pixels[0] || pixels[i + 1] !== pixels[1] || pixels[i + 2] !== pixels[2] || pixels[i + 3] !== pixels[3])) painted = true;
    }
    if (!painted) empty.push({ target: describe(canvas), why: "a canvas with nothing drawn" });
  }
  const MARKS = "path, rect, circle, ellipse, line, polyline, polygon";
  for (const svg of document.querySelectorAll("svg")) {
    if (svg.parentElement && svg.parentElement.closest("svg")) continue;
    const box = svg.getBoundingClientRect();
    if (box.width < 100 || box.height < 60 || !shown(svg)) continue;
    const marks = Array.from(svg.querySelectorAll(MARKS)).filter((mark) => {
      try {
        const b = mark.getBBox();
        return b.width > 0 || b.height > 0;
      } catch (error) {
        return false;
      }
    });
    if (marks.length === 0) empty.push({ target: describe(svg), why: "a drawing with no mark" });
  }

  // Text: each element that holds text of its own, with its colour and the colours under it.
  const texts = [];
  const seen = new Set();
  if (body) {
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node && texts.length < MAX_TEXTS; node = walker.nextNode()) {
      const text = node.nodeValue.trim();
      const el = node.parentElement;
      if (!text || !el || seen.has(el) || SKIPPED.has(el.tagName) || el.closest("svg")) continue;
      seen.add(el);
      if (!shown(el)) continue;
      const style = getComputedStyle(el);
      const backgrounds = [];
      let overImage = false;
      for (let at = el; at && at.nodeType === 1; at = at.parentElement) {
        const own = getComputedStyle(at);
        if (own.backgroundImage && own.backgroundImage !== "none") {
          overImage = true;
          break;
        }
        backgrounds.push(own.backgroundColor);
        const alpha = own.backgroundColor.match(/rgba?\([^)]*?([\d.]+)\)$/);
        if (own.backgroundColor.startsWith("rgb(") || (alpha && parseFloat(alpha[1]) === 1)) break;
      }
      texts.push({
        target: describe(el),
        text: text.slice(0, 60),
        colour: style.color,
        backgrounds,
        size_px: parseFloat(style.fontSize) || 16,
        weight: parseInt(style.fontWeight, 10) || 400,
        over_image: overImage,
      });
    }
  }
  const scheme = getComputedStyle(root).colorScheme || "normal";
  return { width, scrollWidth, widest, empty, texts, scheme };
})()
