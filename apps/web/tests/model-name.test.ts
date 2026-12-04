import { describe, expect, it } from "vitest";
import { prettyModelName } from "@/lib/model-name";

/** OR-1204-03: the model behind an alias in its maker's words. */
describe("prettyModelName", () => {
  it.each([
    ["anthropic/claude-sonnet-5-5", "Claude Sonnet 5.5", true],
    ["anthropic/claude-opus-4-1-20250805", "Claude Opus 4.1", true],
    ["claude-haiku-4.5", "Claude Haiku 4.5", true],
    ["anthropic/claude-sonnet-4-20250514", "Claude Sonnet 4", true],
    ["claude-3-5-sonnet-20241022", "Claude 3.5 Sonnet", true],
    ["anthropic/tranibor-claude-sonnet", "Claude Sonnet", false],
    ["openai/gpt-6-luna", "GPT-6 Luna", true],
    ["openai/gpt-5.4-mini", "GPT-5.4 mini", true],
    ["gpt-4o", "GPT-4o", true],
    ["vertex_ai/gemini-2.5-pro", "Gemini 2.5 Pro", true],
    ["openai/text-embedding-3-small", "text-embedding-3-small", true],
    ["openai/choregos-standard", "choregos-standard", false],
  ])("%s is %s", (id, name, versioned) => {
    expect(prettyModelName(id)).toEqual({ name, versioned });
  });

  it("says nothing of nothing", () => {
    expect(prettyModelName("")).toBeNull();
    expect(prettyModelName(null)).toBeNull();
  });
});
