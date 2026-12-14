// SPDX-License-Identifier: Apache-2.0
/**
 * The Ask boxes and buttons follow the organisation theme's radius. A theme that squares the surfaces
 * (`radius.surface`: 0) and the controls (`radius.control`: 0) sets `--radius-*`; a hard-coded radius
 * (`rounded-[1.25rem]`) or a circle (`rounded-full`) ignores it and leaves a round chat in a square console.
 * jsdom has no layout, so this proves the classes (theme-driven utilities only), not the pixels.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { AskStart } from "@/components/ask/ask-start";
import { Composer } from "@/components/ask/composer";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask", useParams: () => ({}) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { display_name: "Ada Lovelace", given_name: "Ada", memberships: [] } }) }));

function wrap(ui: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

/** A radius that ignores the theme: an arbitrary value, in any side variant, or a circle. */
const FIXED = /(?:^|\s)rounded(?:-[a-z]{1,2})?-\[|(?:^|\s)rounded-full(?:\s|$)/;
const classOf = (el: Element) => el.getAttribute("class") ?? "";

describe("the Ask composers follow the theme's radius", () => {
  it("the discussion composer's box, Attach and Send use theme utilities", () => {
    wrap(<Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} />);
    const box = screen.getByTestId("composer").querySelector("div[class*='rounded-panel']");
    expect(box).not.toBeNull();
    const send = screen.getByRole("button", { name: "Send" });
    for (const el of [box!, screen.getByRole("button", { name: "Attach files" }), send]) {
      expect(classOf(el)).not.toMatch(FIXED);
    }
    expect(classOf(send)).toMatch(/(?:^|\s)rounded(?:\s|$)/);
  });

  it("the Ask home's box, Attach and Send use theme utilities", () => {
    wrap(<AskStart />);
    const box = screen.getByLabelText("Message").closest("[class*='rounded-panel']");
    expect(box).not.toBeNull();
    const send = screen.getByRole("button", { name: "Send" });
    for (const el of [box!, screen.getByRole("button", { name: "Attach files" }), send]) {
      expect(classOf(el)).not.toMatch(FIXED);
    }
    expect(classOf(send)).toMatch(/(?:^|\s)rounded(?:\s|$)/);
  });

  it.each(["sources-chip", "model-chip", "effort-chip", "composer"])("%s draws its buttons as controls, not pills", (file) => {
    // A square theme sets the controls' radius; the pills have their own (ADR 0210), and one left in the box stays round.
    const source = readFileSync(join(process.cwd(), `src/components/ask/${file}.tsx`), "utf8");
    expect(source).not.toMatch(/\bh-8 [^"]*rounded-pill/);
    expect(source).toMatch(/\bh-8 [^"]*\brounded[ "]/);
  });
});
