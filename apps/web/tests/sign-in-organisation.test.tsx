// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * The sign-in asks for the organisation, then goes to its identity provider: the flow of the publisher's data
 * console's sign-in. An address typed in the same field still routes by its domain (ADR 0108); an empty field
 * is the instance's provider. The organisation typed is remembered, and the session opens on it once signed in
 * when the person is one of its members.
 */
let query = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => query, usePathname: () => "/" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      authMethods: vi.fn().mockResolvedValue({ posture: "organisation", door: null, methods: ["identity_provider"] }),
      me: vi.fn(),
      orgs: vi.fn(),
    },
  };
});

import LoginPage from "@/app/login/page";
import { ServedThemeProvider } from "@/components/served-theme";
import { api } from "@/lib/api";
import { ORG_COOKIE, ORG_STORAGE_KEY, rememberOrg } from "@/lib/remembered-org";
import { DEFAULT_SERVED_THEME } from "@/lib/served-theme";
import { SessionProvider, useSession } from "@/lib/session";
import { organisationSignIn } from "@/lib/sign-in";
import type { Org } from "@/lib/types";

function open(hostOrg: string | null = null) {
  render(
    <ServedThemeProvider initial={DEFAULT_SERVED_THEME} hostOrg={hostOrg}>
      <LoginPage />
    </ServedThemeProvider>,
  );
  return screen.getByLabelText("Organization") as HTMLInputElement;
}

function continued(): URL {
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(assign).toHaveBeenCalledOnce();
  return new URL(String(assign.mock.calls[0]?.[0]), "http://localhost:3000");
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  query = new URLSearchParams();
  window.localStorage.clear();
  document.cookie = `${ORG_COOKIE}=; Path=/; Max-Age=0`;
  document.body.innerHTML = "";
});

describe("where the organisation field leads", () => {
  const url = (value: string, implied?: string) => new URL(organisationSignIn("/inbox", value, implied).url, "http://x");

  it("an identifier: that organisation's provider, remembered", () => {
    const way = organisationSignIn("/inbox", "  Acme ", undefined);
    const target = new URL(way.url, "http://x");
    expect(target.pathname).toBe("/api/v1/auth/login");
    expect(target.searchParams.get("org")).toBe("acme");
    expect(target.searchParams.get("redirect_to")).toBe("/inbox");
    expect(target.searchParams.has("login_hint")).toBe(false);
    expect(way.remember).toBe("acme");
  });

  it("a value with an @: the login hint, with no organisation of its own", () => {
    const target = url("bob@acme.example");
    expect(target.searchParams.get("login_hint")).toBe("bob@acme.example");
    expect(target.searchParams.has("org")).toBe(false);
    expect(organisationSignIn("/", "bob@acme.example").remember).toBeNull();
    // With the organisation a sign-in link implies, as before.
    expect(url("bob@acme.example", "acme").searchParams.get("org")).toBe("acme");
  });

  it("nothing: the instance's provider, exactly as the secondary button", () => {
    expect(url("   ").searchParams.has("org")).toBe(false);
    expect(url("   ").searchParams.has("login_hint")).toBe(false);
    expect(organisationSignIn("/", "").remember).toBeNull();
  });

  it("an identifier that is not a slug is sent, never remembered", () => {
    const way = organisationSignIn("/", "a/b");
    expect(new URL(way.url, "http://x").searchParams.get("org")).toBe("a/b");
    expect(way.remember).toBeNull();
  });
});

describe("the sign-in page's organisation field", () => {
  it("is the page's one question, labelled and explained, with the instance's provider beside it", () => {
    const field = open();
    expect(screen.getByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByText("Sign in to your organization's workspace.")).toBeInTheDocument();
    expect(field).toHaveAttribute("placeholder", "e.g. acme");
    expect(field).toHaveAccessibleDescription("Identifier provided by your administrator.");
    expect(screen.getByRole("link", { name: "Continue with the identity provider" })).toBeInTheDocument();
    expect(
      screen.getByText("Single sign-on (SSO) with your organization's identity provider."),
    ).toBeInTheDocument();
  });

  it("sends a typed organisation as org=, and remembers it for after the sign-in", () => {
    query = new URLSearchParams({ next: "/inbox" });
    fireEvent.change(open(), { target: { value: "beta" } });
    const target = continued();
    expect(target.searchParams.get("org")).toBe("beta");
    expect(target.searchParams.get("redirect_to")).toBe("/inbox");
    expect(target.searchParams.has("login_hint")).toBe(false);
    expect(window.localStorage.getItem(ORG_STORAGE_KEY)).toBe("beta");
    expect(document.cookie).toContain(`${ORG_COOKIE}=beta`);
  });

  it("sends a typed address as login_hint, and remembers nothing", () => {
    fireEvent.change(open(), { target: { value: "bob@acme.example" } });
    const target = continued();
    expect(target.searchParams.get("login_hint")).toBe("bob@acme.example");
    expect(target.searchParams.has("org")).toBe(false);
    expect(window.localStorage.getItem(ORG_STORAGE_KEY)).toBeNull();
  });

  it("left empty, goes where the secondary button goes", () => {
    const field = open();
    expect(field.value).toBe("");
    const secondary = screen.getByRole("link", { name: "Continue with the identity provider" });
    expect(continued().toString()).toBe(new URL(secondary.getAttribute("href") ?? "", "http://localhost:3000").toString());
  });

  it("starts on the organisation this browser remembers", async () => {
    window.localStorage.setItem(ORG_STORAGE_KEY, "gamma");
    const field = open();
    await waitFor(() => expect(field.value).toBe("gamma"));
  });

  it("starts on the sign-in link's organisation before the remembered one", () => {
    window.localStorage.setItem(ORG_STORAGE_KEY, "gamma");
    query = new URLSearchParams({ org: "acme" });
    expect(open().value).toBe("acme");
  });

  it("on a host an organisation owns, holds that organisation and cannot be changed (ADR 0175)", () => {
    window.localStorage.setItem(ORG_STORAGE_KEY, "gamma");
    query = new URLSearchParams({ org: "someone-else" });
    const field = open("acme");
    expect(field.value).toBe("acme");
    expect(field).toHaveAttribute("readonly");
    expect(continued().searchParams.get("org")).toBe("acme");
  });
});

describe("after the sign-in, the session opens on the organisation typed", () => {
  const org = (slug: string) => ({ slug, name: slug, role: "contributor", currency: "EUR", aliases: [] }) as Org;

  function Probe() {
    return <p data-testid="current">{useSession().org}</p>;
  }

  async function signedInAs(...slugs: string[]) {
    vi.mocked(api.me).mockResolvedValue({ email: "a@b.c", memberships: [] } as never);
    vi.mocked(api.orgs).mockResolvedValue({
      items: slugs.map(org),
      meta: { has_more: false, next_cursor: null },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SessionProvider>
          <Probe />
        </SessionProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("current").textContent).not.toBe("default"));
    return screen.getByTestId("current").textContent;
  }

  it("when the person is one of its members", async () => {
    rememberOrg("beta");
    expect(await signedInAs("alpha", "beta")).toBe("beta");
  });

  it("and on the usual fallback, the first organisation, when they are not", async () => {
    rememberOrg("gamma");
    expect(await signedInAs("alpha", "beta")).toBe("alpha");
  });
});
