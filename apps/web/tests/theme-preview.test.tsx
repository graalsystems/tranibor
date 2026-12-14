import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BlocApercu } from "@/components/admin/theme-preview";
import type { AdminPreview } from "@/lib/types";

let items: unknown[] = [];
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, api: { ...original.api, sectionCall: vi.fn(async () => ({ items })) } };
});

const bloc = { kind: "preview", title: "Looks", list: "/orgs/{org}/theme/apercu" } as AdminPreview;

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <BlocApercu bloc={bloc} org="acme" />
    </QueryClientProvider>,
  );
}

const background = (testId: string) => screen.getByTestId(testId).style.background;

describe("the theme preview draws a mock from the design system's roles", () => {
  it("paints a role with the colour the item carries, in either of the design system's two forms", async () => {
    items = [
      {
        key: "x",
        label: "X",
        tokens: { light: { background: "#102030" }, dark: { background: "oklch(0.2 0.01 264)" } },
      },
    ];
    mount();
    await screen.findByTestId("theme-preview-x-light");
    expect(background("theme-preview-x-light")).toContain("rgb(16, 32, 48)");
    expect(background("theme-preview-x-dark")).toContain("oklch(0.2 0.01 264)");
  });

  it("falls back to the page's own role (`--g-<role>`) for a colour the item does not carry", async () => {
    items = [{ key: "y", label: "Y", tokens: { light: {}, dark: {} } }];
    mount();
    await screen.findByTestId("theme-preview-y-light");
    expect(screen.getByTestId("theme-preview-y-light").getAttribute("style")).toContain("var(--g-background)");
  });

  it("puts nothing but a colour into the page: a value that is not one is ignored, and so is a name from the former vocabulary", async () => {
    items = [
      {
        key: "z",
        label: "Z",
        // `surface` is the former name of `background`: the preview does not know it any more.
        tokens: { light: { background: "red;}body{display:none", surface: "#102030" }, dark: {} },
      },
    ];
    mount();
    await screen.findByTestId("theme-preview-z-light");
    const style = screen.getByTestId("theme-preview-z-light").getAttribute("style") ?? "";
    expect(style).toContain("var(--g-background)");
    expect(style).not.toContain("display:none");
    expect(style).not.toContain("#102030");
  });
});
