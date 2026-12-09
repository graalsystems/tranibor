import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MyConnectorSecretsCard } from "@/components/accounts/my-connector-secrets";
import { MemberSecretsAdmin } from "@/components/connectors/member-secrets-admin";
import { api } from "@/lib/api";
import { canAdministerConnectors } from "@/lib/memberships";
import type { ConnectorMemberSecrets, MyConnectorSecretList } from "@/lib/types";

/** The secrets a plugin server asks of each member (ADR 0278): typed once, never shown again. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      myConnectorSecrets: vi.fn(),
      setMyConnectorSecret: vi.fn(),
      deleteMyConnectorSecret: vi.fn(),
      connectorMemberSecrets: vi.fn(),
      deleteMemberConnectorSecret: vi.fn(),
    },
  };
});

const TOKEN = "u-3f9a7c21-boond-user-token";

function mine(set: boolean): MyConnectorSecretList {
  return {
    items: [
      {
        org: "acme",
        connector: "boond",
        plugin: "boond",
        fields: [
          {
            name: "user_token",
            title: "Your BoondManager user token",
            description: "Settings > API",
            set,
            updated_at: set ? "2026-12-09T09:00:00Z" : null,
          },
        ],
      },
    ],
  };
}

function wrap(node: React.ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
}

describe("my secrets for connectors", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("says which connector asks, what for, and that I have not set it", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValue(mine(false));
    wrap(<MyConnectorSecretsCard />);
    const field = await screen.findByTestId("secret-boond-user_token");
    expect(within(field).getByText("Your BoondManager user token")).toBeTruthy();
    expect(within(field).getByText("Settings > API")).toBeTruthy();
    expect(within(field).getByText("Not set")).toBeTruthy();
    expect(within(field).getByText("Until you set it, this connector answers that you are not linked.")).toBeTruthy();
    expect(within(field).queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("says when no connector asks for one", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValue({ items: [] });
    wrap(<MyConnectorSecretsCard />);
    expect(await screen.findByText("None of your connectors asks for a secret of its own.")).toBeTruthy();
  });

  it("types the value in a password box, sends it once, and empties the box: nothing shows it again", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValueOnce(mine(false)).mockResolvedValue(mine(true));
    vi.mocked(api.setMyConnectorSecret).mockResolvedValue({
      name: "user_token",
      title: "Your BoondManager user token",
      set: true,
      updated_at: "2026-12-09T09:00:00Z",
    });
    wrap(<MyConnectorSecretsCard />);
    const box = (await screen.findByLabelText("Value of Your BoondManager user token")) as HTMLInputElement;
    expect(box.type).toBe("password");
    expect(box.autocomplete).toBe("off");
    const save = screen.getByRole("button", { name: "Save" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(box, { target: { value: TOKEN } });
    fireEvent.click(save);
    await waitFor(() => expect(api.setMyConnectorSecret).toHaveBeenCalledWith("boond", "user_token", "acme", TOKEN));
    expect(await screen.findByRole("button", { name: "Replace" })).toBeTruthy();
    expect((screen.getByLabelText("Value of Your BoondManager user token") as HTMLInputElement).value).toBe("");
    expect(document.body.textContent).not.toContain(TOKEN);
    expect(screen.getByText(/^Set /)).toBeTruthy();
  });

  it("shows the API's refusal and keeps the typed value out of the page", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValue(mine(false));
    vi.mocked(api.setMyConnectorSecret).mockRejectedValue(new Error("a secret is printable ASCII"));
    wrap(<MyConnectorSecretsCard />);
    fireEvent.change(await screen.findByLabelText("Value of Your BoondManager user token"), { target: { value: "x y" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("a secret is printable ASCII")).toBeTruthy();
    expect(screen.queryByText("Saved.")).toBeNull();
  });

  it("deletes mine after a confirmation", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValue(mine(true));
    vi.mocked(api.deleteMyConnectorSecret).mockResolvedValue(undefined);
    wrap(<MyConnectorSecretsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Delete your Your BoondManager user token for boond? Calls made for you will no longer carry it.")).toBeTruthy();
    const confirm = screen.getAllByRole("button", { name: "Delete" });
    fireEvent.click(confirm[confirm.length - 1]!);
    await waitFor(() => expect(api.deleteMyConnectorSecret).toHaveBeenCalledWith("boond", "user_token", "acme"));
  });
});

const HELD: ConnectorMemberSecrets = {
  connector: "boond",
  fields: [{ name: "user_token", title: "Your BoondManager user token" }],
  members: [
    {
      user_id: "u2",
      email: "claire@acme.dev",
      display_name: "Claire",
      fields: [{ name: "user_token", updated_at: "2026-12-08T09:00:00Z" }],
    },
  ],
};

describe("the members' secrets of a connector, for its administrator", () => {
  beforeEach(() => {
    cleanup();
    vi.resetAllMocks();
  });

  it("lists who set which field, offers no value and no way to write one, and deletes one", async () => {
    vi.mocked(api.connectorMemberSecrets).mockResolvedValue(HELD);
    vi.mocked(api.deleteMemberConnectorSecret).mockResolvedValue(undefined);
    wrap(<MemberSecretsAdmin org="acme" name="boond" />);
    const row = await screen.findByTestId("member-secrets-claire@acme.dev");
    expect(within(row).getByText("Your BoondManager user token")).toBeTruthy();
    expect(screen.queryByLabelText(/Value of/)).toBeNull();
    expect(document.querySelector("input")).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("Delete the Your BoondManager user token of claire@acme.dev for this connector?")).toBeTruthy();
    const confirm = screen.getAllByRole("button", { name: "Delete" });
    fireEvent.click(confirm[confirm.length - 1]!);
    await waitFor(() => expect(api.deleteMemberConnectorSecret).toHaveBeenCalledWith("acme", "boond", "u2", "user_token"));
  });

  it("says when nobody has set one", async () => {
    vi.mocked(api.connectorMemberSecrets).mockResolvedValue({ ...HELD, members: [] });
    wrap(<MemberSecretsAdmin org="acme" name="boond" />);
    expect(await screen.findByText("No member has set one yet.")).toBeTruthy();
  });
});

describe("who administers the connectors", () => {
  it("is the organisation's administrator, not a project owner nor another organisation's", () => {
    const row = (org: string, role: string, project_slug: string | null = null) => ({ org, role, project_slug });
    expect(canAdministerConnectors([row("acme", "org_admin")] as never, "acme")).toBe(true);
    expect(canAdministerConnectors([row("acme", "project_owner", "p")] as never, "acme")).toBe(false);
    expect(canAdministerConnectors([row("acme", "org_admin", "p")] as never, "acme")).toBe(false);
    expect(canAdministerConnectors([row("other", "org_admin")] as never, "acme")).toBe(false);
  });
});
