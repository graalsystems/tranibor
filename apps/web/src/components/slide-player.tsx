// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  MonitorPlay,
  Presentation as PresentationIcon,
  RotateCcw,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { createPortal, flushSync } from "react-dom";
import { SlideCanvas } from "@/components/slide-canvas";
import { buttonClasses, Empty } from "@/components/ui";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import type { Presentation, Slide } from "@/lib/office/pptx";

/** How many thumbnails on each side of the current slide are drawn before the strip scrolls to them. */
export const THUMBNAIL_WINDOW = 6;

type Step = "previous" | "next" | "first" | "last";

/** The step a key asks for, as in PowerPoint's slide show; `null` for a key the player leaves alone. */
export function stepOf(event: {
  key: string;
  shiftKey?: boolean;
  altKey?: boolean;
  ctrlKey?: boolean;
  metaKey?: boolean;
}): Step | null {
  if (event.altKey || event.ctrlKey || event.metaKey) return null;
  switch (event.key) {
    case "ArrowRight":
    case "PageDown":
      return "next";
    case "ArrowLeft":
    case "PageUp":
      return "previous";
    case " ":
      return event.shiftKey ? "previous" : "next";
    case "Home":
      return "first";
    case "End":
      return "last";
    default:
      return null;
  }
}

function moved(step: Step, current: number, total: number): number {
  const last = Math.max(0, total - 1);
  if (step === "first") return 0;
  if (step === "last") return last;
  return Math.min(last, Math.max(0, current + (step === "next" ? 1 : -1)));
}

/** Space on a focused button presses that button: the player does not also move. */
function pressesAControl(event: KeyboardEvent<HTMLElement>): boolean {
  const target = event.target as HTMLElement;
  return (
    event.key === " " &&
    target !== event.currentTarget &&
    ["BUTTON", "A", "INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)
  );
}

/** Elapsed seconds as `mm:ss`, or `h:mm:ss` past the hour. */
export function formatElapsed(seconds: number): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  return hours > 0
    ? `${hours}:${pad(minutes)}:${pad(rest)}`
    : `${pad(minutes)}:${pad(rest)}`;
}

/** A slide as large as the box allows at the deck's ratio: `limit` is the height it must fit in. */
function Fitted({
  deck,
  slide,
  limit,
}: {
  deck: Presentation;
  slide: Slide;
  limit: string;
}) {
  return (
    <div
      style={{
        width: `min(100%, calc(${limit} * ${deck.width / deck.height}))`,
        margin: "0 auto",
      }}
    >
      <SlideCanvas deck={deck} slide={slide} className="border border-line" />
    </div>
  );
}

function IconButton({
  label,
  onClick,
  disabled = false,
  children,
  className,
  testId,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  children: ReactNode;
  className?: string;
  testId?: string;
}) {
  return (
    // `aria-disabled` rather than `disabled`: a button that reaches the end keeps the keyboard focus.
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-disabled={disabled || undefined}
      onClick={() => {
        if (!disabled) onClick();
      }}
      className={buttonClasses("secondary", "md", cn("px-2", className))}
      data-testid={testId}
    >
      {children}
    </button>
  );
}

/** True once the element has been on screen: a thumbnail far from the current slide is drawn when scrolled to. */
function useSeen(
  element: RefObject<HTMLElement | null>,
  root: RefObject<HTMLElement | null>,
): boolean {
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const node = element.current;
    if (seen || !node || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) setSeen(true);
      },
      { root: root.current, rootMargin: "0px 240px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [element, root, seen]);
  return seen;
}

function Thumbnail({
  deck,
  slide,
  at,
  current,
  near,
  strip,
  onPick,
}: {
  deck: Presentation;
  slide: Slide;
  at: number;
  current: boolean;
  near: boolean;
  strip: RefObject<HTMLOListElement | null>;
  onPick: () => void;
}) {
  const { t } = useMessages();
  const button = useRef<HTMLButtonElement>(null);
  const seen = useSeen(button, strip);
  return (
    <li className="shrink-0">
      <button
        ref={button}
        type="button"
        onClick={onPick}
        aria-current={current ? "true" : undefined}
        aria-label={t("partsB.officeView.slide", {
          n: at + 1,
          total: deck.slides.length,
        })}
        className={cn(
          "relative block w-28 overflow-hidden rounded-sm border-2 bg-raised p-0",
          current
            ? "border-primary"
            : "border-line opacity-80 hover:border-line-strong hover:opacity-100",
        )}
        data-testid="office-thumbnail"
      >
        {near || seen ? (
          <div aria-hidden data-testid="office-thumbnail-slide">
            <SlideCanvas deck={deck} slide={slide} />
          </div>
        ) : (
          <div
            aria-hidden
            className="bg-surface-muted"
            style={{ aspectRatio: `${deck.width} / ${deck.height}` }}
          />
        )}
        <span
          aria-hidden
          className="absolute bottom-0.5 left-0.5 rounded-sm bg-black/60 px-1 text-[10px] leading-4 text-white tabular-nums"
        >
          {at + 1}
        </span>
      </button>
    </li>
  );
}

function Thumbnails({
  deck,
  index,
  onPick,
}: {
  deck: Presentation;
  index: number;
  onPick: (at: number) => void;
}) {
  const { t } = useMessages();
  const strip = useRef<HTMLOListElement>(null);
  // Keep the current thumbnail in the strip's view, without scrolling the page.
  useEffect(() => {
    const list = strip.current;
    const item = list?.querySelector<HTMLElement>('[aria-current="true"]');
    if (!list || !item || typeof list.scrollTo !== "function") return;
    const start = item.offsetLeft;
    const end = start + item.offsetWidth;
    if (start < list.scrollLeft || end > list.scrollLeft + list.clientWidth)
      list.scrollTo({
        left: start - (list.clientWidth - item.offsetWidth) / 2,
        behavior: "smooth",
      });
  }, [index]);
  return (
    <ol
      ref={strip}
      aria-label={t("partsB.officeView.thumbnails")}
      className="relative flex gap-2 overflow-x-auto p-1"
      data-testid="office-thumbnails"
    >
      {deck.slides.map((slide, at) => (
        <Thumbnail
          key={at}
          deck={deck}
          slide={slide}
          at={at}
          current={at === index}
          near={Math.abs(at - index) <= THUMBNAIL_WINDOW}
          strip={strip}
          onPick={() => onPick(at)}
        />
      ))}
    </ol>
  );
}

/**
 * The slide show: the current slide full screen on black, through the Fullscreen API. Where the browser
 * refuses it, the same view covers the window. A click or the keys move, Escape leaves.
 */
function Show({
  deck,
  index,
  onStep,
  onLeave,
  surface,
}: {
  deck: Presentation;
  index: number;
  onStep: (step: Step) => void;
  onLeave: () => void;
  surface: RefObject<HTMLDivElement | null>;
}) {
  const { t } = useMessages();
  const slide = deck.slides[index]!;
  return (
    // The show takes the slide-show keys and a click to advance, as PowerPoint's does; the close button is a button.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      ref={surface}
      role="dialog"
      aria-modal="true"
      aria-label={t("partsB.officeView.show")}
      tabIndex={-1}
      onClick={() => onStep("next")}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onLeave();
          return;
        }
        if (pressesAControl(event)) return;
        const step = stepOf(event);
        if (step) {
          event.preventDefault();
          onStep(step);
        }
      }}
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black outline-none"
      data-testid="office-show"
    >
      <div style={{ width: `min(100vw, calc(100vh * ${deck.width / deck.height}))` }}>
        <SlideCanvas deck={deck} slide={slide} />
      </div>
      <p
        className="pointer-events-none absolute right-4 bottom-3 text-xs text-white/50 tabular-nums"
        aria-live="polite"
        data-testid="office-show-counter"
      >
        {index + 1} / {deck.slides.length}
      </p>
      <button
        type="button"
        aria-label={t("partsB.officeView.leaveShow")}
        title={t("partsB.officeView.leaveShow")}
        onClick={(event) => {
          event.stopPropagation();
          onLeave();
        }}
        className="absolute top-3 right-3 rounded p-2 text-white/40 hover:bg-white/10 hover:text-white focus-visible:text-white"
      >
        <X aria-hidden className="size-5" />
      </button>
    </div>
  );
}

/** The audience's view in a second window: the current slide on black, nothing else. */
function Audience({
  deck,
  index,
  target,
}: {
  deck: Presentation;
  index: number;
  target: Window;
}) {
  return createPortal(
    <div
      style={{
        position: "fixed",
        inset: 0,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "#000",
        cursor: "pointer",
      }}
      data-testid="office-audience"
    >
      <div style={{ width: `min(100vw, calc(100vh * ${deck.width / deck.height}))` }}>
        <SlideCanvas deck={deck} slide={deck.slides[index]!} />
      </div>
    </div>,
    target.document.body,
  );
}

/** Opens the audience window, keeps it in step with the presenter, and closes it when the presenter leaves. */
function useAudienceWindow(onStep: (step: Step) => void, title: string) {
  const [audience, setAudience] = useState<Window | null>(null);
  const [blocked, setBlocked] = useState(false);
  const step = useRef(onStep);
  useEffect(() => {
    step.current = onStep;
  }, [onStep]);

  const open = () => {
    if (audience && !audience.closed) {
      audience.focus();
      return;
    }
    const popup = window.open("", "tranibor-audience", "popup,width=1280,height=720");
    if (!popup) {
      setBlocked(true);
      return;
    }
    setBlocked(false);
    const page = popup.document;
    // The console's style sheets, for its fonts; the slide itself is laid out inline.
    page.head.replaceChildren(
      ...Array.from(
        document.querySelectorAll('link[rel="stylesheet"], style'),
        (node) => node.cloneNode(true),
      ),
    );
    page.title = title;
    page.body.replaceChildren();
    page.body.style.cssText = "margin:0;background:#000;overflow:hidden";
    setAudience(popup);
  };

  useEffect(() => {
    if (!audience) return;
    const page = audience.document;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key === "f" || event.key === "F") {
        if (page.fullscreenElement) void page.exitFullscreen?.();
        else void page.documentElement.requestFullscreen?.()?.catch(() => undefined);
        return;
      }
      const wanted = stepOf(event);
      if (wanted) {
        event.preventDefault();
        step.current(wanted);
      }
    };
    const onClick = () => step.current("next");
    const onGone = () => setAudience(null);
    page.addEventListener("keydown", onKey);
    page.addEventListener("click", onClick);
    audience.addEventListener("pagehide", onGone);
    // `pagehide` is not sent by every browser when a popup is closed: look too.
    const watch = window.setInterval(() => {
      if (audience.closed) setAudience(null);
    }, 1000);
    return () => {
      page.removeEventListener("keydown", onKey);
      page.removeEventListener("click", onClick);
      audience.removeEventListener("pagehide", onGone);
      window.clearInterval(watch);
    };
  }, [audience]);

  // Leaving the presenter view ends the show for the audience too.
  useEffect(
    () => () => {
      if (audience && !audience.closed) audience.close();
    },
    [audience],
  );

  return { audience, blocked, open };
}

/**
 * The presenter view, PowerPoint's: the current slide large, the next one small, the speaker notes and the
 * elapsed time, over the page. The audience sees the current slide alone, in a second window.
 */
function PresenterView({
  deck,
  index,
  onStep,
  onLeave,
}: {
  deck: Presentation;
  index: number;
  onStep: (step: Step) => void;
  onLeave: () => void;
}) {
  const { t } = useMessages();
  const total = deck.slides.length;
  const slide = deck.slides[index]!;
  const next = deck.slides[index + 1];
  const [started, setStarted] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(tick);
  }, []);
  const elapsed = Math.max(0, Math.floor((now - started) / 1000));
  const { audience, blocked, open } = useAudienceWindow(
    onStep,
    t("partsB.officeView.audienceTitle"),
  );
  const surface = useRef<HTMLDivElement>(null);
  useEffect(() => {
    surface.current?.focus();
  }, []);

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the presenter view takes the slide-show keys
    <div
      ref={surface}
      role="dialog"
      aria-modal="true"
      aria-label={t("partsB.officeView.presenterView")}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onLeave();
          return;
        }
        if (pressesAControl(event)) return;
        const step = stepOf(event);
        if (step) {
          event.preventDefault();
          onStep(step);
        }
      }}
      className="fixed inset-0 z-[90] flex flex-col bg-surface text-ink outline-none"
      data-testid="office-presenter"
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
        <h2 className="text-sm font-semibold">
          {t("partsB.officeView.presenterView")}
        </h2>
        <span
          role="timer"
          aria-label={t("partsB.officeView.elapsed")}
          className="ml-2 font-mono text-lg tabular-nums"
          data-testid="office-presenter-timer"
        >
          {formatElapsed(elapsed)}
        </span>
        <IconButton
          label={t("partsB.officeView.resetTimer")}
          onClick={() => {
            const at = Date.now();
            setStarted(at);
            setNow(at);
          }}
        >
          <RotateCcw aria-hidden className="size-4" />
        </IconButton>
        <span className="grow" />
        {audience && (
          <span className="text-xs text-ink-muted" role="status">
            {t("partsB.officeView.audienceOpen")}
          </span>
        )}
        {blocked && (
          <span className="text-xs text-failed-ink" role="alert">
            {t("partsB.officeView.popupBlocked")}
          </span>
        )}
        <button
          type="button"
          onClick={open}
          className={buttonClasses("secondary", "md")}
          data-testid="office-audience-open"
        >
          <ExternalLink aria-hidden className="size-4" />
          {t("partsB.officeView.audience")}
        </button>
        <IconButton label={t("partsB.officeView.leavePresenter")} onClick={onLeave}>
          <X aria-hidden className="size-4" />
        </IconButton>
      </header>
      <div className="grid min-h-0 flex-1 gap-4 overflow-auto p-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section
          aria-label={t("partsB.officeView.currentSlide")}
          className="flex min-w-0 flex-col gap-3"
          data-testid="office-presenter-current"
        >
          <Fitted deck={deck} slide={slide} limit="(100vh - 10rem)" />
          <div className="flex items-center justify-center gap-2">
            <IconButton
              label={t("partsB.officeView.previous")}
              onClick={() => onStep("previous")}
              disabled={index === 0}
            >
              <ChevronLeft aria-hidden className="size-4" />
            </IconButton>
            <span
              className="min-w-16 text-center text-sm tabular-nums"
              aria-live="polite"
              aria-label={t("partsB.officeView.slide", { n: index + 1, total })}
            >
              {index + 1} / {total}
            </span>
            <IconButton
              label={t("partsB.officeView.next")}
              onClick={() => onStep("next")}
              disabled={index === total - 1}
            >
              <ChevronRight aria-hidden className="size-4" />
            </IconButton>
          </div>
        </section>
        <aside className="flex min-h-0 min-w-0 flex-col gap-4">
          <section
            aria-label={t("partsB.officeView.upNext")}
            className="space-y-1"
            data-testid="office-presenter-next"
          >
            <h3 className="text-xs font-medium text-ink-muted">
              {t("partsB.officeView.upNext")}
            </h3>
            {next ? (
              <div className="w-2/3 border border-line">
                <SlideCanvas deck={deck} slide={next} />
              </div>
            ) : (
              <p className="text-sm text-ink-muted">
                {t("partsB.officeView.end")}
              </p>
            )}
          </section>
          <section
            aria-labelledby="office-presenter-notes-title"
            className="flex min-h-0 flex-1 flex-col gap-1"
            data-testid="office-presenter-notes"
          >
            <h3
              id="office-presenter-notes-title"
              className="text-xs font-medium text-ink-muted"
            >
              {t("partsB.officeView.notes")}
            </h3>
            <div className="min-h-0 flex-1 space-y-2 overflow-y-auto text-base leading-relaxed">
              {slide.notes.length > 0 ? (
                slide.notes.map((paragraph, at) => (
                  <p key={at} className="whitespace-pre-wrap" data-verbatim>
                    {paragraph}
                  </p>
                ))
              ) : (
                <p className="text-sm text-ink-muted">
                  {t("partsB.officeView.noNotes")}
                </p>
              )}
            </div>
          </section>
        </aside>
      </div>
      {audience && <Audience deck={deck} index={index} target={audience} />}
    </div>
  );
}

/**
 * A presentation played as in PowerPoint (S61-20): one slide at a time with its thumbnails, a full-screen
 * show, and the presenter view with the speaker notes. Every slide is drawn by `SlideCanvas` from the
 * file's data (ADR 0129).
 */
export function SlidePlayer({ deck }: { deck: Presentation }) {
  const { t } = useMessages();
  const total = deck.slides.length;
  const [index, setIndex] = useState(0);
  const [showing, setShowing] = useState(false);
  const [presenter, setPresenter] = useState(false);
  const player = useRef<HTMLDivElement>(null);
  const show = useRef<HTMLDivElement>(null);

  const step = useCallback(
    (wanted: Step) => setIndex((current) => moved(wanted, current, total)),
    [total],
  );

  const present = () => {
    // The show's element must exist before it is asked for: the request needs the click it answers.
    flushSync(() => setShowing(true));
    const surface = show.current;
    surface?.focus();
    // Without the API, or refused, the show still covers the window.
    surface?.requestFullscreen?.()?.catch(() => undefined);
  };

  const leaveShow = useCallback(() => {
    if (document.fullscreenElement && document.fullscreenElement === show.current)
      void document.exitFullscreen?.();
    setShowing(false);
    player.current?.focus();
  }, []);

  // Escape, read by the browser, ends full screen without a key event: the show ends with it.
  useEffect(() => {
    if (!showing) return;
    let entered = false;
    const onChange = () => {
      if (document.fullscreenElement === show.current) entered = true;
      else if (entered) leaveShow();
    };
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, [showing, leaveShow]);

  const leavePresenter = useCallback(() => {
    setPresenter(false);
    player.current?.focus();
  }, []);

  if (total === 0) return <Empty>{t("partsB.officeView.noSlide")}</Empty>;
  const slide = deck.slides[Math.min(index, total - 1)]!;

  return (
    <>
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the player takes the slide-show keys */}
      <div
        ref={player}
        role="region"
        aria-label={t("partsB.officeView.player")}
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- focusable, so that the keys reach it
        tabIndex={0}
        onKeyDown={(event) => {
          if (pressesAControl(event)) return;
          const wanted = stepOf(event);
          if (wanted) {
            event.preventDefault();
            step(wanted);
          }
        }}
        className="space-y-2 rounded-sm"
        data-testid="office-pptx"
      >
        <figure
          className="mx-auto"
          aria-label={t("partsB.officeView.slide", { n: index + 1, total })}
          data-testid="office-slide"
          style={{
            maxWidth: `calc(var(--viewer-height, 42rem) * ${deck.width / deck.height})`,
          }}
        >
          <SlideCanvas deck={deck} slide={slide} className="border border-line" />
        </figure>
        <div className="flex flex-wrap items-center gap-2">
          <IconButton
            label={t("partsB.officeView.previous")}
            onClick={() => step("previous")}
            disabled={index === 0}
            testId="office-previous"
          >
            <ChevronLeft aria-hidden className="size-4" />
          </IconButton>
          <span
            className="min-w-14 text-center text-sm tabular-nums"
            aria-live="polite"
            aria-label={t("partsB.officeView.slide", { n: index + 1, total })}
            data-testid="office-counter"
          >
            {index + 1} / {total}
          </span>
          <IconButton
            label={t("partsB.officeView.next")}
            onClick={() => step("next")}
            disabled={index === total - 1}
            testId="office-next"
          >
            <ChevronRight aria-hidden className="size-4" />
          </IconButton>
          <span className="grow" />
          <button
            type="button"
            onClick={() => setPresenter(true)}
            className={buttonClasses("secondary", "md")}
            data-testid="office-presenter-open"
          >
            <MonitorPlay aria-hidden className="size-4" />
            {t("partsB.officeView.presenterView")}
          </button>
          <button
            type="button"
            onClick={present}
            aria-label={t("partsB.officeView.presentLabel")}
            title={t("partsB.officeView.presentLabel")}
            className={buttonClasses("accent", "md")}
            data-testid="office-present"
          >
            <PresentationIcon aria-hidden className="size-4" />
            {t("partsB.officeView.present")}
          </button>
        </div>
        <Thumbnails deck={deck} index={index} onPick={setIndex} />
      </div>
      {showing && (
        <Show
          deck={deck}
          index={index}
          onStep={step}
          onLeave={leaveShow}
          surface={show}
        />
      )}
      {presenter && (
        <PresenterView
          deck={deck}
          index={index}
          onStep={step}
          onLeave={leavePresenter}
        />
      )}
    </>
  );
}
