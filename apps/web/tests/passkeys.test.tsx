import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PasskeysPage from "@/app/account/passkeys/page";
import LoginPage from "@/app/login/page";
import { ServedThemeProvider } from "@/components/served-theme";
import { api, ApiError, request } from "@/lib/api";
import {
  asksForPasskey,
  creationOptions,
  credentialJson,
  fromBase64url,
  PASSKEY_REAUTH,
  requestOptions,
  toBase64url,
} from "@/lib/passkeys";
import { DEFAULT_SERVED_THEME } from "@/lib/served-theme";
import type { AuthMethods, Passkey } from "@/lib/types";

/**
 * Passkeys on a personal installation's relay door (ADR 0228 §4, S87-14). My account › Passkeys registers one
 * through `navigator.credentials.create`, lists them and removes one; the relay door's sign-in page signs in,
 * or re-authenticates after a step-up, through `navigator.credentials.get`; a step-up that names the passkey
 * comes back to that page instead of the identity provider. What passes between the API's JSON and WebAuthn's
 * buffers is converted here when the browser does not do it itself.
 */
let search = new URLSearchParams();
vi.mock("next/navigation", () => ({ useSearchParams: () => search, usePathname: () => "/account/passkeys" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      authMethods: vi.fn(),
      listMyPasskeys: vi.fn(),
      startMyPasskeyRegistration: vi.fn(),
      registerMyPasskey: vi.fn(),
      deleteMyPasskey: vi.fn(),
      startPasskeySignIn: vi.fn(),
      signInWithPasskey: vi.fn(),
    },
  };
});

const RELAY: AuthMethods = { posture: "personal", door: "relay", methods: ["device_pairing", "passkey"] };
const LOOPBACK: AuthMethods = { posture: "personal", door: "loopback", methods: ["owner"] };
const MINE: Passkey = { id: "pk-1", name: "my phone", created_at: "2026-11-27T10:00:00Z", last_used_at: null };
const bytes = (...values: number[]) => new Uint8Array(values).buffer;

/** What a browser's WebAuthn would answer, without `toJSON` (an older browser). */
function attestation(): PublicKeyCredential {
  return {
    id: toBase64url(bytes(1, 2, 3)),
    rawId: bytes(1, 2, 3),
    type: "public-key",
    authenticatorAttachment: "platform",
    getClientExtensionResults: () => ({}),
    response: {
      clientDataJSON: bytes(123, 125),
      attestationObject: bytes(0xa0),
      getTransports: () => ["internal", "hybrid"],
    },
  } as unknown as PublicKeyCredential;
}

function assertion(): PublicKeyCredential {
  return {
    id: toBase64url(bytes(1, 2, 3)),
    rawId: bytes(1, 2, 3),
    type: "public-key",
    authenticatorAttachment: "platform",
    getClientExtensionResults: () => ({}),
    response: {
      clientDataJSON: bytes(123, 125),
      authenticatorData: bytes(9, 9),
      signature: bytes(48, 1),
      userHandle: bytes(117),
    },
  } as unknown as PublicKeyCredential;
}

function webauthn() {
  const create = vi.fn().mockResolvedValue(attestation());
  const get = vi.fn().mockResolvedValue(assertion());
  vi.stubGlobal("PublicKeyCredential", class {});
  Object.defineProperty(navigator, "credentials", { value: { create, get }, configurable: true });
  return { create, get };
}

function at(address: string) {
  const url = new URL(address, "https://me.relay.example");
  const assign = vi.fn();
  vi.stubGlobal("location", {
    pathname: url.pathname,
    search: url.search,
    hash: url.hash,
    origin: url.origin,
    hostname: url.hostname,
    assign,
    replace: vi.fn(),
  });
  search = url.searchParams;
  return { assign };
}

function withQueries(children: ReactNode) {
  return (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {children}
    </QueryClientProvider>
  );
}

beforeEach(() => {
  for (const mock of Object.values(api)) if (vi.isMockFunction(mock)) mock.mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("WebAuthn's JSON and buffers", () => {
  it("writes and reads base64url without padding", () => {
    expect(toBase64url(bytes(0xfb, 0xff, 0xfe))).toBe("-__-");
    expect([...new Uint8Array(fromBase64url("-__-"))]).toEqual([0xfb, 0xff, 0xfe]);
    expect([...new Uint8Array(fromBase64url("AQID"))]).toEqual([1, 2, 3]);
  });

  it("decodes the creation options' challenge, user handle and excluded credentials", () => {
    const options = creationOptions({
      rp: { id: "me.relay.example", name: "Choregos" },
      user: { id: "dQ", name: "me@home.test", displayName: "me" },
      challenge: "AQID",
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      excludeCredentials: [{ id: "BAU", type: "public-key", transports: ["internal"] }],
      authenticatorSelection: { residentKey: "required", userVerification: "required" },
    });
    expect([...new Uint8Array(options.challenge as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect([...new Uint8Array(options.user.id as ArrayBuffer)]).toEqual([117]);
    expect([...new Uint8Array(options.excludeCredentials![0]!.id as ArrayBuffer)]).toEqual([4, 5]);
    expect(options.rp.id).toBe("me.relay.example");
    expect(options.authenticatorSelection?.userVerification).toBe("required");
  });

  it("decodes the request options' challenge", () => {
    const options = requestOptions({ challenge: "AQID", rpId: "me.relay.example", userVerification: "required" });
    expect([...new Uint8Array(options.challenge as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect(options.rpId).toBe("me.relay.example");
  });

  it("uses the browser's own parsers when it has them", () => {
    const parsed = { challenge: bytes(7) } as PublicKeyCredentialRequestOptions;
    vi.stubGlobal("PublicKeyCredential", { parseRequestOptionsFromJSON: vi.fn().mockReturnValue(parsed) });
    expect(requestOptions({ challenge: "AQID" })).toBe(parsed);
  });

  it("writes a registration and an assertion as `toJSON()` would", () => {
    expect(credentialJson(attestation())).toEqual({
      id: "AQID",
      rawId: "AQID",
      type: "public-key",
      authenticatorAttachment: "platform",
      clientExtensionResults: {},
      response: { clientDataJSON: "e30", attestationObject: "oA", transports: ["internal", "hybrid"] },
    });
    expect(credentialJson(assertion())).toMatchObject({
      rawId: "AQID",
      response: { clientDataJSON: "e30", authenticatorData: "CQk", signature: "MAE", userHandle: "dQ" },
    });
    const own = { toJSON: () => ({ id: "native" }) } as unknown as PublicKeyCredential;
    expect(credentialJson(own)).toEqual({ id: "native" });
  });

  it("knows a step-up that names the passkey", () => {
    expect(asksForPasskey({ errors: [{ error: "step_up_required", reauth: PASSKEY_REAUTH }] })).toBe(true);
    expect(asksForPasskey({ errors: [{ error: "step_up_required", reauth: "GET /api/v1/auth/login?reauth=1" }] })).toBe(
      false,
    );
    expect(asksForPasskey({ errors: [] })).toBe(false);
  });
});

describe("My account › Passkeys", () => {
  it("registers a passkey through the browser's dialogue, on the relay door", async () => {
    const { create } = webauthn();
    vi.mocked(api.authMethods).mockResolvedValue(RELAY);
    vi.mocked(api.listMyPasskeys).mockResolvedValueOnce({ items: [] }).mockResolvedValue({ items: [MINE] });
    vi.mocked(api.startMyPasskeyRegistration).mockResolvedValue({
      public_key: {
        rp: { id: "me.relay.example", name: "Choregos" },
        user: { id: "dQ", name: "me@home.test", displayName: "me" },
        challenge: "AQID",
        pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      },
    });
    vi.mocked(api.registerMyPasskey).mockResolvedValue(MINE);
    render(withQueries(<PasskeysPage />));
    expect(await screen.findByText("No passkey yet.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Passkey name"), { target: { value: "  my phone " } });
    fireEvent.click(screen.getByRole("button", { name: "Add a passkey" }));
    expect(await screen.findByRole("status")).toBeTruthy();
    const publicKey = (create.mock.calls[0]![0] as CredentialCreationOptions).publicKey!;
    expect([...new Uint8Array(publicKey.challenge as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect(api.registerMyPasskey).toHaveBeenCalledWith(
      "my phone",
      expect.objectContaining({ rawId: "AQID", response: expect.objectContaining({ attestationObject: "oA" }) }),
    );
    const list = await screen.findByRole("list", { name: "Your passkeys" });
    expect(await within(list).findByText("my phone")).toBeTruthy();
  });

  it("says why a registration stopped", async () => {
    const { create } = webauthn();
    create.mockRejectedValue(new DOMException("cancelled", "NotAllowedError"));
    vi.mocked(api.authMethods).mockResolvedValue(RELAY);
    vi.mocked(api.listMyPasskeys).mockResolvedValue({ items: [] });
    vi.mocked(api.startMyPasskeyRegistration).mockResolvedValue({ public_key: { challenge: "AQID", user: { id: "dQ" } } });
    render(withQueries(<PasskeysPage />));
    fireEvent.change(await screen.findByLabelText("Passkey name"), { target: { value: "phone" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a passkey" }));
    expect(await screen.findByText(/cancelled or timed out/)).toBeTruthy();
    expect(api.registerMyPasskey).not.toHaveBeenCalled();
  });

  it("on the computer, lists and removes passkeys, and says where one is added", async () => {
    vi.mocked(api.authMethods).mockResolvedValue(LOOPBACK);
    vi.mocked(api.listMyPasskeys).mockResolvedValueOnce({ items: [MINE] }).mockResolvedValue({ items: [] });
    vi.mocked(api.deleteMyPasskey).mockResolvedValue(undefined);
    render(withQueries(<PasskeysPage />));
    expect(await screen.findByTestId("passkey-elsewhere")).toBeTruthy();
    expect(screen.queryByLabelText("Passkey name")).toBeNull();
    const row = await screen.findByTestId("passkey");
    expect(row.textContent).toContain("not used yet");
    fireEvent.click(within(row).getByRole("button", { name: "Remove" }));
    fireEvent.click(await screen.findByRole("button", { name: "Remove the passkey" }));
    await waitFor(() => expect(api.deleteMyPasskey).toHaveBeenCalledWith("pk-1"));
    expect(await screen.findByText("No passkey yet.")).toBeTruthy();
  });

  it("says an organisation's installation has no passkeys", async () => {
    vi.mocked(api.authMethods).mockResolvedValue({ posture: "organisation", door: null, methods: ["identity_provider"] });
    render(withQueries(<PasskeysPage />));
    expect(await screen.findByText(/signs in through its identity provider/)).toBeTruthy();
    expect(api.listMyPasskeys).not.toHaveBeenCalled();
  });
});

describe("the relay door's sign-in page", () => {
  function show(methods: AuthMethods) {
    vi.mocked(api.authMethods).mockResolvedValue(methods);
    render(
      <ServedThemeProvider initial={DEFAULT_SERVED_THEME} hostOrg={null}>
        <LoginPage />
      </ServedThemeProvider>,
    );
  }

  it("signs in with a passkey, then goes where the person was going", async () => {
    const { get } = webauthn();
    const { assign } = at("/login?next=%2Fwork");
    vi.mocked(api.startPasskeySignIn).mockResolvedValue({
      public_key: { challenge: "AQID", rpId: "me.relay.example", userVerification: "required" },
    });
    vi.mocked(api.signInWithPasskey).mockResolvedValue(undefined);
    show(RELAY);
    fireEvent.click(await screen.findByRole("button", { name: "Sign in with a passkey" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/work"));
    const publicKey = (get.mock.calls[0]![0] as CredentialRequestOptions).publicKey!;
    expect([...new Uint8Array(publicKey.challenge as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect(api.signInWithPasskey).toHaveBeenCalledWith(expect.objectContaining({ rawId: "AQID" }));
    // A phone without a passkey yet still reads how to pair it.
    expect(screen.getByText(/No passkey on this device yet\?/)).toBeTruthy();
  });

  it("asks to confirm with the passkey after a step-up, and goes back", async () => {
    webauthn();
    const { assign } = at("/login?reauth=passkey&next=%2Fprojects%2Fp1%2Factions");
    vi.mocked(api.startPasskeySignIn).mockResolvedValue({ public_key: { challenge: "AQID" } });
    vi.mocked(api.signInWithPasskey).mockResolvedValue(undefined);
    show(RELAY);
    expect(await screen.findByText("Confirm it is you")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Confirm with a passkey" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/projects/p1/actions"));
  });

  it("shows a refused assertion, and stays", async () => {
    webauthn();
    const { assign } = at("/login");
    vi.mocked(api.startPasskeySignIn).mockResolvedValue({ public_key: { challenge: "AQID" } });
    vi.mocked(api.signInWithPasskey).mockRejectedValue(
      new ApiError(401, { title: "Not authenticated", detail: "this passkey did not sign you in" }),
    );
    show(RELAY);
    fireEvent.click(await screen.findByRole("button", { name: "Sign in with a passkey" }));
    expect(await screen.findByText(/this passkey did not sign you in/)).toBeTruthy();
    expect(assign).not.toHaveBeenCalled();
  });

  it("offers no passkey on the computer", async () => {
    at("/login");
    show(LOOPBACK);
    expect(await screen.findByText("choregos local open")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Sign in with a passkey" })).toBeNull();
  });
});

describe("a step-up through the relay", () => {
  it("goes to the passkey's confirmation, not to the identity provider", async () => {
    const { assign } = at("/projects/p1/actions?tab=pending");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ title: "Authentication too old", errors: [{ error: "step_up_required", reauth: PASSKEY_REAUTH }] }),
          { status: 401 },
        ),
      ),
    );
    await expect(request("/projects/p1/actions/a1/decision", { method: "POST" })).rejects.toMatchObject({ status: 401 });
    expect(assign).toHaveBeenCalledWith(
      "https://me.relay.example/login?reauth=passkey&next=%2Fprojects%2Fp1%2Factions%3Ftab%3Dpending",
    );
  });

  it("keeps the identity provider's re-authentication elsewhere", async () => {
    const { assign } = at("/projects/p1");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({ errors: [{ error: "step_up_required", reauth: "GET /api/v1/auth/login?reauth=1" }] }),
          { status: 401 },
        ),
      ),
    );
    await expect(request("/x", { method: "POST" })).rejects.toMatchObject({ status: 401 });
    expect(String(assign.mock.calls[0]![0])).toContain("/api/v1/auth/login?redirect_to=%2Fprojects%2Fp1&reauth=1");
  });
});

describe("the passkeys' calls", () => {
  it("posts the sign-in's options and assertion without a redirect, and the account's calls through `request`", async () => {
    const { api: real } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const { assign } = at("/login");
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ public_key: { challenge: "AQID" } }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ title: "Not authenticated" }), { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ items: [MINE] }), { status: 200 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetch);
    await expect(real.startPasskeySignIn()).resolves.toEqual({ public_key: { challenge: "AQID" } });
    await expect(real.signInWithPasskey({ id: "AQID" })).rejects.toMatchObject({ status: 401 });
    await expect(real.listMyPasskeys()).resolves.toEqual({ items: [MINE] });
    await expect(real.deleteMyPasskey("pk/1")).resolves.toBeUndefined();
    const calls = fetch.mock.calls as [string, RequestInit][];
    expect(calls.map(([url, init]) => [url, init.method ?? "GET"])).toEqual([
      ["/api/v1/auth/passkey/options", "POST"],
      ["/api/v1/auth/passkey", "POST"],
      ["/api/v1/me/passkeys", "GET"],
      ["/api/v1/me/passkeys/pk%2F1", "DELETE"],
    ]);
    expect(calls[1]?.[1]).toMatchObject({ credentials: "include", body: JSON.stringify({ credential: { id: "AQID" } }) });
    // A refused assertion is the page's to show: it does not send the person to /login.
    expect(assign).not.toHaveBeenCalled();
  });
});
