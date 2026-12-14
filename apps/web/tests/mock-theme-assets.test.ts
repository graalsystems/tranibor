// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import { fontResponse, markResponse } from "@/lib/mock-theme-assets";

afterEach(() => vi.unstubAllEnvs());

describe("the sample theme's files, on the demo build only", () => {
  it("serves a real woff2 (the design system's Geist) for the sample theme's title font", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MODE", "mock");
    const response = await fontResponse();
    expect(response.status).toBe(200);
    expect(response.headers.get("Content-Type")).toBe("font/woff2");
    const bytes = new Uint8Array(await response.arrayBuffer());
    // A woff2 file starts with its signature.
    expect(String.fromCharCode(...bytes.slice(0, 4))).toBe("wOF2");
  });

  it("answers 404 for the font and the marks on a live console, where the real files come from the API", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_MODE", "live");
    expect((await fontResponse()).status).toBe(404);
    expect(markResponse().status).toBe(404);
  });
});
