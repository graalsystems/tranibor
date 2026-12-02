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
