// SPDX-License-Identifier: Apache-2.0
import { fireEvent, render, screen } from "@testing-library/react";
import { MoreHorizontal } from "lucide-react";
import { describe, expect, it, vi } from "vitest";
import { Menu, placeMenu } from "@/components/menu";

/**
 * The menu's panel leaves the trigger's box (S63-90): a row's wrapper is its own stacking context and the list
 * scrolls, so a panel drawn inside it was painted under the rows below and cut off at the list's end. The real
 * geometry is proven in a browser (`e2e-assistants/ask-home.spec.ts`); these prove where the panel goes and the
 * arithmetic of its place.
 */
const items = (onSelect = vi.fn()) => [
  { key: "pin", label: "Pin", onSelect },
  { key: "delete", label: "Delete", danger: true, onSelect },
];

describe("the menu's panel", () => {
  it("is drawn in <body>, fixed, not inside the trigger's wrapper", () => {
    render(
      <ul>
        <li data-testid="row">
          <Menu label="More actions" icon={MoreHorizontal} items={items()} />
        </li>
      </ul>,
    );
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    const menu = screen.getByRole("menu");
    expect(screen.getByTestId("row")).not.toContainElement(menu);
    expect(menu.parentElement).toBe(document.body);
    expect(menu).toHaveClass("fixed");
  });

  it("is drawn in the open <dialog> around the trigger, whose top layer holds it", () => {
    render(
      <dialog open aria-label="Drawer">
        <Menu label="More actions" icon={MoreHorizontal} items={items()} />
      </dialog>,
    );
    fireEvent.click(screen.getByRole("button", { name: "More actions" }));
    expect(screen.getByRole("menu").parentElement).toBe(screen.getByRole("dialog", { name: "Drawer" }));
  });

  it("still closes on a click outside, and not on a click inside the panel", () => {
    const onSelect = vi.fn();
    render(
      <div>
        <p>outside</p>
        <Menu label="More actions" icon={MoreHorizontal} items={items(onSelect)} />
      </div>,
    );
    const trigger = screen.getByRole("button", { name: "More actions" });
    fireEvent.click(trigger);
    fireEvent.mouseDown(screen.getByRole("menuitem", { name: "Delete" }));
    expect(screen.getByRole("menu")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete" }));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(trigger).toHaveFocus();
    fireEvent.click(trigger);
    fireEvent.mouseDown(screen.getByText("outside"));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
  });

  it("gives the focus back to the trigger on Tab, so that Tab goes on from there", () => {
    render(<Menu label="More actions" icon={MoreHorizontal} items={items()} />);
    const trigger = screen.getByRole("button", { name: "More actions" });
    fireEvent.click(trigger);
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Tab" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
});

describe("where the panel goes", () => {
  const screenSize = { width: 390, height: 844 };
  const panel = { width: 176, height: 140 };

  it("opens below the trigger, its right edge on the trigger's, when there is room", () => {
    expect(placeMenu({ top: 100, bottom: 144, right: 300 }, panel, screenSize)).toEqual({ top: 148, left: 124 });
  });

  it("opens upwards when the room below is short and there is more above", () => {
    // The last row of the phone drawer: its menu went down to 883 px on an 844 px screen.
    expect(placeMenu({ top: 740, bottom: 784, right: 300 }, panel, screenSize)).toEqual({ top: 596, left: 124 });
  });

  it("never leaves the screen: clamped to its edges when neither side has the room", () => {
    const tall = { width: 400, height: 800 };
    expect(placeMenu({ top: 400, bottom: 444, right: 60 }, tall, screenSize)).toEqual({ top: 36, left: 8 });
  });
});
