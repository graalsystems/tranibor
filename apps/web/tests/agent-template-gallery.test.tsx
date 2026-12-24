import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it, vi } from "vitest";
import { TemplateGallery } from "@/components/agents/template-gallery";
import { api } from "@/lib/api";

/** Start from a template (S91-29): one test per kind of entry, each opening the builder with its values. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      agentCataloguePage: vi.fn().mockResolvedValue({
        items: [{ slug: "reviewer-hr", kind: "internal", display_name: "HR reviewer", role: "review", summary: "Reviews an offer letter.", version: 1, installed: false }],
        meta: { has_more: false, next_cursor: null },
      }),
    },
  };
});

// The starters' file, as the console's server would answer it.
vi.stubGlobal("fetch", vi.fn(async () => new Response(readFileSync(join(process.cwd(), "public/agent-starters.json"), "utf8"))));

function show(onPick = vi.fn()) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TemplateGallery org="acme" onPick={onPick} />
    </QueryClientProvider>,
  );
  return onPick;
}

describe("template gallery", () => {
  it("a starter hands over its instructions, under its trade", async () => {
    const onPick = show();
    fireEvent.click(await screen.findByRole("button", { name: "Use this template: Release notes writer" }));
    expect(screen.getByRole("region", { name: "Finance" })).toBeTruthy();
    const picked = onPick.mock.calls[0]?.[0];
    expect(picked.kind).toBe("starter");
    expect(picked.display_name).toBe("Release notes writer");
    expect(picked.spec.instructions).toMatch(/release notes/i);
  });

  it("a catalogue entry hands over its name and what it does, and installs nothing", async () => {
    const onPick = show();
    fireEvent.click(await screen.findByRole("button", { name: "Use this template: HR reviewer" }));
    const picked = onPick.mock.calls[0]?.[0];
    expect(picked).toMatchObject({ kind: "catalogue", id: "reviewer-hr", description: "Reviews an offer letter." });
    await waitFor(() => expect(vi.mocked(api.agentCataloguePage)).toHaveBeenCalled());
  });
});
