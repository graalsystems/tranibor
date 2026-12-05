// SPDX-License-Identifier: Apache-2.0
/**
 * S63-91b: an open popover stays on the screen. The effort chip sits after the Research switch in the composer,
 * about 153 px along a 390 px phone; its 288 px menu opened at the chip's start ran to 441 px, cut its plain-word
 * hints and let the page scroll sideways. jsdom has no layout: the menu's box is given, the shift is read back.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EffortChip } from "@/components/ask/effort-chip";
import { shiftIntoView, sideWithRoom } from "@/components/popover";

describe("shiftIntoView", () => {
  it("leaves a popover that fits where it is", () => {
    expect(shiftIntoView(20, 308, 390)).toBe(0);
  });

  it("moves a popover past the right edge back inside, 8 px from it", () => {
    expect(shiftIntoView(153, 441, 390)).toBe(-59);
    expect(shiftIntoView(153, 441, 360)).toBe(-89);
  });

  it("never pushes it past the left edge", () => {
    expect(shiftIntoView(-30, 258, 390)).toBe(38);
    // wider than the room: its start stays on the screen, the cap on its width does the rest
    expect(shiftIntoView(100, 500, 300)).toBe(-92);
  });
});

describe("the effort chip's levels on a phone", () => {
  const width = window.innerWidth;
  beforeEach(() => {
    window.innerWidth = 390;
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const box = this.getAttribute("role") === "dialog" ? { left: 153, right: 441 } : { left: 0, right: 0 };
      return { ...box, top: 0, bottom: 0, width: box.right - box.left, height: 0, x: box.left, y: 0, toJSON: () => ({}) } as DOMRect;
    });
  });
  afterEach(() => {
    window.innerWidth = width;
    vi.restoreAllMocks();
  });

  it("open inside the screen and never wider than it", () => {
    render(<EffortChip value={null} onChange={() => undefined} />);
    fireEvent.click(screen.getByTestId("effort-chip"));
    const levels = screen.getByRole("dialog");
    expect(levels.style.transform).toBe("translateX(-59px)");
    expect(levels).toHaveClass("max-w-[calc(100vw-1rem)]");
  });

  it("are placed again when the screen turns narrower", () => {
    render(<EffortChip value={null} onChange={() => undefined} />);
    fireEvent.click(screen.getByTestId("effort-chip"));
    window.innerWidth = 360;
    fireEvent(window, new Event("resize"));
    expect(screen.getByRole("dialog").style.transform).toBe("translateX(-89px)");
  });
});

describe("sideWithRoom (S63-92)", () => {
  it("keeps the side asked for when the popover fits there", () => {
    expect(sideWithRoom("above", 300, { above: 400, below: 100 })).toBe("above");
    expect(sideWithRoom("below", 300, { above: 600, below: 320 })).toBe("below");
  });

  it("opens downwards from the home's box, in the middle of the page, when the room above is short", () => {
    // 1440x900: the box's model chip about 330 px under the top bar, a 390 px menu.
    expect(sideWithRoom("above", 390, { above: 330, below: 470 })).toBe("below");
  });

  it("stays on the side asked for when neither fits but it has more room there", () => {
    expect(sideWithRoom("above", 500, { above: 300, below: 200 })).toBe("above");
    expect(sideWithRoom("below", 500, { above: 300, below: 200 })).toBe("above");
  });
});
