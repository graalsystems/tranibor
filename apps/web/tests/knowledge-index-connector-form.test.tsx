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

async function declare(types: unknown) {
  vi.mocked(api.connectorTypes).mockResolvedValue(types as never);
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
}

describe("the form of the knowledge-index connector (ADR 0291)", () => {
  it("draws its address and tenant with their help, and says what the token must be", async () => {
    await declare([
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
            tenant: {
              type: "string",
              description:
                "the index's tenant. The token below must be a key of role `service`",
            },
          },
        },
      },
    ]);
    expect(
      await screen.findByText("the address of the index's HTTP API"),
    ).toBeInTheDocument();
    // The type's schema as the platform declares it: the secret is not among the settings, and what
    // the token must be is said next to the tenant, right above the token's own line.
    expect(
      screen.getByText(/The token below must be a key of role `service`/),
    ).toBeInTheDocument();
    expect(screen.getAllByText("token")).toHaveLength(1);
  });

  it("a type that lists a secret among its properties has it drawn once, as a secret, with its help", async () => {
    await declare([
      {
        kind: "knowledge-index",
        type: "ecphoria",
        display: "A type declared by a plugin",
        capabilities: ["knowledge-index"],
        secret_fields: ["token"],
        config_schema: {
          type: "object",
          properties: {
            base_url: { type: "string", format: "uri" },
            token: {
              type: "string",
              title: "token",
              "x-help": "what this secret must be",
            },
          },
        },
      },
    ]);
    expect(await screen.findByTestId("secret-help-token")).toHaveTextContent(
      "what this secret must be",
    );
    // Never also as a plain setting.
    expect(screen.getAllByText("token")).toHaveLength(1);
  });
});
