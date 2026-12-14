// SPDX-License-Identifier: Apache-2.0
/**
 * Who wrote a message, and when. The person's words are a tinted bubble on the right, the assistant's a
 * prose answer on the left beside its mark; each message names its author and carries its time.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AskThread } from "@/components/ask/ask-thread";
import { api } from "@/lib/api";
import { LOCALE_KEY } from "@/lib/i18n";
import { contrast, token, type Mode } from "./tokens";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1", useParams: () => ({ id: "c1" }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", me: { memberships: [] } }) }));

const mocks = vi.hoisted(() => ({
  conversationActions: vi.fn(),
  conversationFiles: vi.fn(),
  myAssistants: vi.fn(),
  streamTurn: vi.fn(),
  followTurn: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks }, streamTurn: mocks.streamTurn, followTurn: mocks.followTurn };
});

const summary = { id: "c1", title: "Rates", agent: "analyst", agent_version: 1, status: "open", turns: 2, cost_usd: 0, created_at: "2026-11-10T08:00:00Z", last_activity_at: "2026-11-10T08:05:00Z" };
const NOW = new Date("2026-11-12T15:00:00");
const TODAY = "2026-11-12T09:05:00";
const OLD = "2026-11-10T08:01:00";
const dated = {
  ...summary,
  messages: [
    { role: "user", content: "Why did rates move?", at: new Date(OLD).toISOString() },
    { role: "assistant", content: "Rates rose.", response: 1, at: new Date(OLD).toISOString() },
    { role: "user", content: "And then?", at: new Date(TODAY).toISOString() },
    { role: "assistant", content: "Flat.", response: 2, at: new Date(TODAY).toISOString() },
  ],
};

function wrap(conversation: unknown) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AskThread id="c1" conversation={conversation as never} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.conversationActions.mockResolvedValue({ items: [] });
  mocks.conversationFiles.mockResolvedValue({ items: [] });
  mocks.myAssistants.mockResolvedValue({ items: [] });
  vi.spyOn(api, "myPending").mockResolvedValue({ items: [] } as never);
  vi.useFakeTimers({ toFake: ["Date"], now: NOW });
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  window.localStorage.removeItem(LOCALE_KEY);
});

describe("who wrote it", () => {
  it("puts the person's message on the right, in a tinted bubble, and the assistant's on the left beside its mark", () => {
    wrap(dated);
    const questions = screen.getAllByTestId("question");
    const answers = screen.getAllByTestId("answer");
    for (const question of questions) {
      expect(question).toHaveAttribute("data-role", "user");
      expect(question, "named for a screen reader").toHaveAccessibleName("You");
      const bubble = question.querySelector("div.ml-auto")!;
      expect(bubble).toHaveClass("ml-auto", "max-w-[85%]", "bg-primary-subtle", "border-primary-line", "rounded-xl");
      expect(bubble.className, "the neutral fill is too close to the page").not.toMatch(/bg-surface-muted/);
      expect(question.querySelector("time")!.parentElement).toHaveClass("justify-end");
    }
    for (const answer of answers) {
      expect(answer).toHaveAttribute("data-role", "assistant");
      expect(answer).toHaveAccessibleName("Assistant");
      expect(answer).toHaveClass("justify-start");
      expect(answer.firstElementChild, "the mark comes first, on the left").toHaveAttribute("aria-hidden", "true");
      expect(answer.className).not.toMatch(/ml-auto|justify-end/);
    }
  });

  it("uses only the theme's radius scale", () => {
    const source = readFileSync(join(__dirname, "..", "src", "components", "ask", "ask-thread.tsx"), "utf8");
    expect(source).not.toMatch(/rounded-\[/);
    expect(source.match(/rounded-full/g) ?? [], "only the typing dots are round on purpose").toHaveLength(1);
  });

  it.each(["dark", "light"] as Mode[])("tells the bubble from the page in %s: a tinted fill and a rule that carry the contrast", (mode) => {
    const page = token("--tranibor-surface", mode);
    const fill = contrast(token("--tranibor-accent-soft", mode), page);
    const rule = contrast(token("--tranibor-accent-line", mode), page);
    // `surface-muted` alone is 1.19:1 (dark) and 1.11:1 (light): nothing to tell. The rule must stand out.
    expect(rule, "the bubble's rule on the page").toBeGreaterThanOrEqual(1.4);
    expect(rule).toBeGreaterThan(contrast(token("--tranibor-surface-muted", mode), page));
    expect(fill).toBeGreaterThan(1.05);
    expect(contrast(token("--tranibor-ink", mode), token("--tranibor-accent-soft", mode)), "the text on it").toBeGreaterThanOrEqual(7);
  });

  it("names the bubble's tokens in the theme", () => {
    // The preset of the design system declares `primary-subtle` and `primary-line` (the former accent-soft and -line).
    const css = readFileSync(join(__dirname, "..", "node_modules", "@graalsystems", "tailwind", "preset.css"), "utf8");
    expect(css).toContain("--color-primary-subtle:");
    expect(css).toContain("--color-primary-line:");
  });
});

describe("when it was written", () => {
  it("shows the time for today and the date for an earlier day, the full date-time in the title", () => {
    wrap(dated);
    const stamps = Array.from(document.querySelectorAll("time"));
    expect(stamps).toHaveLength(4);
    const [oldAsk, , todayAsk, todayAnswer] = stamps;
    expect(todayAsk).toHaveAttribute("dateTime", new Date(TODAY).toISOString());
    expect(todayAsk!.textContent).toMatch(/^\d{2}:\d{2}$/);
    expect(todayAnswer!.textContent).toMatch(/^\d{2}:\d{2}$/);
    expect(oldAsk!.textContent, "an earlier day shows a date, not a clock").toMatch(/10 Nov 2026/);
    expect(oldAsk!.getAttribute("title")).toMatch(/Tuesday.*10 November 2026.*08:01/);
  });

  it("reads in French for a French reader", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    wrap(dated);
    const old = document.querySelectorAll("time")[0]!;
    expect(old.textContent).toMatch(/10 nov/); // lang: fr-ok
  });

  it("shows nothing for a message with no time (an old one) or one still being written", () => {
    wrap({ ...dated, messages: dated.messages.map(({ at: _at, ...rest }) => rest) });
    expect(document.querySelectorAll("time")).toHaveLength(0);
    expect(screen.getAllByTestId("question")).toHaveLength(2);
  });
});
