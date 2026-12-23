// SPDX-License-Identifier: Apache-2.0
/**
 * S63-91b: an open popover stays on the screen. The effort chip sits after the Research switch in the composer,
 * about 153 px along a 390 px phone; its 288 px menu opened at the chip's start ran to 441 px, cut its plain-word
 * hints and let the page scroll sideways. jsdom has no layout: the boxes are given, the fixed `left` is read back.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "" }) }));
import { ModeChip } from "@/components/ask/mode-chip";
import { shiftIntoView } from "@/components/popover";

// The mode's chip needs the query client and the session it reads the policy's mode from.
function chip() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ModeChip models={undefined} model={null} effort={null} onChange={() => undefined} />
    </QueryClientProvider>,
  );
}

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
      // the trigger's span starts 153 px along; the menu is 288 px wide
      const box = this.getAttribute("role") === "dialog" ? { left: 0, right: 288 } : { left: 153, right: 153 };
      return { ...box, top: 0, bottom: 0, width: box.right - box.left, height: 0, x: box.left, y: 0, toJSON: () => ({}) } as DOMRect;
    });
  });
  afterEach(() => {
    window.innerWidth = width;
    vi.restoreAllMocks();
  });

  it("open inside the screen and never wider than it", () => {
    chip();
    fireEvent.click(screen.getByTestId("mode-chip"));
    const levels = screen.getByRole("dialog");
    expect(levels.style.left).toBe("94px");
    expect(levels).toHaveClass("max-w-[calc(100vw-1rem)]");
  });

  it("are placed again when the screen turns narrower", () => {
    chip();
    fireEvent.click(screen.getByTestId("mode-chip"));
    window.innerWidth = 360;
    fireEvent(window, new Event("resize"));
    expect(screen.getByRole("dialog").style.left).toBe("64px");
  });
});
