// SPDX-License-Identifier: Apache-2.0
// S61-20: a pptx is played slide by slide, full screen and in presenter mode.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import OfficeView from "@/components/office-view";
import { formatElapsed, SlidePlayer, THUMBNAIL_WINDOW } from "@/components/slide-player";
import type { Presentation } from "@/lib/office/pptx";

const deckFile = () => {
  const data = readFileSync(join(__dirname, "fixtures/office/deck.pptx"));
  return new Blob([data.buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer]);
};

beforeAll(() => {
  URL.createObjectURL = vi.fn(() => "blob:picture");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

/** The fixture's four slides: "Quarterly business review", "What changed", "Numbers", "MAIN TOPIC". */
async function played() {
  render(<OfficeView type="pptx" blob={deckFile()} fallback={null} />);
  const player = await screen.findByTestId("office-pptx");
  return player;
}

const counter = () => screen.getByTestId("office-counter");
const stage = () => screen.getByTestId("office-slide");

function deckOf(count: number): Presentation {
  return {
    kind: "pptx",
    width: 12_192_000,
    height: 6_858_000,
    urls: [],
    truncated: false,
    slides: Array.from({ length: count }, (_, at) => ({
      notes: [],
      shapes: [
        {
          x: 0,
          y: 0,
          width: 1_000_000,
          height: 1_000_000,
          paragraphs: [{ level: 0, lineHeight: 1.2, runs: [{ text: `Body ${at + 1}`, sizePt: 18 }] }],
        },
      ],
    })),
  };
}

describe("the inline player", () => {
  it("shows one slide and moves with the previous and next buttons", async () => {
    await played();
    expect(counter()).toHaveTextContent("1 / 4");
    expect(counter()).toHaveAccessibleName("Slide 1 of 4");
    expect(stage()).toHaveTextContent("Quarterly business review");
    const previous = screen.getByRole("button", { name: "Previous slide" });
    expect(previous).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(previous);
    expect(counter()).toHaveTextContent("1 / 4");

    fireEvent.click(screen.getByRole("button", { name: "Next slide" }));
    expect(counter()).toHaveTextContent("2 / 4");
    expect(stage()).toHaveTextContent("What changed");
    expect(stage()).not.toHaveTextContent("Quarterly business review");
    fireEvent.click(screen.getByRole("button", { name: "Previous slide" }));
    expect(counter()).toHaveTextContent("1 / 4");
  });

  it("moves with the keys of a slide show when it has the focus", async () => {
    const player = await played();
    expect(player).toHaveAttribute("tabindex", "0");
    const press = (key: string, shiftKey = false) => fireEvent.keyDown(player, { key, shiftKey });
    press("ArrowRight");
    expect(counter()).toHaveTextContent("2 / 4");
    press("PageDown");
    expect(counter()).toHaveTextContent("3 / 4");
    press("ArrowLeft");
    expect(counter()).toHaveTextContent("2 / 4");
    press("PageUp");
    expect(counter()).toHaveTextContent("1 / 4");
    press(" ");
    expect(counter()).toHaveTextContent("2 / 4");
    press(" ", true);
    expect(counter()).toHaveTextContent("1 / 4");
    press("End");
    expect(counter()).toHaveTextContent("4 / 4");
    expect(stage()).toHaveTextContent("MAIN TOPIC");
    press("ArrowRight");
    expect(counter(), "the last slide stays the last").toHaveTextContent("4 / 4");
    press("Home");
    expect(counter()).toHaveTextContent("1 / 4");
  });

  it("does not move twice when Space presses a focused button", async () => {
    await played();
    fireEvent.keyDown(screen.getByRole("button", { name: "Next slide" }), { key: " " });
    expect(counter()).toHaveTextContent("1 / 4");
  });

  it("goes to the slide whose thumbnail is clicked, and marks it", async () => {
    await played();
    const strip = screen.getByRole("list", { name: "Slides" });
    const thumbnails = within(strip).getAllByRole("button");
    expect(thumbnails).toHaveLength(4);
    expect(thumbnails[0]).toHaveAttribute("aria-current", "true");
    fireEvent.click(within(strip).getByRole("button", { name: "Slide 3 of 4" }));
    expect(counter()).toHaveTextContent("3 / 4");
    expect(stage()).toHaveTextContent("Numbers");
    expect(thumbnails.map((item) => item.getAttribute("aria-current"))).toEqual([null, null, "true", null]);
  });

  it("draws only the thumbnails near the current slide of a long deck", () => {
    render(<SlidePlayer deck={deckOf(60)} />);
    expect(screen.getAllByTestId("office-thumbnail")).toHaveLength(60);
    const drawn = () => screen.getAllByTestId("office-thumbnail-slide");
    expect(drawn()).toHaveLength(THUMBNAIL_WINDOW + 1);
    fireEvent.keyDown(screen.getByTestId("office-pptx"), { key: "End" });
    expect(counter()).toHaveTextContent("60 / 60");
    expect(drawn()).toHaveLength(THUMBNAIL_WINDOW + 1);
    expect(within(screen.getByRole("button", { name: "Slide 60 of 60" })).getByText("Body 60")).toBeInTheDocument();
    expect(within(screen.getByRole("button", { name: "Slide 1 of 60" })).queryByText("Body 1")).toBeNull();
  });

  it("says a deck without slides is empty", () => {
    render(<SlidePlayer deck={deckOf(0)} />);
    expect(screen.getByText("This presentation has no slide.")).toBeInTheDocument();
  });
});

describe("the full-screen show", () => {
  it("asks the browser for full screen, moves on a click and the keys, and leaves on Escape", async () => {
    const request = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(HTMLElement.prototype, "requestFullscreen", { configurable: true, value: request });
    try {
      await played();
      fireEvent.keyDown(screen.getByTestId("office-pptx"), { key: "ArrowRight" });
      fireEvent.click(screen.getByRole("button", { name: "Present full screen from this slide" }));
      const show = screen.getByRole("dialog", { name: "Slide show" });
      expect(request).toHaveBeenCalledTimes(1);
      expect(request.mock.contexts[0]).toBe(show);
      expect(show).toHaveClass("bg-black");
      expect(within(show).getByText("What changed")).toBeInTheDocument();
      expect(screen.getByTestId("office-show-counter")).toHaveTextContent("2 / 4");

      fireEvent.click(show);
      expect(screen.getByTestId("office-show-counter")).toHaveTextContent("3 / 4");
      fireEvent.keyDown(show, { key: "ArrowLeft" });
      expect(screen.getByTestId("office-show-counter")).toHaveTextContent("2 / 4");
      fireEvent.keyDown(show, { key: "End" });
      expect(screen.getByTestId("office-show-counter")).toHaveTextContent("4 / 4");

      fireEvent.keyDown(show, { key: "Escape" });
      expect(screen.queryByRole("dialog", { name: "Slide show" })).toBeNull();
      expect(counter(), "the player stays where the show ended").toHaveTextContent("4 / 4");
    } finally {
      delete (HTMLElement.prototype as Partial<HTMLElement>).requestFullscreen;
    }
  });

  it("ends when the browser leaves full screen", async () => {
    let current: Element | null = null;
    Object.defineProperty(HTMLElement.prototype, "requestFullscreen", {
      configurable: true,
      value: vi.fn().mockResolvedValue(undefined),
    });
    Object.defineProperty(document, "fullscreenElement", { configurable: true, get: () => current });
    try {
      await played();
      fireEvent.click(screen.getByRole("button", { name: "Present full screen from this slide" }));
      const show = screen.getByRole("dialog", { name: "Slide show" });
      current = show;
      fireEvent(document, new Event("fullscreenchange"));
      expect(screen.getByRole("dialog", { name: "Slide show" })).toBeInTheDocument();
      current = null;
      fireEvent(document, new Event("fullscreenchange"));
      expect(screen.queryByRole("dialog", { name: "Slide show" })).toBeNull();
    } finally {
      Reflect.deleteProperty(document, "fullscreenElement");
      delete (HTMLElement.prototype as Partial<HTMLElement>).requestFullscreen;
    }
  });
});

describe("the presenter view", () => {
  async function presenter() {
    await played();
    fireEvent.click(screen.getByRole("button", { name: "Presenter view" }));
    return screen.getByRole("dialog", { name: "Presenter view" });
  }
  const current = () => screen.getByRole("region", { name: "Current slide" });
  const upNext = () => screen.getByRole("region", { name: "Next" });
  const notes = () => screen.getByRole("region", { name: "Speaker notes" });

  it("shows the current slide, the next one and the current slide's notes", async () => {
    const view = await presenter();
    expect(within(current()).getByText("Quarterly business review")).toBeInTheDocument();
    expect(within(upNext()).getByText("What changed")).toBeInTheDocument();
    expect(notes()).toHaveTextContent("Welcome everyone");
    expect(notes()).toHaveTextContent("Introduce the agenda");

    fireEvent.click(within(view).getByRole("button", { name: "Next slide" }));
    expect(within(current()).getByText("What changed")).toBeInTheDocument();
    expect(within(upNext()).getByText("Numbers")).toBeInTheDocument();
    expect(notes()).toHaveTextContent("Stress the revenue line");
    expect(notes()).not.toHaveTextContent("Welcome everyone");

    fireEvent.keyDown(view, { key: "ArrowRight" });
    expect(notes()).toHaveTextContent("No notes for this slide");
    fireEvent.keyDown(view, { key: "End" });
    expect(within(current()).getByText("MAIN TOPIC")).toBeInTheDocument();
    expect(upNext()).toHaveTextContent("End of the presentation");
    fireEvent.click(within(view).getByRole("button", { name: "Previous slide" }));
    expect(within(current()).getByText("Numbers")).toBeInTheDocument();

    fireEvent.keyDown(view, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Presenter view" })).toBeNull();
    expect(counter(), "the player follows where the presenter left it").toHaveTextContent("3 / 4");
  });

  it("counts the elapsed time and resets it", async () => {
    await played();
    vi.useFakeTimers();
    fireEvent.click(screen.getByRole("button", { name: "Presenter view" }));
    const timer = screen.getByRole("timer", { name: "Elapsed time" });
    expect(timer).toHaveTextContent("00:00");
    act(() => vi.advanceTimersByTime(65_000));
    expect(timer).toHaveTextContent("01:05");
    fireEvent.click(screen.getByRole("button", { name: "Reset the timer" }));
    expect(timer).toHaveTextContent("00:00");
    act(() => vi.advanceTimersByTime(3_000));
    expect(timer).toHaveTextContent("00:03");
  });

  it("opens the audience window with the current slide alone, in step, and closes it on leaving", async () => {
    const page = document.implementation.createHTMLDocument("audience");
    const audience = {
      document: page,
      closed: false,
      focus: vi.fn(),
      close: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    };
    // The window is another document: its elements are not this document's, so its text is read.
    const audienceText = () => page.body.textContent ?? "";
    const open = vi.spyOn(window, "open").mockReturnValue(audience as unknown as Window);
    const view = await presenter();
    fireEvent.click(within(view).getByRole("button", { name: "Open the audience window" }));
    expect(open).toHaveBeenCalledTimes(1);
    expect(page.title).toBe("Slide show: audience");
    expect(audienceText()).toContain("Quarterly business review");
    expect(audienceText()).not.toContain("Welcome everyone");

    fireEvent.click(within(view).getByRole("button", { name: "Next slide" }));
    expect(audienceText()).toContain("What changed");
    // A click or a key in the audience window moves the show too.
    // That document has no window of its own here: its events are dispatched by hand.
    act(() => void page.body.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(audienceText()).toContain("Numbers");
    act(() => void page.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true })));
    expect(audienceText()).toContain("What changed");

    fireEvent.click(within(view).getByRole("button", { name: "Leave the presenter view (Escape)" }));
    expect(audience.close).toHaveBeenCalled();
  });

  it("says so when the browser blocks the audience window", async () => {
    vi.spyOn(window, "open").mockReturnValue(null);
    const view = await presenter();
    fireEvent.click(within(view).getByRole("button", { name: "Open the audience window" }));
    expect(within(view).getByRole("alert")).toHaveTextContent("The browser blocked the window");
  });
});

describe("the elapsed time", () => {
  it("reads as minutes and seconds, with the hours past the hour", () => {
    expect(formatElapsed(0)).toBe("00:00");
    expect(formatElapsed(65)).toBe("01:05");
    expect(formatElapsed(3_725)).toBe("1:02:05");
  });
});
