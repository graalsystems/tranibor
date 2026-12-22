// SPDX-License-Identifier: Apache-2.0
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Popover } from "@/components/popover";
import {
  keepsSidePanel,
  SIDE_PANEL_DEFAULT_WIDTH,
  SIDE_PANEL_MAX_WIDTH,
  SIDE_PANEL_MIN_WIDTH,
  SIDE_PANEL_WIDTH_KEY,
  SidePanel,
} from "@/components/side-panel";
import { TOAST_DURATION_MS, ToastProvider, useToast } from "@/components/toast";
import { Drawer } from "@/components/ui";

afterEach(() => {
  window.localStorage.removeItem(SIDE_PANEL_WIDTH_KEY);
  vi.useRealTimers();
  // A test that mocks the browser's language must not leave it French for the next one, even when it fails.
  vi.restoreAllMocks();
});

const css = () => readFileSync(resolve(import.meta.dirname, "../src/app/globals.css"), "utf8");

/** A page with content, a control that opens the panel, and things the panel opens (a popover, a toast). */
function Page({ clicked, takeFocus }: { clicked?: () => void; takeFocus?: boolean }) {
  const [open, setOpen] = useState(false);
  const { toast } = useToast();
  return (
    <div>
      <main data-testid="content" className="flex-1">
        <table style={{ width: "100%" }}>
          <tbody>
            <tr>
              <td>
                <button type="button" {...keepsSidePanel} onClick={() => setOpen(true)}>
                  open preview
                </button>
              </td>
              <td>
                <button type="button" onClick={() => setOpen(true)}>
                  plain opener
                </button>
              </td>
              <td>
                <button type="button" onClick={clicked}>
                  page action
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </main>
      <SidePanel open={open} onClose={() => setOpen(false)} title="Preview of Plan" takeFocus={takeFocus}>
        <input aria-label="question" />
        <Popover label="Versions" trigger={<button type="button">versions</button>}>
          <button type="button">version 2</button>
        </Popover>
        <button type="button" onClick={() => toast({ message: "Link copied" })}>
          share
        </button>
      </SidePanel>
    </div>
  );
}

function renderPage(props: { clicked?: () => void; takeFocus?: boolean } = {}) {
  return render(
    <ToastProvider>
      <Page {...props} />
    </ToastProvider>,
  );
}

const panel = () => screen.queryByRole("dialog", { name: "Preview of Plan" });

describe("SidePanel (S91-36: over the page, closed by a press elsewhere)", () => {
  it("is a labelled non-modal dialog that lies over the page: the content keeps its classes, style and place", () => {
    renderPage();
    const content = screen.getByTestId("content");
    const before = { className: content.className, style: content.getAttribute("style"), root: document.documentElement.getAttribute("style") };
    fireEvent.click(screen.getByText("open preview"));
    const opened = panel()!;
    expect(opened).toBeInTheDocument();
    expect(opened).not.toHaveAttribute("aria-modal");
    // Named by its heading, not by a hidden label.
    expect(opened.getAttribute("aria-labelledby")).toBe(screen.getByRole("heading", { name: "Preview of Plan" }).id);
    // Fixed to the right edge under the 48 px top bar, drawn over the page from the body, never inside the content.
    expect(opened.className).toMatch(/\bfixed\b/);
    expect(opened.className).toMatch(/\btop-12\b/);
    expect(opened.className).toMatch(/\bright-0\b/);
    expect(opened.className).toMatch(/\bw-full\b/);
    expect(opened.parentElement).toBe(document.body);
    expect(content).not.toContainElement(opened);
    // Nothing tells the page to make room: no class, no style, no variable on <html>.
    expect(content.className).toBe(before.className);
    expect(content.getAttribute("style")).toBe(before.style);
    expect(document.documentElement.getAttribute("style")).toBe(before.root);
    expect(css()).not.toMatch(/tranibor-pad-for-panel|--tranibor-side-panel-width/);
  });

  it("closes on a press outside, and the focus stays where the person pressed", () => {
    const clicked = vi.fn();
    renderPage({ clicked });
    const opener = screen.getByText("plain opener");
    opener.focus();
    fireEvent.click(opener);
    expect(panel()).toContainElement(document.activeElement as HTMLElement);
    const action = screen.getByText("page action");
    fireEvent.pointerDown(action);
    expect(panel()).toBeNull();
    expect(opener).not.toHaveFocus();
    // Non-modal: the press goes on to the page.
    fireEvent.click(action);
    expect(clicked).toHaveBeenCalledTimes(1);
  });

  it("stays open on a press inside, inside a popover it portaled, on a toast it raised and on its own opener", () => {
    renderPage();
    fireEvent.click(screen.getByText("open preview"));
    fireEvent.pointerDown(screen.getByLabelText("question"));
    expect(panel()).toBeInTheDocument();

    fireEvent.click(screen.getByText("versions"));
    const popover = screen.getByRole("dialog", { name: "Versions" });
    // The popover is drawn on the body, outside the panel's box; the React tree still holds it in the panel.
    expect(panel()).not.toContainElement(popover);
    fireEvent.pointerDown(screen.getByText("version 2"));
    expect(panel()).toBeInTheDocument();

    fireEvent.click(screen.getByText("share"));
    fireEvent.pointerDown(screen.getByText("Link copied"));
    expect(panel()).toBeInTheDocument();

    // The control that opens or switches the panel is marked: it does its own work, the panel stays.
    fireEvent.pointerDown(screen.getByText("open preview"));
    expect(panel()).toBeInTheDocument();

    // A secondary button (a context menu) is not a dismissal.
    fireEvent.pointerDown(screen.getByText("page action"), { button: 2 });
    expect(panel()).toBeInTheDocument();
    fireEvent.pointerDown(screen.getByText("page action"));
    expect(panel()).toBeNull();
  });

  it("holding unsaved input, stays on a press outside, says how to close, and keeps the focus; Close still closes", () => {
    renderPage();
    fireEvent.click(screen.getByText("open preview"));
    const field = screen.getByLabelText("question");
    field.focus();
    fireEvent.input(field, { target: { value: "draft" } });
    const press = fireEvent.pointerDown(screen.getByText("page action"));
    expect(press).toBe(false);
    expect(panel()).toBeInTheDocument();
    expect(field).toHaveFocus();
    expect(within(panel()!).getByTestId("side-panel-unsaved")).toHaveTextContent("Unsaved changes: close with Close or Escape to discard them.");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(panel()).toBeNull();
    // Opened again, it starts clean.
    fireEvent.click(screen.getByText("open preview"));
    fireEvent.pointerDown(screen.getByText("page action"));
    expect(panel()).toBeNull();
  });

  it("closes on Escape and on its Close button, and gives the focus back to the opener", () => {
    renderPage();
    const opener = screen.getByText("plain opener");
    opener.focus();
    fireEvent.click(opener);
    expect(panel()).toContainElement(document.activeElement as HTMLElement);
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(panel()).toBeNull();
    expect(opener).toHaveFocus();

    fireEvent.click(opener);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(panel()).toBeNull();
    expect(opener).toHaveFocus();
  });

  it("opened by the page itself, it leaves the focus where the person types", () => {
    renderPage({ takeFocus: false });
    const action = screen.getByText("page action");
    action.focus();
    fireEvent.click(screen.getByText("open preview"));
    expect(panel()).toBeInTheDocument();
    expect(action).toHaveFocus();
  });

  it("resizes from the keyboard, clamps, and keeps the width", () => {
    const { unmount } = renderPage();
    fireEvent.click(screen.getByText("open preview"));
    const handle = screen.getByRole("separator", { name: "Resize panel" });
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_DEFAULT_WIDTH));
    expect(panel()!.style.getPropertyValue("--side-panel-width")).toBe("420px");
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle).toHaveAttribute("aria-valuenow", "436");
    fireEvent.keyDown(handle, { key: "ArrowRight", shiftKey: true });
    expect(handle).toHaveAttribute("aria-valuenow", "372");
    expect(window.localStorage.getItem(SIDE_PANEL_WIDTH_KEY)).toBe("372");
    expect(panel()!.style.getPropertyValue("--side-panel-width")).toBe("372px");
    fireEvent.keyDown(handle, { key: "Home" });
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MIN_WIDTH));
    fireEvent.keyDown(handle, { key: "End" });
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(handle).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MAX_WIDTH));
    fireEvent.keyDown(handle, { key: "Home" });
    unmount();

    // The next visit reads it back.
    renderPage();
    fireEvent.click(screen.getByText("open preview"));
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MIN_WIDTH));
  });

  it("ignores a stored width that is not a number and clamps one out of range", () => {
    window.localStorage.setItem(SIDE_PANEL_WIDTH_KEY, "wide");
    const first = renderPage();
    fireEvent.click(screen.getByText("open preview"));
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "420");
    first.unmount();
    window.localStorage.setItem(SIDE_PANEL_WIDTH_KEY, "5000");
    renderPage();
    fireEvent.click(screen.getByText("open preview"));
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", String(SIDE_PANEL_MAX_WIDTH));
  });

  it("does not hang past a phone's edge while it opens: it fades in below 640 px and slides only from there up", () => {
    const sheet = css();
    expect(sheet).toMatch(/\.tranibor-side-panel\s*{\s*animation: tranibor-side-panel-fade /);
    const fade = /@keyframes tranibor-side-panel-fade\s*{([^@]*?)}\s*}/.exec(sheet)![1];
    expect(fade).not.toMatch(/transform/);
    expect(sheet).toMatch(/@media \(min-width: 640px\)\s*{\s*\.tranibor-side-panel\s*{\s*animation-name: tranibor-side-panel-in;/);
  });

  it("lets Ask's artifact panel stop above the discussion's box from 640 px up", () => {
    expect(css()).toMatch(/@media \(min-width: 640px\)\s*{\s*\.tranibor-side-panel\.ask-over-composer\s*{\s*bottom: var\(--ask-composer-room, 0px\);/);
  });

  it("is not animated under reduced motion", () => {
    expect(css()).toMatch(/prefers-reduced-motion: reduce\)\s*{\s*\.tranibor-side-panel\s*{\s*animation: none/);
  });

  it("closes with its Close button, in French when the browser is French", () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("fr-FR");
    renderPage();
    fireEvent.click(screen.getByText("open preview"));
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));
    expect(panel()).toBeNull();
    vi.restoreAllMocks();
  });
});

describe("SidePanel, modal (the form drawers: Drawer, InstallDrawer)", () => {
  function Form() {
    const [open, setOpen] = useState(false);
    return (
      <div>
        <button type="button" onClick={() => setOpen(true)}>
          new work item
        </button>
        <Drawer open={open} onClose={() => setOpen(false)} title="New work item">
          <input aria-label="Title" />
        </Drawer>
      </div>
    );
  }

  it("is a modal dialog on the same right edge, closed by a press on its backdrop but not inside", () => {
    render(<Form />);
    const opener = screen.getByText("new work item");
    opener.focus();
    fireEvent.click(opener);
    const dialog = screen.getByRole("dialog", { name: "New work item" });
    expect(dialog.tagName).toBe("DIALOG");
    expect(dialog.className).toMatch(/\btop-12\b/);
    expect(dialog.className).toMatch(/\bright-0\b/);
    fireEvent.pointerDown(screen.getByLabelText("Title"));
    expect(screen.getByRole("dialog", { name: "New work item" })).toBeInTheDocument();
    // The panel fills the dialog: a press whose target is the dialog element itself is on the backdrop.
    fireEvent.pointerDown(dialog);
    expect(screen.queryByLabelText("Title")).toBeNull();
    expect(opener).toHaveFocus();
  });

  it("holding unsaved input, ignores a press on its backdrop and says how to close; Escape still closes", () => {
    render(<Form />);
    fireEvent.click(screen.getByText("new work item"));
    const dialog = screen.getByRole("dialog", { name: "New work item" });
    const field = screen.getByLabelText("Title");
    field.focus();
    fireEvent.input(field, { target: { value: "Fix the export" } });
    const press = fireEvent.pointerDown(dialog);
    expect(press).toBe(false);
    expect(screen.getByLabelText("Title")).toHaveValue("Fix the export");
    expect(field).toHaveFocus();
    const hint = within(dialog).getByTestId("side-panel-unsaved");
    expect(hint).toHaveAttribute("aria-live", "polite");
    expect(hint).toHaveTextContent("Unsaved changes: close with Close or Escape to discard them.");
    fireEvent.keyDown(field, { key: "Escape" });
    expect(screen.queryByLabelText("Title")).toBeNull();
    // Opened again, it starts clean: the backdrop closes it, and no hint is left.
    fireEvent.click(screen.getByText("new work item"));
    expect(within(screen.getByRole("dialog", { name: "New work item" })).getByTestId("side-panel-unsaved")).toHaveTextContent("");
    fireEvent.pointerDown(screen.getByRole("dialog", { name: "New work item" }));
    expect(screen.queryByLabelText("Title")).toBeNull();
  });

  it("says it in French when the browser is French", () => {
    vi.spyOn(window.navigator, "language", "get").mockReturnValue("fr-FR");
    render(<Form />);
    fireEvent.click(screen.getByText("new work item"));
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "x" } });
    fireEvent.pointerDown(screen.getByRole("dialog", { name: "New work item" }));
    expect(screen.getByTestId("side-panel-unsaved")).toHaveTextContent("Modifications non enregistrées : fermez avec Fermer ou Échap pour les abandonner."); // lang: fr-ok
    vi.restoreAllMocks();
  });

  it("lets the form say whether it holds unsaved input: `dirty` overrides what was typed", () => {
    function Known({ dirty }: { dirty: boolean }) {
      const [open, setOpen] = useState(true);
      return (
        <SidePanel modal open={open} onClose={() => setOpen(false)} title="Known" dirty={dirty}>
          <input aria-label="Name" />
        </SidePanel>
      );
    }
    // Typed into, but saved: the backdrop closes it.
    const saved = render(<Known dirty={false} />);
    fireEvent.input(screen.getByLabelText("Name"), { target: { value: "a" } });
    fireEvent.pointerDown(screen.getByRole("dialog", { name: "Known" }));
    expect(screen.queryByLabelText("Name")).toBeNull();
    saved.unmount();
    // Nothing typed here, but the form knows it holds changes: the backdrop does not close it.
    render(<Known dirty />);
    fireEvent.pointerDown(screen.getByRole("dialog", { name: "Known" }));
    expect(screen.getByLabelText("Name")).toBeInTheDocument();
    expect(screen.getByTestId("side-panel-unsaved")).toHaveTextContent("Unsaved changes");
  });

  it("closed, keeps the browser's display: none (no display class), so it covers nothing", () => {
    render(<Form />);
    const closed = document.querySelector("dialog")!;
    expect(closed).not.toHaveAttribute("open");
    expect(closed.className).not.toMatch(/(^|\s)(flex|block|grid|inline-flex)(\s|$)/);
  });

  it("closes on Escape", () => {
    render(<Form />);
    fireEvent.click(screen.getByText("new work item"));
    fireEvent.keyDown(screen.getByLabelText("Title"), { key: "Escape" });
    expect(screen.queryByLabelText("Title")).toBeNull();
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
      <SidePanel open onClose={() => {}} title="Ask">
        <Host />
      </SidePanel>,
    );
    const onClose = vi.fn();
    render(
      <SidePanel open onClose={onClose} title="Other">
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
