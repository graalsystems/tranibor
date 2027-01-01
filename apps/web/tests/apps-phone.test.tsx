// SPDX-License-Identifier: Apache-2.0
/**
 * The phone application around the pages of an app (S112-54): the bridge it gives them, what the account
 * screen then shows, who signs in, and the file that lets a link open the application.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/a/acme/north/s" }));

import { GET } from "@/app/.well-known/assetlinks.json/route";
import { PhoneSettings } from "@/components/apps/phone-settings";
import { SignIn } from "@/components/apps/shell/sign-in";
import { AppMessagesProvider } from "@/lib/apps/i18n";
import { phone } from "@/lib/apps/native";

type Sent = { id: number; type: string } & Record<string, unknown>;
let sent: Sent[];
let answer: (message: Sent) => Record<string, unknown>;

/** The object `addWebMessageListener` puts in the page, as the phone would answer. */
function inThePhone() {
  const bridge = {
    onmessage: null as ((event: { data: string }) => void) | null,
    postMessage(text: string) {
      const message = JSON.parse(text) as Sent;
      sent.push(message);
      queueMicrotask(() => bridge.onmessage?.({ data: JSON.stringify({ id: message.id, ok: true, ...answer(message) }) }));
    },
  };
  vi.stubGlobal("traniborPhone", bridge);
}

const HELLO = {
  build: "store",
  version: "0.1.0",
  messages_and_calls: false,
  notifications: { permission: "ask", push: false, every_minutes: 15 },
};
const ME = { org: "acme", slug: "north", language: "en" } as never;

const PUBLIC = { name: "Field desk", customer: "North workshop", partner: "Partner Ltd", language: "en" };
let asked: string[];

beforeEach(() => {
  sent = [];
  asked = [];
  answer = () => HELLO;
  router.replace.mockReset();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      asked.push(`${init?.method ?? "GET"} ${url}`);
      if (url.endsWith("/sign-in-codes")) return new Response(null, { status: 202 });
      return Response.json(PUBLIC);
    }),
  );
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const inEnglish = (children: React.ReactNode) => <AppMessagesProvider language="en">{children}</AppMessagesProvider>;

describe("the bridge", () => {
  it("is null in a browser", () => {
    expect(phone()).toBeNull();
  });

  it("asks and reads the answer of the same message", async () => {
    inThePhone();
    answer = (message) => ({ ...HELLO, version: `for ${message.id}` });
    const [one, two] = await Promise.all([phone()!.hello(), phone()!.hello()]);
    expect([one.version, two.version]).toEqual([`for ${sent[0]!.id}`, `for ${sent[1]!.id}`]);
    expect(sent.map((m) => m.type)).toEqual(["hello", "hello"]);
  });

  it("turns a refusal into the error the screens read", async () => {
    inThePhone();
    answer = () => ({ ok: false, status: 422, code: "code_not_usable" });
    await expect(phone()!.signIn("acme", "north", "a@example.org", "123456")).rejects.toMatchObject({
      status: 422,
      problem: { code: "code_not_usable" },
    });
  });
});

describe("messages and calls on the account screen", () => {
  it("shows nothing in a browser", () => {
    const { container } = render(inEnglish(<PhoneSettings org="acme" app={ME} />));
    expect(container).toBeEmptyDOMElement();
  });

  it("shows, in the store build, that nothing is read, and the delay of notifications", async () => {
    inThePhone();
    render(inEnglish(<PhoneSettings org="acme" app={ME} />));
    expect(await screen.findByRole("heading", { name: "Messages and calls" })).toBeInTheDocument();
    expect(screen.getByText(/reads neither your messages nor your calls/)).toBeInTheDocument();
    expect(screen.getByText(/every 15 minutes/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Choose what leaves this phone" })).toBeNull();
  });

  it("asks the permission on the person's press, and draws the answer", async () => {
    inThePhone();
    answer = (message) =>
      message.type === "ask-permission"
        ? { notifications: { permission: "granted", push: true, every_minutes: 15 } }
        : HELLO;
    render(inEnglish(<PhoneSettings org="acme" app={ME} />));
    fireEvent.click(await screen.findByRole("button", { name: "Turn on notifications" }));
    expect(await screen.findByText(/as soon as something waits/)).toBeInTheDocument();
    expect(sent.map((m) => m.type)).toEqual(["hello", "ask-permission"]);
    expect(sent[1]).toMatchObject({ permission: "notifications" });
  });

  it("opens the phone's screen where the build reads messages", async () => {
    inThePhone();
    answer = () => ({ ...HELLO, build: "direct", messages_and_calls: true });
    render(inEnglish(<PhoneSettings org="acme" app={ME} />));
    fireEvent.click(await screen.findByRole("button", { name: "Choose what leaves this phone" }));
    await waitFor(() => expect(sent.map((m) => m.type)).toEqual(["hello", "settings"]));
    expect(sent[1]).toMatchObject({ screen: "messages" });
  });
});

describe("signing in inside the phone", () => {
  const type = async () => {
    fireEvent.change(await screen.findByRole("textbox"), { target: { value: "owner@example.org" } });
    fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    fireEvent.change(await screen.findByLabelText("The six digits"), { target: { value: "123456" } });
  };

  it("hands the code to the application, which keeps the session: the page opens none", async () => {
    inThePhone();
    answer = () => ({});
    render(<SignIn org="acme" app="north" />);
    await type();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/a/acme/north/s"));
    expect(sent).toEqual([
      expect.objectContaining({ type: "sign-in", org: "acme", app: "north", email: "owner@example.org", code: "123456" }),
    ]);
    expect(asked).not.toContain("POST /api/v1/public/apps/acme/north/sign-in");
  });
});

describe("assetlinks.json", () => {
  const PRINT = Array.from({ length: 32 }, (_, i) => i.toString(16).padStart(2, "0").toUpperCase()).join(":");

  it("is not there without the certificate, or with something else in its place", () => {
    vi.stubEnv("TRANIBOR_PHONE_CERT_SHA256", "");
    expect(GET().status).toBe(404);
    vi.stubEnv("TRANIBOR_PHONE_CERT_SHA256", "not a fingerprint");
    expect(GET().status).toBe(404);
  });

  it("names the application and its certificates, written with colons or without", async () => {
    vi.stubEnv("TRANIBOR_PHONE_CERT_SHA256", `${PRINT.replaceAll(":", "").toLowerCase()}, ${PRINT}`);
    const response = GET();
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("application/json");
    expect(await response.json()).toEqual([
      {
        relation: ["delegate_permission/common.handle_all_urls"],
        target: {
          namespace: "android_app",
          package_name: "systems.graal.tranibor.phone",
          sha256_cert_fingerprints: [PRINT, PRINT],
        },
      },
    ]);
  });
});
