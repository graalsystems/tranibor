// SPDX-License-Identifier: Apache-2.0
import { act, fireEvent, render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Popover } from "@/components/popover";
import {
  SIDE_PANEL_DEFAULT_WIDTH,
  SIDE_PANEL_MAX_WIDTH,
  SIDE_PANEL_MIN_WIDTH,
  SIDE_PANEL_WIDTH_KEY,
  SIDE_PANEL_WIDTH_VAR,
  SidePanel,
} from "@/components/side-panel";
import { TOAST_DURATION_MS, ToastProvider, useToast } from "@/components/toast";

afterEach(() => {
  window.localStorage.removeItem(SIDE_PANEL_WIDTH_KEY);
  document.documentElement.style.removeProperty(SIDE_PANEL_WIDTH_VAR);
  vi.useRealTimers();
});

function Page({ clicked }: { clicked: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" onClick={() => setOpen(true)}>
        open ask
      </button>
      <button type="button" onClick={clicked}>
        page action
      </button>
      <SidePanel open={open} onClose={() => setOpen(false)} label="Ask">
        <input aria-label="question" />
      </SidePanel>
    </div>
  );
}

describe("SidePanel", () => {
  it("is a labelled, non-modal complementary landmark at 420 px", () => {
    render(<Page clicked={() => {}} />);
    expect(screen.queryByRole("complementary")).toBeNull();
    fireEvent.click(screen.getByText("open ask"));
    const panel = screen.getByRole("complementary", { name: "Ask" });
    expect(panel).toHaveStyle({ width: `${SIDE_PANEL_DEFAULT_WIDTH}px` });
    expect(panel).not.toHaveAttribute("aria-modal");
    expect(document.documentElement.style.getPropertyValue(SIDE_PANEL_WIDTH_VAR)).toBe("420px");
  });

  it("moves the focus in, keeps the page behind clickable, closes on Escape and gives the focus back", () => {
    const clicked = vi.fn();
    render(<Page clicked={clicked} />);
    const opener = screen.getByText("open ask");
    opener.focus();
    fireEvent.click(opener);
    expect(screen.getByRole("complementary")).toContainElement(document.activeElement as HTMLElement);

    // No trap: the page behind is not inert and takes the focus and the click.
    const action = screen.getByText("page action");
    expect(action.closest("[inert]")).toBeNull();
    action.focus();
    expect(document.activeElement).toBe(action);
    fireEvent.click(action);
    expect(clicked).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("complementary")).toBeNull();
    expect(document.activeElement).toBe(opener);
    expect(document.documentElement.style.getPropertyValue(SIDE_PANEL_WIDTH_VAR)).toBe("");
  });

  it("resizes from the keyboard, clamps, and keeps the width", () => {
    const { unmount } = render(<Page clicked={() => {}} />);
    fireEvent.click(screen.getByText("open ask"));
    const handle = screen.getByRole("separator", { name: "Resize panel" });
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle).toHaveAttribute("aria-valuenow", "436");
    fireEvent.keyDown(handle, { key: "ArrowRight", shiftKey: true });
    expect(handle).toHaveAttribute("aria-valuenow", "372");
    expect(window.localStorage.getItem(SIDE_PANEL_WIDTH_KEY)).toBe("372");
    expect(document.documentElement.style.getPropertyValue(SIDE_PANEL_WIDTH_VAR)).toBe("372px");
    fireEvent.keyDown(handle, { key: "Home" });
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MIN_WIDTH));
    fireEvent.keyDown(handle, { key: "End" });
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MAX_WIDTH));
    fireEvent.keyDown(handle, { key: "Home" });
    unmount();

    // The next visit reads it back.
    render(<Page clicked={() => {}} />);
    fireEvent.click(screen.getByText("open ask"));
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MIN_WIDTH));
  });

  it("ignores a stored width that is not a number and clamps one out of range", () => {
    window.localStorage.setItem(SIDE_PANEL_WIDTH_KEY, "wide");
    const first = render(<Page clicked={() => {}} />);
    fireEvent.click(screen.getByText("open ask"));
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "420");
    first.unmount();
    window.localStorage.setItem(SIDE_PANEL_WIDTH_KEY, "5000");
    render(<Page clicked={() => {}} />);
    fireEvent.click(screen.getByText("open ask"));
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MAX_WIDTH));
  });

  it("is not animated under reduced motion", () => {
    const css = readFileSync(resolve(import.meta.dirname, "../src/app/globals.css"), "utf8");
    expect(css).toMatch(/prefers-reduced-motion: reduce\)\s*{\s*\.tranibor-side-panel\s*{\s*animation: none/);
  });

  it("closes with its Close button, in French when the browser is French", () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("fr-FR");
    render(<Page clicked={() => {}} />);
    fireEvent.click(screen.getByText("open ask"));
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));
    expect(screen.queryByRole("complementary")).toBeNull();
    vi.restoreAllMocks();
  });
});

describe("Popover", () => {
  function Host() {
    return (
      <div>
        <Popover label="Details" trigger={<button type="button">more</button>}>
          <button type="button">inside</button>
        </Popover>
        <button type="button">outside</button>
      </div>
    );
  }

  it("wires aria-expanded and aria-controls and toggles on click", () => {
    render(<Host />);
    const trigger = screen.getByText("more");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    const content = screen.getByRole("dialog", { name: "Details" });
    expect(trigger.getAttribute("aria-controls")).toBe(content.id);
    expect(content).toHaveFocus();
    fireEvent.click(trigger);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("closes on Escape and returns the focus to the trigger", () => {
    render(<Host />);
    const trigger = screen.getByText("more");
    fireEvent.click(trigger);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(trigger).toHaveFocus();
  });

  it("closes on a click outside but not inside", () => {
    render(<Host />);
    fireEvent.click(screen.getByText("more"));
    fireEvent.mouseDown(screen.getByText("inside"));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByText("outside"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("claims Escape: a side panel around it stays open", () => {
    render(
      <SidePanel open onClose={() => {}} label="Ask">
        <Host />
      </SidePanel>,
    );
    const onClose = vi.fn();
    render(
      <SidePanel open onClose={onClose} label="Other">
        <Host />
      </SidePanel>,
    );
    fireEvent.click(screen.getAllByText("more")[1]!);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("Toast", () => {
  function Host({ onAction }: { onAction?: () => void }) {
    const { toast } = useToast();
    return (
      <button
        type="button"
        onClick={() => toast({ message: "Saved", action: onAction ? { label: "Undo", onAction } : undefined })}
      >
        fire
      </button>
    );
  }

  it("announces in a polite live region that exists before the toast", () => {
    render(
      <ToastProvider>
        <Host />
      </ToastProvider>,
    );
    const region = screen.getByRole("status");
    expect(region).toHaveAttribute("aria-live", "polite");
    fireEvent.click(screen.getByText("fire"));
    expect(region).toContainElement(screen.getByText("Saved"));
  });

  it("dismisses itself after the delay, but not while hovered or focused", () => {
    vi.useFakeTimers();
    render(
      <ToastProvider>
        <Host />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByText("fire"));
    const toast = screen.getByText("Saved").parentElement as HTMLElement;
    act(() => void vi.advanceTimersByTime(TOAST_DURATION_MS - 100));
    fireEvent.mouseEnter(toast);
    act(() => void vi.advanceTimersByTime(TOAST_DURATION_MS * 3));
    expect(screen.getByText("Saved")).toBeInTheDocument();
    fireEvent.mouseLeave(toast);
    fireEvent.focus(toast);
    act(() => void vi.advanceTimersByTime(TOAST_DURATION_MS * 3));
    expect(screen.getByText("Saved")).toBeInTheDocument();
    fireEvent.blur(toast);
    act(() => void vi.advanceTimersByTime(TOAST_DURATION_MS + 1));
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("runs the action and dismisses; the Dismiss button dismisses", () => {
    const onAction = vi.fn();
    render(
      <ToastProvider>
        <Host onAction={onAction} />
      </ToastProvider>,
    );
    fireEvent.click(screen.getByText("fire"));
    fireEvent.click(screen.getByText("Undo"));
    expect(onAction).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Saved")).toBeNull();
    fireEvent.click(screen.getByText("fire"));
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("refuses to be used outside its provider", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Host />)).toThrow(/ToastProvider/);
  });
});
