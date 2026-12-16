// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NotificationsPage from "@/app/admin/notifications/page";
import { api } from "@/lib/api";
import type { ConnectorType, NoticeConnectors, OrgConnector } from "@/lib/types";

/** The channels an organisation offers its members (ADR 0246 §4): chosen, set up and tried by its administrator. */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/admin/notifications",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/components/procedures/procedure-panel", () => ({ ProcedurePanel: () => null }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      noticeConnectors: vi.fn(),
      putNoticeConnectors: vi.fn(),
      testNoticeConnector: vi.fn(),
      noticeConnectorPackage: vi.fn(),
      connectorTypes: vi.fn(),
      createOrgConnector: vi.fn(),
    },
  };
});

type Setting = NoticeConnectors["offered"][number];
const setting = (connector: string, over: Partial<Setting> = {}): Setting => ({
  connector,
  state: "ready",
  connector_type: "notify/email",
  label: "E-mail",
  sign_in_type: null,
  members_can_link: null,
  package: null,
  ...over,
});
const BOT = setting("teams-bot", {
  connector_type: "chat/teams",
  label: "Microsoft Teams",
  sign_in_type: "chat_account/entra-oidc",
  members_can_link: true,
});
const view = (offered: Setting[], available: Setting[] = []): NoticeConnectors => ({
  org: "acme",
  web_push: true,
  offered,
  available,
  providers: [
    { connector_type: "chat/teams", label: "Microsoft Teams", needs: "client_secret", elsewhere: [], reaches: "account" },
    { connector_type: "notify/email", label: "E-mail", needs: null, elsewhere: ["to"], reaches: "email" },
    { connector_type: "notify/acme-pager", label: "Acme pager", needs: "pager_key", elsewhere: [], reaches: "email" },
  ],
});

const text = { type: "string" };
const TYPES = [
  {
    kind: "notify",
    type: "email",
    display: "E-mail (SMTP)",
    secret_fields: ["password"],
    config_schema: {
      type: "object",
      required: ["host", "from_address"],
      properties: {
        host: text,
        port: { type: "integer", default: 587 },
        starttls: { type: "boolean", default: true },
        from_address: text,
        to: { type: "array", items: text },
      },
    },
  },
  {
    kind: "notify",
    type: "acme-pager",
    display: "Acme pager",
    secret_fields: ["pager_key"],
    config_schema: { type: "object", required: ["desk"], properties: { desk: text } },
  },
] as unknown as ConnectorType[];

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NotificationsPage />
    </QueryClientProvider>,
  );
}

async function setUp(type: string) {
  const add = await screen.findByTestId("notices-add");
  fireEvent.change(within(add).getByLabelText("Set up a new connection"), { target: { value: type } });
  return screen.findByTestId("notices-new");
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.noticeConnectors).mockResolvedValue(view([], [BOT]));
  vi.mocked(api.connectorTypes).mockResolvedValue(TYPES);
  vi.mocked(api.createOrgConnector).mockResolvedValue({} as OrgConnector);
});

describe("the notice channels an organisation offers", () => {
  it("offers a connector it already has, after those it offers", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(view([setting("relay")], [BOT]));
    vi.mocked(api.putNoticeConnectors).mockResolvedValue(view([setting("relay"), BOT]));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Offer teams-bot" }));
    await waitFor(() =>
      expect(api.putNoticeConnectors).toHaveBeenCalledWith("acme", { connectors: ["relay", "teams-bot"] }),
    );
    expect(await screen.findByTestId("notices-teams-bot")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Offer teams-bot" })).toBeNull();
  });

  it("downloads the application a channel needs at its vendor, and only where there is one", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(
      view([{ ...BOT, package: "tranibor-teams.zip" }, setting("relay")]),
    );
    vi.mocked(api.noticeConnectorPackage).mockResolvedValue(new Blob(["zip"]));
    const names: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      names.push(this.download);
    });
    URL.createObjectURL = vi.fn(() => "blob:app");
    URL.revokeObjectURL = vi.fn();
    show();
    const relay = await screen.findByTestId("notices-relay");
    expect(within(relay).queryByRole("button", { name: "Download its application" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Download its application" }));
    await waitFor(() => expect(names).toEqual(["tranibor-teams.zip"]));
    expect(api.noticeConnectorPackage).toHaveBeenCalledWith("acme", "teams-bot");
    click.mockRestore();
  });

  it("orders the channels and stops offering one", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(view([BOT, setting("relay")]));
    vi.mocked(api.putNoticeConnectors).mockImplementation(async (_, body) =>
      view(body.connectors.map((name) => (name === "teams-bot" ? BOT : setting(name)))),
    );
    show();
    fireEvent.click(within(await screen.findByTestId("notices-relay")).getByRole("button", { name: "Move up" }));
    await waitFor(() =>
      expect(api.putNoticeConnectors).toHaveBeenLastCalledWith("acme", { connectors: ["relay", "teams-bot"] }),
    );
    const bot = within(screen.getByTestId("notices-teams-bot"));
    await waitFor(() => expect(bot.getByRole("button", { name: "Stop offering" })).toHaveProperty("disabled", false));
    fireEvent.click(bot.getByRole("button", { name: "Stop offering" }));
    await waitFor(() => expect(api.putNoticeConnectors).toHaveBeenLastCalledWith("acme", { connectors: ["relay"] }));
  });

  it("sets the SMTP server up and offers it in one gesture", async () => {
    vi.mocked(api.putNoticeConnectors).mockResolvedValue(view([setting("notices-email")]));
    show();
    const form = await setUp("notify/email");
    expect(within(form).queryByLabelText(/^to/)).toBeNull();
    const save = within(form).getByRole("button", { name: "Save and offer" });
    expect(save).toHaveProperty("disabled", true);
    fireEvent.change(within(form).getByLabelText(/host/), { target: { value: "smtp.acme.example" } });
    // What the server will use when nobody types it is shown, not left blank.
    expect(within(form).getByLabelText(/port/)).toHaveProperty("value", "587");
    expect(within(form).getByLabelText(/starttls/)).toHaveProperty("checked", true);
    fireEvent.change(within(form).getByLabelText(/port/), { target: { value: "465" } });
    fireEvent.change(within(form).getByLabelText(/from address/), { target: { value: "t@acme.example" } });
    expect(save).toHaveProperty("disabled", false);
    fireEvent.click(save);
    await waitFor(() =>
      expect(api.createOrgConnector).toHaveBeenCalledWith(
        "acme",
        expect.objectContaining({
          name: "notices-email",
          kind: "notify",
          type: "email",
          config: { host: "smtp.acme.example", port: 465, starttls: true, from_address: "t@acme.example" },
        }),
      ),
    );
    expect(api.putNoticeConnectors).toHaveBeenCalledWith("acme", { connectors: ["notices-email"] });
    await waitFor(() => expect(screen.queryByTestId("notices-new")).toBeNull());
  });

  it("sets up a provider this console names nowhere, and waits for the secret it needs", async () => {
    vi.mocked(api.putNoticeConnectors).mockResolvedValue(
      view([setting("notices-acme-pager", { label: "Acme pager", connector_type: "notify/acme-pager" })]),
    );
    show();
    const form = await setUp("notify/acme-pager");
    fireEvent.change(within(form).getByLabelText(/desk/), { target: { value: "ops" } });
    const save = within(form).getByRole("button", { name: "Save and offer" });
    expect(save).toHaveProperty("disabled", true);
    fireEvent.change(within(form).getByLabelText(/pager.key/), { target: { value: "made-up" } });
    expect(save).toHaveProperty("disabled", false);
    fireEvent.click(save);
    expect(await screen.findByTestId("notices-notices-acme-pager")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Acme pager" })).toBeTruthy();
  });

  it("does not declare a connector twice when offering it failed", async () => {
    vi.mocked(api.putNoticeConnectors).mockRejectedValueOnce(new Error("try again")).mockResolvedValue(view([]));
    show();
    const form = await setUp("notify/email");
    fireEvent.change(within(form).getByLabelText(/host/), { target: { value: "h" } });
    fireEvent.change(within(form).getByLabelText(/from address/), { target: { value: "f" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save and offer" }));
    expect(await within(form).findByText("try again")).toBeTruthy();
    fireEvent.click(within(form).getByRole("button", { name: "Save and offer" }));
    await waitFor(() => expect(api.putNoticeConnectors).toHaveBeenCalledTimes(2));
    expect(api.createOrgConnector).toHaveBeenCalledTimes(1);
  });

  it("tries a channel on the administrator and says what is missing", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(view([{ ...BOT, members_can_link: false }]));
    vi.mocked(api.testNoticeConnector).mockResolvedValue({ outcome: "not_reachable", detail: "not installed" });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Send me a test" }));
    expect((await screen.findByTestId("notices-teams-bot-tried")).textContent).toBe(
      "The tool cannot reach you: not installed",
    );
    expect(api.testNoticeConnector).toHaveBeenCalledWith("acme", "teams-bot");
    const warning = screen.getByTestId("notices-teams-bot-cannot-link");
    expect(within(warning).getByRole("link").getAttribute("href")).toBe(
      "/connectors/installed/new?type=chat_account/entra-oidc",
    );
  });

  it("names a connector deleted since, offers no test of it and lets it go", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(
      view([setting("relay", { state: "missing", connector_type: null, label: null })]),
    );
    show();
    const card = within(await screen.findByTestId("notices-relay"));
    expect(screen.getByText("Connector deleted")).toBeTruthy();
    expect(card.queryByRole("button", { name: "Send me a test" })).toBeNull();
    expect(card.getByRole("button", { name: "Stop offering" })).toBeTruthy();
  });
});
