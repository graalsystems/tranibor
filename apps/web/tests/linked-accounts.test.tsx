import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemberLinkedAccounts } from "@/components/accounts/member-linked-accounts";
import { EgressProvider } from "@/components/egress/egress-provider";
import { MyLinkedAccountsCard, navigation } from "@/components/accounts/my-linked-accounts";
import { api, ApiError } from "@/lib/api";
import type { EgressVerdict, LinkedAccount } from "@/lib/types";

/** A member's accounts on code forges (S66-41, ADR 0161): linked by the member, or declared. */
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      myLinkedAccounts: vi.fn(),
      startMyLinkedAccount: vi.fn(),
      deleteMyLinkedAccount: vi.fn(),
      memberLinkedAccounts: vi.fn(),
      declareMemberLinkedAccount: vi.fn(),
      deleteMemberLinkedAccount: vi.fn(),
      requestOrgEgress: vi.fn(),
    },
  };
});

const VERIFIED: LinkedAccount = {
  id: "la-1",
  org: "acme",
  user_id: "u1",
  provider: "github",
  base_url: "https://github.com",
  external_id: "583231",
  login: "octocat",
  avatar_url: "https://avatars.githubusercontent.com/u/583231",
  profile_url: "https://github.com/octocat",
  verified: true,
  verified_at: "2026-11-02T09:00:00Z",
  connector: "github",
  created_by: "augustin@acme.dev",
  created_at: "2026-11-02T09:00:00Z",
};
const DECLARED: LinkedAccount = {
  ...VERIFIED,
  id: "la-2",
  provider: "gitlab",
  base_url: "https://gitlab.acme.example",
  external_id: "77",
  login: "octo",
  avatar_url: null,
  profile_url: null,
  verified: false,
  verified_at: null,
  connector: null,
  created_by: "admin@acme.dev",
};

function wrap(node: React.ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
}

/** The form is closed until an administrator asks for it. */
async function openForm() {
  fireEvent.click(await screen.findByRole("button", { name: "Declare an account" }));
}

describe("my linked accounts", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("lists verified and declared accounts, and draws no image from a forge", async () => {
    vi.mocked(api.myLinkedAccounts).mockResolvedValue({ items: [VERIFIED, DECLARED], instances: [] });
    wrap(<MyLinkedAccountsCard search="" />);
    const list = await screen.findByRole("list", { name: "Your linked accounts" });
    const github = within(list).getByTestId("linked-github-583231");
    expect(within(github).getByText("Verified")).toBeTruthy();
    expect(within(github).getByText("GitHub")).toBeTruthy();
    expect(within(github).getByRole("link", { name: "octocat" }).getAttribute("href")).toBe("https://github.com/octocat");
    const gitlab = within(list).getByTestId("linked-gitlab-77");
    expect(within(gitlab).getByText("Declared")).toBeTruthy();
    expect(within(gitlab).getByText("GitLab · gitlab.acme.example")).toBeTruthy();
    expect(list.querySelector("img")).toBeNull();
  });

  it("starts the link at the forge the organisation configured", async () => {
    vi.mocked(api.myLinkedAccounts).mockResolvedValue({
      items: [],
      instances: [{ org: "acme", instance: "forge", provider: "forgejo", base_url: "https://forge.acme.example" }],
    });
    vi.mocked(api.startMyLinkedAccount).mockResolvedValue({ authorization_url: "https://forge.acme.example/login/oauth/authorize?x=1" });
    const assign = vi.spyOn(navigation, "assign").mockImplementation(() => undefined);
    wrap(<MyLinkedAccountsCard search="" />);
    fireEvent.click(await screen.findByRole("button", { name: "Link Forgejo · forge.acme.example" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://forge.acme.example/login/oauth/authorize?x=1"));
    expect(api.startMyLinkedAccount).toHaveBeenCalledWith("forgejo", "acme", "forge");
  });

  it("says what the callback answered", async () => {
    vi.mocked(api.myLinkedAccounts).mockResolvedValue({ items: [], instances: [] });
    wrap(<MyLinkedAccountsCard search="?link_error=taken" />);
    expect(await screen.findByText("That account is already linked to another member of the organisation.")).toBeTruthy();
    cleanup();
    wrap(<MyLinkedAccountsCard search="?linked=gitlab" />);
    expect(await screen.findByText("Your GitLab account is linked.")).toBeTruthy();
  });

  it("leads to the page of the tools an assistant uses, where a person looks for them here", async () => {
    vi.mocked(api.myLinkedAccounts).mockResolvedValue({ items: [], instances: [] });
    wrap(<MyLinkedAccountsCard />);
    const link = await screen.findByRole("link", { name: "Connected accounts" });
    expect(link).toHaveAttribute("href", "/me/connected-accounts");
  });

  it("unlinks after a confirmation", async () => {
    vi.mocked(api.myLinkedAccounts).mockResolvedValue({ items: [VERIFIED], instances: [] });
    vi.mocked(api.deleteMyLinkedAccount).mockResolvedValue(undefined);
    wrap(<MyLinkedAccountsCard search="" />);
    fireEvent.click(await screen.findByRole("button", { name: "Unlink" }));
    const confirm = await screen.findAllByRole("button", { name: "Unlink" });
    fireEvent.click(confirm[confirm.length - 1]!);
    await waitFor(() => expect(api.deleteMyLinkedAccount).toHaveBeenCalledWith("la-1"));
  });
});

describe("a member's linked accounts, for an administrator", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("declares a GitHub account by its login alone, the id read by the platform (ADR 0245)", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [VERIFIED], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount).mockResolvedValue(DECLARED);
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    expect(await screen.findByText("Verified")).toBeTruthy();
    await openForm();
    expect((screen.getByLabelText("Forge") as HTMLSelectElement).value).toBe("github.com");
    expect(screen.queryByLabelText("User id (optional)")).toBeNull();
    expect(screen.queryByLabelText("Instance")).toBeNull();
    const declare = screen.getByRole("button", { name: "Declare" }) as HTMLButtonElement;
    expect(declare.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: " octocat " } });
    fireEvent.click(declare);
    await waitFor(() =>
      expect(api.declareMemberLinkedAccount).toHaveBeenCalledWith("acme", "u2", {
        provider: "github",
        base_url: null,
        login: "octocat",
      }),
    );
  });

  it("asks a self-hosted forge for its address, and forgets it when github.com is chosen again", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount)
      .mockRejectedValueOnce(new ApiError(409, { title: "Conflict", detail: "already linked" }))
      .mockResolvedValue(DECLARED);
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    await openForm();
    fireEvent.change(screen.getByLabelText("Forge"), { target: { value: "forgejo" } });
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "octo" } });
    const declare = screen.getByRole("button", { name: "Declare" }) as HTMLButtonElement;
    expect(declare.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Instance"), { target: { value: "https://forge.acme.example" } });
    fireEvent.click(declare);
    await waitFor(() =>
      expect(api.declareMemberLinkedAccount).toHaveBeenCalledWith("acme", "u2", {
        provider: "forgejo",
        base_url: "https://forge.acme.example",
        login: "octo",
      }),
    );
    // Back to github.com, the address typed for the other forge is not sent.
    expect(await screen.findByText("already linked")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Forge"), { target: { value: "github.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    await waitFor(() =>
      expect(api.declareMemberLinkedAccount).toHaveBeenLastCalledWith("acme", "u2", { provider: "github", base_url: null, login: "octo" }),
    );
  });

  it("reads the next page of a member's accounts on More (ADR 0206)", async () => {
    vi.mocked(api.memberLinkedAccounts)
      .mockResolvedValueOnce({ items: [VERIFIED], meta: { has_more: true, next_cursor: "c1" } })
      .mockResolvedValueOnce({ items: [DECLARED], meta: { has_more: false, next_cursor: null } });
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    expect(await screen.findByText("Verified")).toBeTruthy();
    expect(screen.queryByText("Declared")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    expect(await screen.findByText("Declared")).toBeTruthy();
    expect(api.memberLinkedAccounts).toHaveBeenLastCalledWith("acme", "u2", expect.objectContaining({ cursor: "c1" }));
  });

  it("keeps the confirmation open when an unlink is refused, and says why", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [VERIFIED], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.deleteMemberLinkedAccount).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "not allowed here" }));
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    fireEvent.click(await screen.findByRole("button", { name: "Unlink" }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Unlink" }));
    expect(await within(screen.getByTestId("confirmation")).findByText("not allowed here")).toBeTruthy();
  });

  it("shows the conflict when the account belongs to another member", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount).mockRejectedValue(
      new ApiError(409, { title: "Conflict", detail: "this github user id is already linked to another member" }),
    );
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    await openForm();
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "mallory" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    expect(await screen.findByText("this github user id is already linked to another member")).toBeTruthy();
    expect(api.declareMemberLinkedAccount).toHaveBeenCalledWith("acme", "u2", {
      provider: "github",
      base_url: null,
      login: "mallory",
    });
  });
});

describe("a forge that hides its profiles or sits behind a proxy (#2709)", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("declares an account on another instance by its numeric user id, and says where to find it", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount).mockResolvedValue(DECLARED);
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    await openForm();
    // github.com needs no address and no user id.
    expect(screen.queryByLabelText("Instance")).toBeNull();
    expect(screen.queryByLabelText("User id (optional)")).toBeNull();
    fireEvent.change(screen.getByLabelText("Forge"), { target: { value: "gitlab-self-managed" } });
    // Until its address is typed, the hint does not send the reader to the public forge.
    expect(screen.getByTestId("linked-accounts-user-id-where").textContent).not.toContain("gitlab.com");
    fireEvent.change(screen.getByLabelText("Instance"), { target: { value: "https://gitlab.acme.example" } });
    expect(screen.getByTestId("linked-accounts-user-id-where").textContent).toContain(
      "https://gitlab.acme.example/api/v4/users?username=<login>",
    );
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "devon" } });
    fireEvent.change(screen.getByLabelText("User id (optional)"), { target: { value: "12a" } });
    const declare = screen.getByRole("button", { name: "Declare" }) as HTMLButtonElement;
    expect(declare.disabled).toBe(true);
    expect(screen.getByText("A user id is a number, such as 583231.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("User id (optional)"), { target: { value: " 77 " } });
    fireEvent.click(declare);
    await waitFor(() =>
      expect(api.declareMemberLinkedAccount).toHaveBeenCalledWith("acme", "u2", {
        provider: "gitlab",
        base_url: "https://gitlab.acme.example",
        login: "devon",
        external_id: "77",
      }),
    );
  });

  it("says why a private forge refused the lookup and what to do instead", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount)
      .mockRejectedValueOnce(
        new ApiError(422, {
          title: "Unprocessable entity",
          detail: "english detail",
          code: "forge_private",
          base_url: "https://ghe.acme.example",
        }),
      )
      .mockRejectedValueOnce(
        new ApiError(422, {
          title: "Unprocessable entity",
          detail: "english detail",
          code: "forge_private",
          base_url: "https://ghe.acme.example",
          connector: "ghe",
        }),
      )
      .mockRejectedValueOnce(
        new ApiError(422, {
          title: "Unprocessable entity",
          detail: "english detail",
          code: "forge_behind_proxy",
          base_url: "https://ghe.acme.example",
        }),
      );
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    await openForm();
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "devon" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    expect(await screen.findByText(/hides its profiles from anonymous readers/)).toBeTruthy();
    // The way out the refusal names is offered at once, github.com included.
    expect(screen.getByLabelText("User id (optional)")).toBeTruthy();
    expect(screen.queryByText("english detail")).toBeNull();
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "devon" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    expect(await screen.findByText(/refused the lookup token of the connector ghe/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "devon" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    expect(await screen.findByText(/behind an authenticating proxy/)).toBeTruthy();
  });
});

describe("a forge the organisation's network keeps closed (OR-1204-17)", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  const closed = (canAllow: boolean): EgressVerdict => ({
    host: "api.github.com",
    port: 443,
    used_by: "api",
    org: "absent",
    ceiling: "open",
    can_allow: canAllow,
    approvers: [{ display_name: "Augustin", email: "augustin@acme.dev" }],
    platform_change: { needed: false },
  });
  const required = (canAllow: boolean) =>
    new ApiError(409, { title: "Network access required", code: "egress_required", verdicts: [closed(canAllow)] });

  it("offers an administrator to open the forge's API host, then declares again with allow_egress", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount).mockRejectedValueOnce(required(true)).mockResolvedValueOnce(DECLARED);
    wrap(
      <EgressProvider>
        <MemberLinkedAccounts org="acme" userId="u2" />
      </EgressProvider>,
    );
    await openForm();
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "octocat" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    const modal = await screen.findByTestId("egress-modal");
    expect(within(modal).getByText("api.github.com")).toBeTruthy();
    // The drawer draws its content, then opens in an effect: until then its buttons are not accessible.
    fireEvent.click(await within(modal).findByRole("button", { name: "Allow and continue" }));
    await waitFor(() => expect(api.declareMemberLinkedAccount).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.declareMemberLinkedAccount).mock.calls.map((c) => c[2])).toEqual([
      { provider: "github", base_url: null, login: "octocat" },
      { provider: "github", base_url: null, login: "octocat", allow_egress: true },
    ]);
  });

  it("tells anyone who may not open it who decides, and files the request", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount).mockRejectedValue(required(false));
    vi.mocked(api.requestOrgEgress).mockResolvedValue({} as never);
    wrap(
      <EgressProvider>
        <MemberLinkedAccounts org="acme" userId="u2" />
      </EgressProvider>,
    );
    await openForm();
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "octocat" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    const modal = await screen.findByTestId("egress-modal");
    expect(within(modal).getByTestId("egress-approvers").textContent).toContain("augustin@acme.dev");
    fireEvent.click(await within(modal).findByRole("button", { name: "Ask an administrator" }));
    await waitFor(() =>
      expect(api.requestOrgEgress).toHaveBeenCalledWith(
        "acme",
        expect.objectContaining({ host: "api.github.com", origin: "forge-lookup:https://github.com" }),
      ),
    );
    expect(api.declareMemberLinkedAccount).toHaveBeenCalledTimes(1);
  });

  it("keeps the form closed until asked, explains itself by a link, and gives the focus back on Cancel", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    expect(await screen.findByText("No linked account.")).toBeTruthy();
    expect(screen.queryByLabelText("Login")).toBeNull();
    await openForm();
    expect(document.activeElement).toBe(screen.getByLabelText("Forge"));
    const more = within(screen.getByTestId("declare-account")).getByRole("link", { name: /Learn more/ });
    expect(more.getAttribute("href")).toMatch(/\/use\/projects-and-members#linked-accounts$/);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByTestId("declare-account")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Declare an account" }));
  });

  it("closes the form once the account is declared, and sends gitlab.com without an address", async () => {
    vi.mocked(api.memberLinkedAccounts).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } });
    vi.mocked(api.declareMemberLinkedAccount).mockResolvedValue(DECLARED);
    wrap(<MemberLinkedAccounts org="acme" userId="u2" />);
    await openForm();
    fireEvent.change(screen.getByLabelText("Forge"), { target: { value: "gitlab.com" } });
    fireEvent.change(screen.getByLabelText("Login"), { target: { value: "devon" } });
    fireEvent.click(screen.getByRole("button", { name: "Declare" }));
    await waitFor(() => expect(screen.queryByTestId("declare-account")).toBeNull());
    expect(api.declareMemberLinkedAccount).toHaveBeenCalledWith("acme", "u2", {
      provider: "gitlab",
      base_url: null,
      login: "devon",
    });
  });
});

describe("a chat account's label (S89-61)", () => {
  it("names the tool and its tenant, never a forge's default", async () => {
    const { instanceLabel } = await import("@/components/accounts/forge");
    expect(instanceLabel("entra", "https://login.microsoftonline.com/11111111")).toBe(
      "Microsoft Entra · login.microsoftonline.com/11111111",
    );
    expect(instanceLabel("notion", "https://www.notion.so/ws")).toBe("Notion · www.notion.so/ws");
    expect(instanceLabel("github", "https://github.com")).toBe("GitHub");
  });
});
