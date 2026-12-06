// SPDX-License-Identifier: Apache-2.0
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Popover } from "@/components/popover";

const PANEL = { width: 300, height: 120 };

function rect(left: number, top: number, width: number, height: number): DOMRect {
  return { left, top, width, height, right: left + width, bottom: top + height, x: left, y: top, toJSON: () => ({}) } as DOMRect;
}

/** The trigger is `anchor`; the portaled panel measures PANEL. */
function mockLayout(anchor: DOMRect) {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    return this.getAttribute("role") === "dialog" ? rect(0, 0, PANEL.width, PANEL.height) : anchor;
  });
}

function setViewport(width: number, height: number) {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
  Object.defineProperty(window, "innerHeight", { configurable: true, value: height });
}

function mount() {
  return render(
    <div style={{ overflow: "auto" }} data-testid="scroller">
      <Popover label="Details" trigger={<button type="button">i</button>}>
        <p>inside</p>
      </Popover>
      <p>elsewhere</p>
    </div>,
  );
}

function box() {
  const dialog = screen.getByRole("dialog", { name: "Details" });
  return { dialog, left: parseFloat(dialog.style.left), top: parseFloat(dialog.style.top) };
}

afterEach(() => {
  vi.restoreAllMocks();
  setViewport(1024, 768);
});

describe("Popover placement", () => {
  it("renders in document.body, outside any scroll container, fixed and opaque", () => {
    setViewport(1024, 768);
    mockLayout(rect(100, 100, 20, 20));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    const { dialog, left, top } = box();
    expect(dialog.parentElement).toBe(document.body);
    expect(screen.getByTestId("scroller")).not.toContainElement(dialog);
    expect(dialog.style.position).toBe("fixed");
    expect(dialog).toHaveClass("raised");
    expect(left).toBe(100);
    expect(top).toBe(124);
  });

  it("stays inside the viewport with the trigger at the left edge and at the right edge", () => {
    setViewport(400, 768);
    mockLayout(rect(-30, 100, 20, 20));
    const first = mount();
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    expect(box().left).toBe(8);
    first.unmount();

    mockLayout(rect(380, 100, 20, 20));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    const { left } = box();
    expect(left + PANEL.width).toBeLessThanOrEqual(400 - 8);
    expect(left).toBeGreaterThanOrEqual(8);
  });

  it("opens above the trigger when there is no room below", () => {
    setViewport(1024, 400);
    mockLayout(rect(100, 350, 20, 20));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    expect(box().top).toBe(350 - 4 - PANEL.height);
  });

  it("honours placement=above, and falls back below when there is no room above", () => {
    setViewport(1024, 768);
    mockLayout(rect(100, 400, 20, 20));
    const first = render(
      <Popover label="Details" placement="above" trigger={<button type="button">i</button>}>
        <p>inside</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    expect(box().top).toBe(400 - 4 - PANEL.height);
    first.unmount();
    mockLayout(rect(100, 20, 20, 20));
    render(
      <Popover label="Details" placement="above" trigger={<button type="button">i</button>}>
        <p>inside</p>
      </Popover>,
    );
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    expect(box().top).toBe(44);
  });

  it("opens below rather than over the console's top bar when the room above ends under it (S63-92)", () => {
    // The home's box sits in the middle of the page: above its chip, 176 px of the window, 48 of them the top bar.
    setViewport(1440, 900);
    const bar = document.createElement("header");
    bar.setAttribute("data-top-bar", "");
    document.body.appendChild(bar);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (this.getAttribute("role") === "dialog") return rect(0, 0, PANEL.width, PANEL.height);
      return this.hasAttribute("data-top-bar") ? rect(0, 0, 1440, 48) : rect(100, 150, 20, 20);
    });
    try {
      render(
        <Popover label="Details" placement="above" trigger={<button type="button">i</button>}>
          <p>inside</p>
        </Popover>,
      );
      fireEvent.click(screen.getByRole("button", { name: "i" }));
      // Above, it would start at 150 - 4 - 120 = 26 px: inside the window, but under the 48 px bar.
      expect(box().top).toBe(174);
    } finally {
      bar.remove();
    }
  });

  it("follows the trigger on scroll while open", () => {
    setViewport(1024, 768);
    mockLayout(rect(100, 100, 20, 20));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "i" }));
    mockLayout(rect(100, 60, 20, 20));
    act(() => {
      window.dispatchEvent(new Event("scroll"));
    });
    expect(box().top).toBe(84);
  });

  it("keeps the focus contract: a click inside keeps it open; outside click and Escape close it and return the focus", () => {
    mockLayout(rect(100, 100, 20, 20));
    mount();
    const trigger = screen.getByRole("button", { name: "i" });
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("dialog")).toHaveFocus();

    fireEvent.mouseDown(screen.getByText("inside"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByText("elsewhere"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();

    fireEvent.click(trigger);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});
