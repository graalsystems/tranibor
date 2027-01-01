// SPDX-License-Identifier: Apache-2.0
/**
 * The primitives that say nothing (ADR 0048, S112-12): no sentence, so no catalogue of messages, and the
 * pages under `/a/` may import them. `components/ui.tsx` exports them again: the console imports from there.
 */
"use client";

import {
  forwardRef,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { cn } from "@/lib/cn";

// ───────────────────────────── boutons ──────────────────────────

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "ghost"
  | "accent"
  | "danger";
export type ButtonSize = "sm" | "md" | "lg";

const VARIANTES: Record<ButtonVariant, string> = {
  // The action: iris, one per view; the inverted fill (white in dark) no longer exists.
  primary:
    "border-inverse bg-inverse text-inverse-ink hover:border-inverse-hover hover:bg-inverse-hover",
  accent:
    "border-primary bg-primary text-primary-foreground hover:border-primary-hover hover:bg-primary-hover",
  secondary: "border-line-strong bg-raised text-ink hover:bg-surface-muted",
  ghost:
    "border-transparent bg-transparent text-ink-muted hover:bg-surface-muted hover:text-ink",
  // Destroying is said in red, with no fill: a red background on hover made the text unreadable.
  danger:
    "border-failed-line bg-transparent text-failed-ink hover:bg-failed-soft",
};

const TAILLES: Record<ButtonSize, string> = {
  sm: "h-7 gap-1.5 px-2.5 text-xs",
  md: "h-8 gap-2 px-3 text-[13px]",
  lg: "h-10 gap-2 px-4 text-sm",
};

/**
 * A button's classes, to dress something other than a `<button>` — a Next `Link`, typically. In
 * sans, with 4 px corners (ADR 0048). For a finger, 44 px high at least (WCAG 2.5.8, S23-11).
 */
export function buttonClasses(
  variant: ButtonVariant = "secondary",
  size: ButtonSize = "md",
  className?: string,
) {
  return cn(
    "inline-flex shrink-0 items-center justify-center rounded border font-medium no-underline whitespace-nowrap",
    "transition-colors duration-200 ease-standard pointer-coarse:min-h-11",
    "disabled:cursor-not-allowed disabled:opacity-40 aria-disabled:pointer-events-none aria-disabled:opacity-40",
    VARIANTES[variant],
    TAILLES[size],
    className,
  );
}

// ───────────────────────────── champs ─────────────────────────────

/** A field's look: 32 px, a control border (3:1), 4 px corners, the accent on focus. */
export const FIELD =
  "w-full rounded border border-line-strong bg-surface px-2.5 text-[13px] text-ink transition-colors duration-200 ease-standard " +
  "hover:border-ink-subtle focus:border-primary focus:outline-none pointer-coarse:min-h-11 " +
  "disabled:cursor-not-allowed disabled:bg-surface-sunken disabled:text-ink-subtle aria-invalid:border-danger";

export const Input = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement>
>(function Input({ className, ...props }, ref) {
  return <input ref={ref} className={cn(FIELD, "h-8", className)} {...props} />;
});

export const Textarea = forwardRef<
  HTMLTextAreaElement,
  TextareaHTMLAttributes<HTMLTextAreaElement>
>(function Textarea({ className, ...props }, ref) {
  return (
    <textarea
      ref={ref}
      className={cn(FIELD, "min-h-24 py-2 leading-relaxed", className)}
      {...props}
    />
  );
});

export const Select = forwardRef<
  HTMLSelectElement,
  SelectHTMLAttributes<HTMLSelectElement>
>(function Select({ className, ...props }, ref) {
  return (
    <select ref={ref} className={cn(FIELD, "h-8 pr-7", className)} {...props} />
  );
});

const TONE_TO_VARIANT = {
  default: "secondary",
  primary: "primary",
  accent: "accent",
  danger: "danger",
} as const;

export function Button({
  children,
  onClick,
  tone = "default",
  disabled,
  type = "button",
  title,
  size = "md",
  "aria-describedby": decritPar,
  "aria-label": etiquette,
}: {
  children: ReactNode;
  onClick?: () => void;
  /** A name for a button whose text alone is not enough (an arrow, a bare "Remove" in a list). */
  "aria-label"?: string;
  /** What explains the button: why it waits, what it will do. */
  "aria-describedby"?: string;
  /**
   * `primary`: a human's decision (approve), iris, one per view.
   * `accent`: what triggers a machine (launch, provision), iris too.
   */
  tone?: keyof typeof TONE_TO_VARIANT;
  disabled?: boolean;
  type?: "button" | "submit";
  title?: string;
  size?: "sm" | "md";
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-describedby={decritPar}
      aria-label={etiquette}
      // For a finger, at least 44 px high (WCAG 2.5.8, S23-11): `buttonClasses` carries them.
      className={buttonClasses(TONE_TO_VARIANT[tone], size)}
    >
      {children}
    </button>
  );
}

const CARD_PADDINGS = { none: "", sm: "p-4", md: "p-5", lg: "p-8" } as const;

/** A card's surface: raised, a 1 px hairline, 6 px corners (ADR 0048). */
export function cardClasses({
  padding = "md",
  interactive,
  className,
}: {
  padding?: keyof typeof CARD_PADDINGS;
  interactive?: boolean;
  className?: string;
} = {}) {
  return cn(
    "raised rounded-md border border-line",
    interactive &&
      "transition-colors duration-200 ease-standard hover:border-line-strong",
    CARD_PADDINGS[padding],
    className,
  );
}
