import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { describe, expect, it, vi } from "vitest";
import { DeclareInstance } from "@/components/connectors/declare-connector";
import { api } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/connectors/installed/new",
  useSearchParams: () => new URLSearchParams("type=knowledge-index/ecphoria"),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, connectorTypes: vi.fn(), mcpGateway: vi.fn() },
  };
});

describe("the form of the knowledge-index connector (ADR 0291)", () => {
  it("draws its address and tenant with their help, and says what the token must be", async () => {
    vi.mocked(api.connectorTypes).mockResolvedValue([
      {
        kind: "knowledge-index",
        type: "ecphoria",
        display: "Ecphoria (external knowledge index)",
        capabilities: ["knowledge-index"],
        secret_fields: ["token"],
        config_schema: {
          type: "object",
          required: ["base_url"],
          properties: {
            base_url: {
              type: "string",
              format: "uri",
              description: "the address of the index's HTTP API",
            },
            tenant: { type: "string", description: "the index's tenant" },
            token: {
              type: "string",
              title: "token",
              "x-help": "a key of role `service`, which may read as any person",
            },
          },
        },
      },
    ] as never);
    await act(async () => {
      render(
        <QueryClientProvider
          client={
            new QueryClient({ defaultOptions: { queries: { retry: false } } })
          }
        >
          <Suspense fallback="…">
            <DeclareInstance org="northwind" />
          </Suspense>
        </QueryClientProvider>,
      );
    });
    expect(
      await screen.findByText("the address of the index's HTTP API"),
    ).toBeInTheDocument();
    expect(screen.getByText("the index's tenant")).toBeInTheDocument();
    // The secret is drawn once, as a secret, with its help: never also as a plain setting.
    expect(screen.getByTestId("secret-help-token")).toHaveTextContent(
      "a key of role `service`",
    );
    expect(screen.getAllByText("token")).toHaveLength(1);
  });
});
