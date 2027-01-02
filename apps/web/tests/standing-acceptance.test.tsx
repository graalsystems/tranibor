import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StandingAcceptanceCard } from "@/components/account/standing-acceptance";
import { api } from "@/lib/api";
import { offered, pick } from "./pick";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      allProjects: vi.fn(async () => [
        { slug: "dev", name: "Dev", config: {} },
        { slug: "ops", name: "Ops", config: {} },
        { slug: "hr", name: "HR", config: {} },
      ]),
      myStandingAcceptances: vi.fn(),
      giveMyStandingAcceptance: vi.fn(async () => ({})),
      revokeMyStandingAcceptance: vi.fn(async () => undefined),
    },
  };
});

const projects = [
  { slug: "dev", name: "Dev", admits: "maintainers" },
  { slug: "ops", name: "Ops", admits: "none" },
];
const agreement = {
  id: "s1",
  project: null,
  openers: "maintainers",
  max_open: 10,
  given_at: "2026-12-31T10:00:00Z",
  expires_at: "2027-03-31T10:00:00Z",
  ended: null,
};

async function show(list: unknown) {
  vi.mocked(api.myStandingAcceptances).mockResolvedValue(list as never);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <StandingAcceptanceCard org="acme" />
    </QueryClientProvider>,
  );
  await act(async () => new Promise((resolve) => setTimeout(resolve, 30)));
}
const give = () => screen.getByRole("button", { name: "I accept in advance" }) as HTMLButtonElement;

describe("accepting in advance the work items offered to me (ADR 0404)", () => {
  beforeEach(() => vi.clearAllMocks());

  it("is not shown to someone who maintains no project", async () => {
    await show({ items: [], projects: [], open_items: 0 });
    expect(screen.queryByTestId("standing-acceptance")).toBeNull();
  });

  it("sends what I chose, and says first which project admits less", async () => {
    await show({ items: [], projects, open_items: 0 });
    expect(screen.getByText("Ops admits less: none.")).toBeTruthy();
    expect(screen.queryByText(/Dev admits less/)).toBeNull();
    fireEvent.click(screen.getByLabelText("Where"));
    expect(offered(screen.getByLabelText("Where"))).not.toContain("hr"); // not one I maintain
    await pick(screen.getByLabelText("Where"), "dev");
    expect(screen.queryByText(/admits less/)).toBeNull();
    fireEvent.change(screen.getByLabelText("For how many days"), { target: { value: "30" } });
    await act(async () => fireEvent.click(give()));
    expect(api.giveMyStandingAcceptance).toHaveBeenCalledWith("acme", {
      project: "dev",
      openers: "maintainers",
      max_open: 10,
      days: 30,
    });
  });

  it("refuses more than ninety days before anything is sent", async () => {
    await show({ items: [], projects, open_items: 0 });
    fireEvent.change(screen.getByLabelText("For how many days"), { target: { value: "91" } });
    expect(give().disabled).toBe(true);
  });

  it("shows what is in force and ends it", async () => {
    await show({ items: [agreement], projects, open_items: 2 });
    expect(screen.getByText("Open work items accepted this way: 2")).toBeTruthy();
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "End it" })));
    await act(async () =>
      fireEvent.click(screen.getByTestId("confirmation").querySelectorAll("button")[0]!),
    );
    expect(api.revokeMyStandingAcceptance).toHaveBeenCalledWith("acme", "s1");
  });

  it("shows the API's refusal of the gesture", async () => {
    vi.mocked(api.giveMyStandingAcceptance).mockRejectedValueOnce(new Error("sign in again"));
    await show({ items: [], projects, open_items: 0 });
    await act(async () => fireEvent.click(give()));
    expect(screen.getByText("sign in again")).toBeTruthy();
  });
});
