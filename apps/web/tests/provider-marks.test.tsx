import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ModelMark } from "@/components/model-mark";
import { MARK_PATHS } from "@/components/provider-marks";
import { ProviderLogo } from "@/components/provider-logo";

/** The real marks of the providers (S91-08, ADR 0259): drawn inline from bundled path data, nothing fetched. */
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, modelCatalogue: vi.fn().mockRejectedValue(new Error("none")) } };
});

const wrap = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

describe("the providers' marks", () => {
  it("every known provider draws its own mark as inline SVG, not a letter", () => {
    for (const [provider, label, mark] of [
      ["openai", "OpenAI", "openai"],
      ["anthropic", "Anthropic", "anthropic"],
      ["mistral", "Mistral AI", "mistral"],
      ["vertex_ai", "Google", "google"],
      ["azure", "Azure OpenAI", "azure"],
      ["bedrock", "AWS Bedrock", "bedrock"],
      ["ollama", "Ollama", "ollama"],
      ["vllm", "vLLM", "vllm"],
      ["openrouter", "OpenRouter", "openrouter"],
    ] as const) {
      const { unmount } = render(<ProviderLogo provider={provider} />);
      const logo = screen.getByRole("img", { name: label });
      expect(logo).toHaveAttribute("data-mark", mark);
      expect(logo.querySelectorAll("svg path").length).toBe(MARK_PATHS[mark].length);
      unmount();
    }
  });

  it("an unknown provider keeps a neutral tile with its letter; the local one a glyph", () => {
    const { unmount } = render(<ProviderLogo provider="acme-labs" />);
    const tile = screen.getByRole("img", { name: "acme-labs" });
    expect(tile).toHaveAttribute("data-mark", "none");
    expect(tile.querySelector("svg")).toBeNull();
    expect(tile).toHaveTextContent("A");
    unmount();
    render(<ProviderLogo provider="local" />);
    expect(screen.getByRole("img", { name: "Local" }).querySelector("svg")).not.toBeNull();
  });

  it("a model shows the mark of its provider: from a known provider, else from its gateway prefix, else nothing", () => {
    const { unmount } = wrap(<ModelMark model="gpt-5" provider="openai" />);
    expect(screen.getByRole("img", { name: "OpenAI" })).toHaveAttribute("data-mark", "openai");
    unmount();
    const prefixed = wrap(<ModelMark model="anthropic/claude-opus-5" />);
    expect(screen.getByRole("img", { name: "Anthropic" })).toHaveAttribute("data-mark", "anthropic");
    prefixed.unmount();
    const unknown = wrap(<ModelMark model="platform/standard" />);
    expect(screen.queryByRole("img")).toBeNull();
    unknown.unmount();
  });

  it("fetches nothing: no outside URL in the mark data or in the components that draw it", () => {
    for (const file of ["provider-marks.ts", "provider-logo.tsx", "model-mark.tsx"]) {
      const source = readFileSync(join(process.cwd(), "src/components", file), "utf8");
      const code = source.replace(/\/\*[\s\S]*?\*\//g, "");
      expect(code, file).not.toMatch(/https?:\/\//);
      expect(code, file).not.toMatch(/<img|xlink:href|fetch\(/);
    }
  });
});
