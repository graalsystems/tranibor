import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { hueOf, initialsOf, VendorLogo } from "@/components/catalogue/vendor-logo";

describe("the vendor's logo (ADR 0065)", () => {
  it("loads from the API, never from the vendor's site, on a white tile", () => {
    render(<VendorLogo name="GitHub" src="/orgs/acme/mcp-catalogue/github/icon?v=abc" />);
    const tile = screen.getByTestId("vendor-logo");
    const img = tile.querySelector("img");
    expect(img?.getAttribute("src")).toBe("/api/v1/orgs/acme/mcp-catalogue/github/icon?v=abc");
    expect(img?.getAttribute("alt")).toBe("");
    expect(tile.className).toContain("bg-white");
  });

  it("falls back to the initials when the entry has no logo, or the logo does not load", () => {
    const { rerender } = render(<VendorLogo name="Microsoft Learn" src={null} />);
    expect(screen.getByTestId("vendor-initials")).toHaveTextContent("ML");
    rerender(<VendorLogo name="tl;dv" src="/orgs/acme/mcp-catalogue/tldv/icon?v=1" />);
    fireEvent.error(screen.getByTestId("vendor-logo").querySelector("img")!);
    expect(screen.getByTestId("vendor-initials")).toHaveTextContent("TD");
    rerender(<VendorLogo name="tl;dv" src="/orgs/acme/mcp-catalogue/tldv/icon?v=2" />);
    expect(screen.getByTestId("vendor-logo")).toBeInTheDocument();
  });

  it("keeps an entry's initials and colour stable", () => {
    expect(initialsOf("Context7")).toBe("CO");
    expect(initialsOf("")).toBe("?");
    expect(hueOf("Linear")).toBe(hueOf("Linear"));
    expect(hueOf("Linear")).not.toBe(hueOf("Notion"));
  });
});

describe("the initials' tile", () => {
  it("stays dark enough for white text on every hue (WCAG AA, 4.5:1)", () => {
    const channel = (v: number) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    const hslToRgb = (h: number, s: number, l: number) => {
      const k = (n: number) => (n + h / 30) % 12;
      const a = s * Math.min(l, 1 - l);
      const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
      return [f(0), f(8), f(4)];
    };
    for (let hue = 0; hue < 360; hue += 1) {
      const [r, g, b] = hslToRgb(hue, 0.4, 0.28).map(channel);
      const luminance = 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
      expect(1.05 / (luminance + 0.05)).toBeGreaterThanOrEqual(4.5);
    }
    render(<VendorLogo name="Atlassian" src={null} />);
    const [r, g, b] = (screen.getByTestId("vendor-initials").style.backgroundColor.match(/\d+/g) ?? []).map(Number);
    const luminance = 0.2126 * channel(r! / 255) + 0.7152 * channel(g! / 255) + 0.0722 * channel(b! / 255);
    expect(1.05 / (luminance + 0.05)).toBeGreaterThanOrEqual(4.5);
  });
});
