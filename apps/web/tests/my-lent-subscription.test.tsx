import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MyLentSubscriptionCard } from "@/components/accounts/my-lent-subscription";
import { api, ApiError } from "@/lib/api";
import type { MyLentSubscriptionList } from "@/lib/types";

/**
 * My subscription, on My account (ADR 0297): a person lends their own subscription token to the platform's
 * executors for their own runs. Shown only where the route answers a list; pasted once, never shown again.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      myLentSubscriptions: vi.fn(),
      lendMySubscription: vi.fn(),
      withdrawMySubscription: vi.fn(),
    },
  };
});

// A made-up value, shaped like what `claude setup-token` prints.
const TOKEN = "sk-ant-oat01-" + "Lq4".repeat(30); // gitleaks:allow
const SINCE = "2026-12-13T09:00:00Z";

function mine(lent: boolean, open = true): MyLentSubscriptionList {
  return { open, items: [{ provider: "anthropic", lent, updated_at: lent ? SINCE : null }] };
}

/** The console's own defaults but for the delay: a retry, if one is asked, happens within the test. */
function wrap(organisations: string[] = ["acme"]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: 1, retryDelay: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MyLentSubscriptionCard organisations={organisations} />
    </QueryClientProvider>,
  );
}

const settle = () => new Promise((done) => setTimeout(done, 60));

describe("my subscription", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("says what it is and that I have not lent mine, where the route answers a list", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    wrap();
    const card = (await screen.findByRole("heading", { name: "My subscription" })).closest("section")!;
    expect(card.id).toBe("lent-subscription");
    expect(
      within(card).getByText(
        "Runs you are responsible for may run on the platform's own runners with your Claude subscription. Run `claude setup-token` on your machine and paste what it prints. The token is sealed, never shown again, used only for your own runs, and you can withdraw it here.",
      ),
    ).toBeTruthy();
    const row = within(card).getByTestId("lent-subscription-acme-anthropic");
    expect(within(row).getByText("Claude")).toBeTruthy();
    expect(within(row).getByText("Not lent")).toBeTruthy();
    expect(within(row).getByRole("button", { name: "Lend" })).toBeTruthy();
    expect(within(row).queryByRole("button", { name: "Withdraw" })).toBeNull();
    expect(api.myLentSubscriptions).toHaveBeenCalledWith("acme");
  });

  it("shows nothing where the deployment does not serve it, and does not ask again: a 404 is an answer", async () => {
    vi.mocked(api.myLentSubscriptions).mockRejectedValue(new ApiError(404, { title: "Not Found" }));
    wrap();
    await waitFor(() => expect(api.myLentSubscriptions).toHaveBeenCalledTimes(1));
    await settle();
    expect(api.myLentSubscriptions).toHaveBeenCalledTimes(1);
    expect(document.body.textContent).toBe("");
  });

  it("shows nothing, and no error, on any other failure, after one more try", async () => {
    vi.mocked(api.myLentSubscriptions).mockRejectedValue(new ApiError(503, { title: "Service Unavailable" }));
    wrap();
    await waitFor(() => expect(api.myLentSubscriptions).toHaveBeenCalledTimes(2));
    await settle();
    expect(api.myLentSubscriptions).toHaveBeenCalledTimes(2);
    expect(document.body.textContent).toBe("");
  });

  it("shows nothing for an answer that is no list, which is what the demo mode gives a route it does not serve", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue({} as never);
    wrap();
    await waitFor(() => expect(api.myLentSubscriptions).toHaveBeenCalledTimes(1));
    await settle();
    expect(document.body.textContent).toBe("");
  });

  it("pastes the token in a password box, sends it once, empties the box and says since when it is lent", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValueOnce(mine(false)).mockResolvedValue(mine(true));
    vi.mocked(api.lendMySubscription).mockResolvedValue({ provider: "anthropic", lent: true, updated_at: SINCE });
    wrap();
    const box = (await screen.findByLabelText("Token of your Claude subscription")) as HTMLInputElement;
    expect(box.type).toBe("password");
    expect(box.autocomplete).toBe("off");
    const lend = screen.getByRole("button", { name: "Lend" }) as HTMLButtonElement;
    expect(lend.disabled).toBe(true);
    // What a terminal's selection carries around the token is not part of it.
    fireEvent.change(box, { target: { value: `  ${TOKEN} ` } });
    fireEvent.click(lend);
    await waitFor(() => expect(api.lendMySubscription).toHaveBeenCalledWith("anthropic", "acme", TOKEN));
    expect(api.lendMySubscription).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("button", { name: "Replace" })).toBeTruthy();
    expect((screen.getByLabelText("Token of your Claude subscription") as HTMLInputElement).value).toBe("");
    expect(document.body.textContent).not.toContain(TOKEN);
    expect(document.body.innerHTML).not.toContain(TOKEN);
    expect(screen.getByText(/^Lent since /)).toBeTruthy();
    expect(screen.getByText("Sealed. It is not shown again.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Withdraw" })).toBeTruthy();
  });

  it("sends nothing for a box that holds only spaces", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    wrap();
    const box = await screen.findByLabelText("Token of your Claude subscription");
    fireEvent.change(box, { target: { value: "   " } });
    expect((screen.getByRole("button", { name: "Lend" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.submit(box.closest("form")!);
    await settle();
    expect(api.lendMySubscription).not.toHaveBeenCalled();
  });

  it("shows the API's refusal, and neither says it is sealed nor repeats what was pasted", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    vi.mocked(api.lendMySubscription).mockRejectedValue(new Error("not a `anthropic` subscription token"));
    wrap();
    fireEvent.change(await screen.findByLabelText("Token of your Claude subscription"), { target: { value: "sk-not-one" } });
    fireEvent.click(screen.getByRole("button", { name: "Lend" }));
    expect(await screen.findByText("not a `anthropic` subscription token")).toBeTruthy();
    expect(screen.queryByText("Sealed. It is not shown again.")).toBeNull();
    expect(document.body.textContent).not.toContain("sk-not-one");
    expect(screen.getByText("Not lent")).toBeTruthy();
  });

  it("withdraws mine only after a confirmation that says what follows", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValueOnce(mine(true)).mockResolvedValue(mine(false));
    vi.mocked(api.withdrawMySubscription).mockResolvedValue(undefined);
    wrap();
    fireEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
    expect(
      await screen.findByText(
        "Withdraw the Claude subscription you lent? No later run of yours starts on it.",
      ),
    ).toBeTruthy();
    expect(api.withdrawMySubscription).not.toHaveBeenCalled();
    const confirm = screen.getAllByRole("button", { name: "Withdraw" });
    fireEvent.click(confirm[confirm.length - 1]!);
    await waitFor(() => expect(api.withdrawMySubscription).toHaveBeenCalledWith("anthropic", "acme"));
    expect(await screen.findByText("Not lent")).toBeTruthy();
  });

  it("leaves only Withdraw where lending was turned off again, and goes once the last one is withdrawn", async () => {
    vi.mocked(api.myLentSubscriptions)
      .mockResolvedValueOnce(mine(true, false))
      .mockRejectedValue(new ApiError(404, { title: "Not Found" }));
    vi.mocked(api.withdrawMySubscription).mockResolvedValue(undefined);
    wrap();
    const row = await screen.findByTestId("lent-subscription-acme-anthropic");
    expect(
      within(row).getByText(
        "Lending is turned off on this deployment: the token is still sealed and no run starts on it. You can withdraw it.",
      ),
    ).toBeTruthy();
    expect(within(row).queryByLabelText("Token of your Claude subscription")).toBeNull();
    expect(within(row).queryByRole("button", { name: "Replace" })).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Withdraw" }));
    const confirm = await waitFor(() => {
      const found = screen.getAllByRole("button", { name: "Withdraw" });
      expect(screen.getByText(/^Withdraw the Claude subscription you lent\?/)).toBeTruthy();
      return found[found.length - 1]!;
    });
    fireEvent.click(confirm);
    await waitFor(() => expect(api.withdrawMySubscription).toHaveBeenCalledWith("anthropic", "acme"));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "My subscription" })).toBeNull());
  });

  it("has a row per organisation that answered, each named, and none for one that does not serve it", async () => {
    vi.mocked(api.myLentSubscriptions).mockImplementation(async (org: string) => {
      if (org === "umbrella") throw new ApiError(404, { title: "Not Found" });
      return mine(org === "acme");
    });
    wrap(["acme", "northwind", "umbrella"]);
    const acme = await screen.findByTestId("lent-subscription-acme-anthropic");
    const northwind = await screen.findByTestId("lent-subscription-northwind-anthropic");
    expect(within(acme).getByText("Claude (acme)")).toBeTruthy();
    expect(within(acme).getByText(/^Lent since /)).toBeTruthy();
    expect(within(northwind).getByText("Not lent")).toBeTruthy();
    expect(screen.queryByTestId("lent-subscription-umbrella-anthropic")).toBeNull();
    vi.mocked(api.lendMySubscription).mockResolvedValue({ provider: "anthropic", lent: true, updated_at: SINCE });
    fireEvent.change(within(northwind).getByLabelText("Token of your Claude (northwind) subscription"), { target: { value: TOKEN } });
    fireEvent.click(within(northwind).getByRole("button", { name: "Lend" }));
    await waitFor(() => expect(api.lendMySubscription).toHaveBeenCalledWith("anthropic", "northwind", TOKEN));
  });
});

describe("the client of a lent subscription", () => {
  it("asks the three routes of the contract, the organisation in the query and the value in the body only", async () => {
    const real = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const calls: Array<{ url: string; method: string; body: string | null }> = [];
    const fetched = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      calls.push({ url: String(input), method: init?.method ?? "GET", body: typeof init?.body === "string" ? init.body : null });
      const answer = init?.method === "DELETE" ? null : JSON.stringify(init?.method === "PUT" ? mine(true).items[0] : mine(false));
      return new Response(answer, { status: answer === null ? 204 : 200, headers: { "content-type": "application/json" } });
    });
    try {
      await real.api.myLentSubscriptions("acme corp");
      await real.api.lendMySubscription("anthropic", "acme", TOKEN);
      await real.api.withdrawMySubscription("anthropic", "acme");
    } finally {
      fetched.mockRestore();
    }
    expect(calls.map((call) => [call.method, call.url.replace(/^.*\/api\/v1/, "")])).toEqual([
      ["GET", "/me/lent-subscriptions?org=acme%20corp"],
      ["PUT", "/me/lent-subscriptions/anthropic?org=acme"],
      ["DELETE", "/me/lent-subscriptions/anthropic?org=acme"],
    ]);
    expect(calls.every((call) => !call.url.includes(TOKEN))).toBe(true);
    expect(calls[1]!.body).toBe(JSON.stringify({ value: TOKEN }));
  });
});
