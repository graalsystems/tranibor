// SPDX-License-Identifier: Apache-2.0
/**
 * `/a/{org}/{app}/phone` (S112-57): what the phone application adds, how to install it and where this server's
 * file is, or that it offers none; and what the application says when its own version is behind.
 */
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useParams: () => ({ org: "acme", app: "north" }) }));

import PhonePage from "@/app/a/[org]/[app]/phone/page";
import { PhoneSettings } from "@/components/apps/phone-settings";
import { AppMessagesProvider } from "@/lib/apps/i18n";
import { olderThan } from "@/lib/apps/native";

const APP = { name: "Field desk", customer: "North workshop", partner: "Partner Ltd", language: "en", look: {} };
const FILE = { url: "https://files.example.com/phone-1.2.3.apk", sha256: "0f".repeat(32), version: "1.2.3" };

function serve(app: Record<string, unknown>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json(app)),
  );
}

function inThePhone(version: string) {
  const bridge = {
    onmessage: null as ((event: { data: string }) => void) | null,
    postMessage(text: string) {
      const { id } = JSON.parse(text) as { id: number };
      const hello = {
        id,
        ok: true,
        build: "direct",
        version,
        messages_and_calls: false,
        notifications: { permission: "granted", push: true, every_minutes: 15 },
      };
      queueMicrotask(() => bridge.onmessage?.({ data: JSON.stringify(hello) }));
    },
  };
  vi.stubGlobal("traniborPhone", bridge);
}

afterEach(() => vi.unstubAllGlobals());

describe("the page of the phone application", () => {
  it("gives the file of this server, its version, its digest and how to install it", async () => {
    serve({ ...APP, phone: FILE });
    render(<PhonePage />);
    const link = await screen.findByRole("link", { name: "Download the application (version 1.2.3)" });
    expect(link).toHaveAttribute("href", FILE.url);
    expect(screen.getByText(FILE.sha256)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What the application adds" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Install it on this phone" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Or have it installed for you" })).toBeInTheDocument();
    expect(screen.getByText(/Allow restricted settings/)).toBeInTheDocument();
  });

  it("says that a server with no file offers no application, and shows no link", async () => {
    serve(APP);
    render(<PhonePage />);
    expect(await screen.findByText("This server offers no application.")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByText(/Allow restricted settings/)).toBeNull();
  });
});

describe("a newer application", () => {
  it("compares versions by their numbers", () => {
    expect(olderThan("0.34.9", "0.34.10")).toBe(true);
    expect(olderThan("0.34.10", "0.34.10")).toBe(false);
    expect(olderThan("1.0.0", "0.34.10")).toBe(false);
    expect(olderThan("1.2.3", "1.2.3-rc1")).toBe(false);
    expect(olderThan("debug", "1.2.3")).toBe(false);
  });

  const settings = () =>
    render(
      <AppMessagesProvider language="en">
        <PhoneSettings org="acme" app={{ slug: "north" } as never} />
      </AppMessagesProvider>,
    );

  it("is said by the application, which downloads nothing", async () => {
    serve({ ...APP, phone: FILE });
    inThePhone("1.2.0");
    settings();
    const link = await screen.findByRole("link", { name: "See how to install it" });
    expect(link).toHaveAttribute("href", "/a/acme/north/phone");
    expect(screen.getByText("A newer version of the application is out: 1.2.3.")).toBeInTheDocument();
    expect(vi.mocked(fetch).mock.calls.map(([url]) => String(url))).not.toContain(FILE.url);
  });

  it("is not said when the application is up to date", async () => {
    serve({ ...APP, phone: FILE });
    inThePhone("1.2.3");
    settings();
    await screen.findByText("This phone notifies you as soon as something waits.");
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(screen.queryByRole("link")).toBeNull();
  });
});
