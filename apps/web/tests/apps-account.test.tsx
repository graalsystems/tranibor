// SPDX-License-Identifier: Apache-2.0
/** What an extension asks a customer, and the line of attribution, on the account screen (S112-67). */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MyApp } from "@tranibor/contracts/api";

const router = { replace: vi.fn(), push: vi.fn() };
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/a/acme/north/account",
}));
vi.mock("@/components/apps/registry", () => ({ PhoneSettings: () => null }));

import { SignedApp } from "@/components/apps/shell/frame";
import { Account } from "@/components/apps/shell/account";
import { Logo } from "@/components/apps/shell/parts";

const ME: MyApp = {
  org: "acme",
  slug: "north",
  name: "Field desk",
  customer: "North workshop",
  partner: "Partner Ltd",
  language: "en",
  currency: "EUR",
  time_zone: "Europe/Paris",
  version: "1.0.0",
  digest: "d1",
  role: "owner",
  features: [],
  screens: [{ id: "today", title: "Today", tab: true, page: false, waiting: 0 }],
};
const ACCOUNT = {
  email: "owner@example.org",
  role: "owner",
  sessions: [],
  partner: { name: "Partner Ltd", people: [] },
  others: [],
  attribution: "Runs on Something",
  copies: [],
};
const QUESTION = {
  id: "ext:q1",
  title: "May Sam look?",
  text: "<b>Sam</b> asks to see your data.",
  yes: "Allow",
  no: "Refuse",
  asked_at: "2026-12-28T09:00:00Z",
  expires_at: "2026-12-30T09:00:00Z",
};

const BASE = "/api/v1/me/apps/acme/north";
let replies: Record<string, () => Response>;
let asked: { method: string; url: string; body?: string }[];
const json = (body: unknown, status = 200) => Response.json(body as object, { status });

beforeEach(() => {
  asked = [];
  replies = {
    [`GET ${BASE}`]: () => json(ME),
    [`GET ${BASE}/account`]: () => json(ACCOUNT),
    [`GET ${BASE}/questions`]: () => json({ items: [] }),
    [`GET ${BASE}/push-subscriptions`]: () => json({ public_key: null, items: [] }),
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      asked.push({ method, url, body: typeof init?.body === "string" ? init.body : undefined });
      return replies[`${method} ${url}`]?.() ?? json({ title: "Not found" }, 404);
    }),
  );
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const show = () =>
  render(
    <SignedApp org="acme" app="north">
      <Account />
    </SignedApp>,
  );
const ANSWER = `${BASE}/questions/ext%3Aq1`;

describe("questions on the account screen", () => {
  it("shows what is asked as plain text and sends the answer", async () => {
    let items = [QUESTION];
    replies[`GET ${BASE}/questions`] = () => json({ items });
    replies[`POST ${ANSWER}`] = () => {
      items = [];
      return new Response(null, { status: 204 });
    };
    show();
    expect(await screen.findByText("May Sam look?")).toBeInTheDocument();
    expect(screen.getByText("<b>Sam</b> asks to see your data.")).toBeInTheDocument();
    expect(screen.getByText(/^Answer before .*2026$/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    await waitFor(() => expect(screen.queryByText("May Sam look?")).toBeNull());
    expect(asked.find((r) => r.method === "POST")?.body).toBe(JSON.stringify({ choice: "yes" }));
  });

  it("says why an answer was refused, and keeps the question", async () => {
    replies[`GET ${BASE}/questions`] = () => json({ items: [QUESTION] });
    replies[`POST ${ANSWER}`] = () =>
      json({ title: "Conflict", detail: "This request was withdrawn.", code: "question_refused" }, 409);
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Refuse" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This request was withdrawn.");
    expect(screen.getByText("May Sam look?")).toBeInTheDocument();
  });

  it("shows nothing when nothing is asked", async () => {
    show();
    expect(await screen.findByText("Runs on Something")).toBeInTheDocument();
    await waitFor(() => expect(asked.some((r) => r.url === `${BASE}/questions`)).toBe(true));
    expect(screen.queryByText("Questions for you")).toBeNull();
  });

  it("has no line of attribution when the account carries none", async () => {
    replies[`GET ${BASE}/account`] = () => json({ ...ACCOUNT, attribution: null });
    show();
    expect(await screen.findByText("owner@example.org")).toBeInTheDocument();
    expect(screen.queryByText("Runs on Something")).toBeNull();
  });
});

describe("the logo", () => {
  it("is the app's own picture or one the platform serves, never another's", () => {
    const { container, rerender } = render(<Logo src="/api/v1/theme-assets/logo.svg" />);
    expect(container.querySelector("img")?.getAttribute("src")).toBe("/api/v1/theme-assets/logo.svg");
    for (const src of ["https://elsewhere.example/logo.png", "//elsewhere.example/api/v1/x", null]) {
      rerender(<Logo src={src} />);
      expect(container.querySelector("img")).toBeNull();
    }
  });
});
