import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ResponsibleRow } from "@/components/ticket/responsible";
import { api } from "@/lib/api";
import { holderName, holderOf } from "@/lib/holder";
import type { WorkItemDto } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      me: vi.fn(),
      project: vi.fn().mockResolvedValue({ id: "p1", slug: "fon", org: "acme", name: "fon" }),
      claimWorkItem: vi.fn().mockResolvedValue({}),
      acceptWorkItem: vi.fn().mockResolvedValue({}),
      refuseWorkItem: vi.fn().mockResolvedValue({}),
      releaseWorkItem: vi.fn().mockResolvedValue({}),
      offerWorkItem: vi.fn().mockResolvedValue({}),
    },
  };
});

const ada = { id: "u1", email: "ada@acme.dev", memberships: [{ org: "acme", role: "contributor" }] };
const boss = { id: "u0", email: "boss@acme.dev", memberships: [{ org: "acme", role: "org_admin" }] };
const holder = (state: "offered" | "accepted", user_id = "u1", extra = {}) => ({
  user_id,
  email: "ada@acme.dev",
  display_name: "Ada",
  state,
  since: "2026-12-01T09:00:00Z",
  source: "claim" as const,
  can_hold: true,
  ...extra,
});
const item = (extra: Partial<WorkItemDto> = {}) =>
  ({ id: "w1", tracker_key: "FIN-1", title: "Renew", responsible: null, ...extra }) as WorkItemDto;

async function show(me: unknown, work: WorkItemDto) {
  vi.mocked(api.me).mockResolvedValue(me as never);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <dl>
        <ResponsibleRow slug="fon" item={work} />
      </dl>
    </QueryClientProvider>,
  );
  await act(async () => new Promise((resolve) => setTimeout(resolve, 50)));
}

const buttons = () => screen.queryAllByRole("button").map((button) => button.textContent);

describe("who carries a work item, and what the caller may do (ADR 0247 §11)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("offers Take charge when nobody holds it, and sends the claim", async () => {
    await show(ada, item());
    expect(screen.getByTestId("responsible").textContent).toContain("Nobody");
    expect(buttons()).toEqual(["Take charge"]);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Take charge" })));
    expect(api.claimWorkItem).toHaveBeenCalledWith("w1");
  });

  it("offers Accept and Refuse to the person it is offered to, and Accept sends the acceptance", async () => {
    await show(ada, item({ responsible: holder("offered") }));
    expect(screen.getByTestId("responsible").textContent).toContain("Ada (offered, not accepted yet)");
    expect(buttons()).toEqual(["Accept", "Refuse", "Release"]);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Accept" })));
    expect(api.acceptWorkItem).toHaveBeenCalledWith("w1");
  });

  it("offers Hand over and Release to the accepted holder, and no acceptance", async () => {
    await show(ada, item({ responsible: holder("accepted") }));
    expect(buttons()).toEqual(["Hand over", "Release"]);
  });

  it("offers nothing to a member who is not the holder, Assign and Release to an administrator", async () => {
    await show(ada, item({ responsible: holder("accepted", "u9") }));
    expect(buttons()).toEqual([]);
    document.body.innerHTML = "";
    await show(boss, item({ responsible: holder("accepted", "u9") }));
    expect(buttons()).toEqual(["Assign", "Release"]);
  });

  it("offers no gesture on a closed work item, and says when the holder can no longer hold it", async () => {
    await show(ada, item({ closed_at: "2026-12-02T00:00:00Z", responsible: holder("accepted") }));
    expect(buttons()).toEqual([]);
    document.body.innerHTML = "";
    await show(boss, item({ responsible: holder("accepted", "u9", { can_hold: false }) }));
    expect(screen.getByTestId("responsible").textContent).toContain("Ada, who can no longer hold it");
  });

  it("refuses to refuse nothing but sends the reason of a Refuse, when there is one", async () => {
    await show(ada, item({ responsible: holder("offered") }));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Refuse" })));
    await act(async () => fireEvent.click(screen.getByTestId("confirmation").querySelectorAll("button")[0]!));
    expect(api.refuseWorkItem).toHaveBeenCalledWith("w1", undefined);
    vi.mocked(api.refuseWorkItem).mockClear();
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Refuse" })));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "not mine" } });
    await act(async () => fireEvent.click(screen.getByTestId("confirmation").querySelectorAll("button")[0]!));
    expect(api.refuseWorkItem).toHaveBeenCalledWith("w1", "not mine");
  });

  it("leaves what the project's rule gave free to take, until the person named accepts it (ADR 0403)", async () => {
    await show(ada, item({ responsible: holder("offered", "u9", { source: "default" }) }));
    expect(screen.getByTestId("responsible").textContent).toContain("by default, not accepted yet");
    expect(buttons()).toEqual(["Take charge"]);
    document.body.innerHTML = "";
    await show(ada, item({ responsible: holder("offered", "u1", { source: "default" }) }));
    expect(buttons()).toEqual(["Accept", "Refuse"]);
    document.body.innerHTML = "";
    await show(ada, item({ responsible: holder("accepted", "u9", { source: "default" }) }));
    expect(buttons()).toEqual([]);
  });

  it("says an item was accepted by an agreement, and lets its person accept it themself (ADR 0404)", async () => {
    const agreed = { agreed_in_advance_at: "2026-12-31T10:00:00Z" };
    await show(ada, item({ responsible: holder("accepted", "u1", agreed) }));
    expect(screen.getByTestId("responsible").textContent).toContain("accepted automatically, by their agreement of");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Accept it myself" })));
    expect(api.acceptWorkItem).toHaveBeenCalledWith("w1");
    document.body.innerHTML = "";
    await show(boss, item({ responsible: holder("accepted", "u9", agreed) }));
    expect(buttons()).not.toContain("Accept it myself");
  });

  it("says an item was accepted through an assistant, and lets its person accept it themself (ADR 0405)", async () => {
    const lent = { accepted_by_token: true };
    await show(ada, item({ responsible: holder("accepted", "u1", lent) }));
    expect(screen.getByTestId("responsible").textContent).toContain("accepted through their assistant or an API token");
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Accept it myself" })));
    expect(api.acceptWorkItem).toHaveBeenCalledWith("w1");
    document.body.innerHTML = "";
    await show(boss, item({ responsible: holder("accepted", "u9", lent) }));
    expect(buttons()).not.toContain("Accept it myself");
  });

  it("makes an administrator give a reason to release, and sends it; the holder may release without one", async () => {
    await show(boss, item({ responsible: holder("accepted", "u9") }));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Release" })));
    const confirm = () => screen.getByTestId("confirmation").querySelectorAll("button")[0]! as HTMLButtonElement;
    expect(confirm().disabled).toBe(true);
    await act(async () => fireEvent.click(confirm()));
    expect(api.releaseWorkItem).not.toHaveBeenCalled();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "on leave" } });
    expect(confirm().disabled).toBe(false);
    await act(async () => fireEvent.click(confirm()));
    expect(api.releaseWorkItem).toHaveBeenCalledWith("w1", "on leave");
    document.body.innerHTML = "";
    vi.mocked(api.releaseWorkItem).mockClear();
    await show(ada, item({ responsible: holder("accepted") }));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Release" })));
    expect(confirm().disabled).toBe(false);
    await act(async () => fireEvent.click(confirm()));
    expect(api.releaseWorkItem).toHaveBeenCalledWith("w1", undefined);
  });

  it("hands over to the person named, with the reason that is required; an administrator assigns the same way", async () => {
    await show(ada, item({ responsible: holder("accepted") }));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Hand over" })));
    const confirm = () => screen.getByTestId("confirmation").querySelectorAll("button")[0]! as HTMLButtonElement;
    expect(confirm().disabled).toBe(true);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "grace@acme.dev" } });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "your turn" } });
    await act(async () => fireEvent.click(confirm()));
    expect(api.offerWorkItem).toHaveBeenCalledWith("w1", { to: "grace@acme.dev", reason: "your turn" });
    document.body.innerHTML = "";
    vi.mocked(api.offerWorkItem).mockClear();
    await show(boss, item({ responsible: holder("accepted", "u9") }));
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Assign" })));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "cover" } });
    await act(async () => fireEvent.click(confirm()));
    expect(api.offerWorkItem).not.toHaveBeenCalled(); // nobody named: nothing is sent
    fireEvent.change(screen.getByRole("combobox"), { target: { value: " grace@acme.dev " } });
    await act(async () => fireEvent.click(confirm()));
    expect(api.offerWorkItem).toHaveBeenCalledWith("w1", { to: "grace@acme.dev", reason: "cover" });
  });

  it("shows the API's refusal of a gesture", async () => {
    vi.mocked(api.claimWorkItem).mockRejectedValueOnce(new Error("someone holds it already"));
    await show(ada, item());
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Take charge" })));
    expect(screen.getByText("someone holds it already")).toBeTruthy();
  });
});

describe("the board's holder choice", () => {
  it("reads Mine and Unheld from the URL and takes anything else for All", () => {
    expect(holderOf("mine")).toBe("mine");
    expect(holderOf("unheld")).toBe("unheld");
    expect(holderOf("everyone")).toBe("all");
    expect(holderOf(null)).toBe("all");
  });

  it("names a holder by display name, else address, else id", () => {
    expect(holderName(holder("accepted"))).toBe("Ada");
    expect(holderName(holder("accepted", "u1", { display_name: null }))).toBe("ada@acme.dev");
    expect(holderName(holder("accepted", "u1", { display_name: null, email: null }))).toBe("u1");
  });

  it("asks the API for the filter on every page it reads", async () => {
    const workItems = vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    await api.allWorkItems.call({ workItems }, "fon", undefined, { responsible: "me" });
    expect(workItems).toHaveBeenCalledWith("fon", { responsible: "me", limit: "200" });
  });
});
