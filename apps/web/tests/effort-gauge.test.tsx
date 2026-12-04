import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { EffortGauge } from "@/components/effort-gauge";
import { EFFORTS } from "@/lib/effort";
import { LOCALE_KEY } from "@/lib/i18n";

afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the effort gauge (S91-21)", () => {
  it.each(EFFORTS.map((level, filled) => [level, filled] as const))("%s fills %i of four bars and says the word", (level, filled) => {
    render(<EffortGauge effort={level} label="effort" testId="g" />);
    expect(screen.getByTestId("g")).toHaveAttribute("data-effort", level);
    expect(screen.getByTestId("g-bars").querySelectorAll("[data-on=true]")).toHaveLength(filled);
    expect(screen.getByTestId("g-bars").children).toHaveLength(4);
    expect(screen.getByTestId("g")).toHaveTextContent(new RegExp(`^${level[0]!.toUpperCase()}${level.slice(1)} effort$`));
  });

  it("the bars are a picture: hidden from a screen reader, the word carries the level", () => {
    render(<EffortGauge effort="max" testId="g" />);
    expect(screen.getByTestId("g-bars")).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByTestId("g")).toHaveTextContent("Max");
  });

  it("says the level in the reader's language (S63-90)", () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    render(<EffortGauge effort="high" testId="g" />);
    expect(screen.getByTestId("g")).toHaveTextContent("Élevé"); // lang: fr-ok
  });
});
