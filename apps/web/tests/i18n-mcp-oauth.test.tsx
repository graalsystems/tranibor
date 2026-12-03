// SPDX-License-Identifier: Apache-2.0
// The OAuth install fields of an MCP server, rendered in French (ADR 0241, ADR 0261). The expected
// texts are read from the French catalogue, so that no French is written here (ADR 0098), and each is
// checked to differ from English.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import {
  EMPTY_CONSENT,
  OAuthConsentFields,
} from "@/components/catalogue/oauth-consent-fields";
import { api } from "@/lib/api";
import { loadCatalogue, LOCALE_KEY, setLocale, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import type { McpServerProbe } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, probeMcpServer: vi.fn() } };
});

type Key = keyof typeof en;
/** The French text of a key, checked first to be a translation and not the English repeated. */
function translated(key: Key, values?: Record<string, string>): string {
  expect([key, fr[key]]).not.toEqual([key, en[key]]);
  return translate("fr", key, values);
}

const SERVER = "https://auth.notion.test";

function probe(dynamic: boolean): McpServerProbe {
  return {
    url: "https://mcp.notion.com/mcp",
    host: "mcp.notion.com",
    suggested_name: "notion",
    auth: "oauth",
    egress: "unknown",
    per_person_sign_in: true,
    oauth: {
      resource: "https://mcp.notion.com/mcp",
      authorization_server: SERVER,
      authorization_endpoint: `${SERVER}/authorize`,
      token_endpoint: `${SERVER}/token`,
      registration_endpoint: dynamic ? `${SERVER}/register` : null,
      revocation_endpoint: null,
      scopes: ["read"],
      pkce: true,
      dynamic_registration: dynamic,
      redirect_uri: "https://tranibor.test/api/v1/me/connected-accounts/callback",
      problem: null,
    },
  };
}

function fields() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OAuthConsentFields
        org="acme"
        url="https://mcp.notion.com/mcp"
        draft={EMPTY_CONSENT}
        onChange={() => undefined}
      />
    </QueryClientProvider>,
  );
}

beforeAll(async () => {
  await loadCatalogue("fr");
});
beforeEach(() => setLocale("fr"));
afterEach(() => {
  setLocale("en");
  window.localStorage.removeItem(LOCALE_KEY);
});

describe("an OAuth MCP server's install fields, in French (ADR 0241)", () => {
  it("say who signs in, where, and that the platform registers itself", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(probe(true));
    fields();
    expect(screen.getByText(translated("assistants.mcp.oauth.title"))).toBeInTheDocument();
    expect(screen.getByText(translated("assistants.mcp.oauth.intro"))).toBeInTheDocument();
    expect(
      await screen.findByText(translated("assistants.mcp.oauth.registers", { server: SERVER })),
    ).toBeInTheDocument();
    expect(screen.getByText(translated("assistants.mcp.oauth.advanced"))).toBeInTheDocument();
  });

  it("without a registration, label the fields typed by hand in French", async () => {
    vi.mocked(api.probeMcpServer).mockResolvedValue(probe(false));
    fields();
    expect(
      await screen.findByText(translated("assistants.mcp.oauth.byHand", { server: SERVER })),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(translated("assistants.mcp.oauth.clientId"))).toBeInTheDocument();
    expect(screen.getByLabelText(translated("assistants.mcp.oauth.tokenEndpoint"))).toBeInTheDocument();
    expect(screen.getByText(translated("assistants.mcp.oauth.summaryManual"))).toBeInTheDocument();
  });
});
