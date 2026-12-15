import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MyLentSubscriptionCard } from "@/components/accounts/my-lent-subscription";
import { api, ApiError } from "@/lib/api";
import type { LentSubscriptionChoice, MyLentSubscription, MyLentSubscriptionList } from "@/lib/types";

/**
 * My AI accounts, on My account (ADR 0297, ADR 0303): a person lends their own subscription token to the platform's
 * executors for their own runs. Shown only where the route answers a list; pasted once, never shown again.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      allProjects: vi.fn(),
      myLentSubscriptions: vi.fn(),
      lendMySubscription: vi.fn(),
      chooseMyLentSubscription: vi.fn(),
      withdrawMySubscription: vi.fn(),
    },
  };
});

// A made-up value, shaped like what `claude setup-token` prints.
const TOKEN = "sk-ant-oat01-" + "Lq4".repeat(30); // gitleaks:allow
const SINCE = "2026-12-13T09:00:00Z";

function mine(lent: boolean, open = true, more: Partial<MyLentSubscription> = {}): MyLentSubscriptionList {
  return { open, items: [{ provider: "anthropic", lent, updated_at: lent ? SINCE : null, ...more }] };
}

/** What a client that chose nothing sends: my personal space, and ask me when it stops. */
const NARROWEST: LentSubscriptionChoice = { serves: "personal", projects: [], on_stop: "ask" };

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

describe("my AI accounts", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("says what it is and that I have not lent mine, where the route answers a list", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    wrap();
    const card = (await screen.findByRole("heading", { name: "My AI accounts" })).closest("section")!;
    expect(card.id).toBe("lent-subscription");
    expect(
      within(card).getByText(
        "Connect your Claude subscription: the platform uses it for your own runs, on its own runners, and for nobody else's. Run `claude setup-token` on your machine and paste what it prints. These runs call Claude directly: the platform neither masks secrets or personal data in them nor counts their spend. The token is sealed and never shown again; you can withdraw it here.",
      ),
    ).toBeTruthy();
    const row = within(card).getByTestId("lent-subscription-acme-anthropic");
    expect(within(row).getByText("Claude")).toBeTruthy();
    expect(within(row).getByText("Not connected")).toBeTruthy();
    expect(within(row).getByRole("button", { name: "Connect" })).toBeTruthy();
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
    const lend = screen.getByRole("button", { name: "Connect" }) as HTMLButtonElement;
    expect(lend.disabled).toBe(true);
    // What a terminal's selection carries around the token is not part of it.
    fireEvent.change(box, { target: { value: `  ${TOKEN} ` } });
    fireEvent.click(lend);
    await waitFor(() => expect(api.lendMySubscription).toHaveBeenCalledWith("anthropic", "acme", TOKEN, NARROWEST));
    expect(api.lendMySubscription).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("button", { name: "Replace" })).toBeTruthy();
    expect((screen.getByLabelText("Token of your Claude subscription") as HTMLInputElement).value).toBe("");
    expect(document.body.textContent).not.toContain(TOKEN);
    expect(document.body.innerHTML).not.toContain(TOKEN);
    expect(screen.getByText(/^Connected since /)).toBeTruthy();
    expect(screen.getByText("Sealed. It is not shown again.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Withdraw" })).toBeTruthy();
  });

  it("sends nothing for a box that holds only spaces", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    wrap();
    const box = await screen.findByLabelText("Token of your Claude subscription");
    fireEvent.change(box, { target: { value: "   " } });
    expect((screen.getByRole("button", { name: "Connect" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.submit(box.closest("form")!);
    await settle();
    expect(api.lendMySubscription).not.toHaveBeenCalled();
  });

  it("shows the API's refusal, and neither says it is sealed nor repeats what was pasted", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    vi.mocked(api.lendMySubscription).mockRejectedValue(new Error("not a `anthropic` subscription token"));
    wrap();
    fireEvent.change(await screen.findByLabelText("Token of your Claude subscription"), { target: { value: "sk-not-one" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText("not a `anthropic` subscription token")).toBeTruthy();
    expect(screen.queryByText("Sealed. It is not shown again.")).toBeNull();
    expect(document.body.textContent).not.toContain("sk-not-one");
    expect(screen.getByText("Not connected")).toBeTruthy();
  });

  it("withdraws mine only after a confirmation that says what follows", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValueOnce(mine(true)).mockResolvedValue(mine(false));
    vi.mocked(api.withdrawMySubscription).mockResolvedValue(undefined);
    wrap();
    fireEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
    expect(
      await screen.findByText(
        "Withdraw your Claude subscription? No later run of yours starts on it.",
      ),
    ).toBeTruthy();
    expect(api.withdrawMySubscription).not.toHaveBeenCalled();
    const confirm = screen.getAllByRole("button", { name: "Withdraw" });
    fireEvent.click(confirm[confirm.length - 1]!);
    await waitFor(() => expect(api.withdrawMySubscription).toHaveBeenCalledWith("anthropic", "acme"));
    expect(await screen.findByText("Not connected")).toBeTruthy();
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
        "Personal subscriptions are turned off on this deployment: the token is still sealed and no run starts on it. You can withdraw it.",
      ),
    ).toBeTruthy();
    expect(within(row).queryByLabelText("Token of your Claude subscription")).toBeNull();
    expect(within(row).queryByRole("button", { name: "Replace" })).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Withdraw" }));
    const confirm = await waitFor(() => {
      const found = screen.getAllByRole("button", { name: "Withdraw" });
      expect(screen.getByText(/^Withdraw your Claude subscription\?/)).toBeTruthy();
      return found[found.length - 1]!;
    });
    fireEvent.click(confirm);
    await waitFor(() => expect(api.withdrawMySubscription).toHaveBeenCalledWith("anthropic", "acme"));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "My AI accounts" })).toBeNull());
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
    expect(within(acme).getByText(/^Connected since /)).toBeTruthy();
    expect(within(northwind).getByText("Not connected")).toBeTruthy();
    expect(screen.queryByTestId("lent-subscription-umbrella-anthropic")).toBeNull();
    vi.mocked(api.lendMySubscription).mockResolvedValue({ provider: "anthropic", lent: true, updated_at: SINCE });
    fireEvent.change(within(northwind).getByLabelText("Token of your Claude (northwind) subscription"), { target: { value: TOKEN } });
    fireEvent.click(within(northwind).getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(api.lendMySubscription).toHaveBeenCalledWith("anthropic", "northwind", TOKEN, NARROWEST));
  });

  const PROJECTS = [
    { slug: "ledger", name: "Ledger", refused: null },
    { slug: "vault", name: "Vault", refused: "masking_required" as const },
  ];
  const accepting = (lent: boolean, more: Partial<MyLentSubscription> = {}): MyLentSubscriptionList => ({
    ...mine(lent, true, more),
    in_projects: "unmasked_projects",
    projects: PROJECTS,
  });

  it("offers my personal space only, and says who changes it, where the organisation keeps projects out", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(mine(false));
    wrap();
    const personal = (await screen.findByLabelText("My personal space only")) as HTMLInputElement;
    expect(personal.checked).toBe(true);
    expect((screen.getByLabelText("All my runs") as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("My personal space and the projects I choose") as HTMLInputElement).disabled).toBe(true);
    expect(screen.getByText(/^Your organisation does not let personal AI accounts serve projects\./)).toBeTruthy();
  });

  it("starts from all my runs where the organisation accepts projects, and names the ones it will not serve", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(accepting(false));
    vi.mocked(api.lendMySubscription).mockResolvedValue({ provider: "anthropic", lent: true, updated_at: SINCE });
    wrap();
    expect(((await screen.findByLabelText("All my runs")) as HTMLInputElement).checked).toBe(true);
    expect(screen.getByText(/^Not used in Vault: secrets or personal data are masked there/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Token of your Claude subscription"), { target: { value: TOKEN } });
    fireEvent.change(screen.getByLabelText(/^When it stops answering/), { target: { value: "organisation" } });
    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    await waitFor(() =>
      expect(api.lendMySubscription).toHaveBeenCalledWith("anthropic", "acme", TOKEN, {
        serves: "all",
        projects: [],
        on_stop: "organisation",
      }),
    );
  });

  it("changes where a connected account serves without its token, and only once a project is named", async () => {
    vi.mocked(api.allProjects).mockResolvedValue([{ slug: "ledger", name: "Ledger" }] as never);
    const chosen: LentSubscriptionChoice = { serves: "projects", projects: ["ledger"], on_stop: "ask" };
    vi.mocked(api.myLentSubscriptions)
      .mockResolvedValueOnce(accepting(true, { choice: NARROWEST }))
      .mockResolvedValue(accepting(true, { choice: chosen }));
    vi.mocked(api.chooseMyLentSubscription).mockResolvedValue({ provider: "anthropic", lent: true, updated_at: SINCE });
    wrap();
    const save = (await screen.findByRole("button", { name: "Save the choice" })) as HTMLButtonElement;
    expect((screen.getByLabelText("My personal space only") as HTMLInputElement).checked).toBe(true);
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("My personal space and the projects I choose"));
    expect(save.disabled).toBe(true);
    const projects = screen.getByLabelText("Projects");
    fireEvent.focus(projects);
    fireEvent.change(projects, { target: { value: "led" } });
    fireEvent.click(await screen.findByRole("option", { name: /Ledger/ }));
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(api.chooseMyLentSubscription).toHaveBeenCalledWith("anthropic", "acme", chosen));
    expect(api.lendMySubscription).not.toHaveBeenCalled();
    expect(await screen.findByText("Saved. It applies to the runs that start from now on.")).toBeTruthy();
    await waitFor(() => expect(save.disabled).toBe(true));
  });

  it("says when and why it stopped answering", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(
      accepting(true, { stopped: { reason: "subscription_login_required", at: SINCE } }),
    );
    wrap();
    expect(await screen.findByText(/^Claude refused the token on .*: run `claude setup-token` again and replace it\.$/)).toBeTruthy();
    cleanup();
    vi.mocked(api.myLentSubscriptions).mockResolvedValue(
      accepting(true, { stopped: { reason: "subscription_limit", at: SINCE } }),
    );
    wrap();
    expect(await screen.findByText(/^It reached its usage limit on /)).toBeTruthy();
  });
});

describe("the client of a lent subscription", () => {
  it("asks the four routes of the contract, the organisation in the query and the value in the body only", async () => {
    const real = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const calls: Array<{ url: string; method: string; body: string | null }> = [];
    const fetched = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      calls.push({ url: String(input), method: init?.method ?? "GET", body: typeof init?.body === "string" ? init.body : null });
      const answer = init?.method === "DELETE" ? null : JSON.stringify(init?.method === "PUT" || init?.method === "PATCH" ? mine(true).items[0] : mine(false));
      return new Response(answer, { status: answer === null ? 204 : 200, headers: { "content-type": "application/json" } });
    });
    try {
      await real.api.myLentSubscriptions("acme corp");
      await real.api.lendMySubscription("anthropic", "acme", TOKEN);
      await real.api.lendMySubscription("anthropic", "acme", TOKEN, NARROWEST);
      await real.api.chooseMyLentSubscription("anthropic", "acme", NARROWEST);
      await real.api.withdrawMySubscription("anthropic", "acme");
    } finally {
      fetched.mockRestore();
    }
    expect(calls.map((call) => [call.method, call.url.replace(/^.*\/api\/v1/, "")])).toEqual([
      ["GET", "/me/lent-subscriptions?org=acme%20corp"],
      ["PUT", "/me/lent-subscriptions/anthropic?org=acme"],
      ["PUT", "/me/lent-subscriptions/anthropic?org=acme"],
      ["PATCH", "/me/lent-subscriptions/anthropic?org=acme"],
      ["DELETE", "/me/lent-subscriptions/anthropic?org=acme"],
    ]);
    expect(calls.every((call) => !call.url.includes(TOKEN))).toBe(true);
    expect(calls[1]!.body).toBe(JSON.stringify({ value: TOKEN }));
    expect(JSON.parse(calls[2]!.body!)).toEqual({ value: TOKEN, choice: NARROWEST });
    expect(JSON.parse(calls[3]!.body!)).toEqual(NARROWEST);
  });
});
