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
      connectorTypes: vi.fn(),
      createOrgConnector: vi.fn(),
    },
  };
});

type Setting = NoticeConnectors["channels"][number];
const setting = (channel: Setting["channel"], over: Partial<Setting> = {}): Setting => ({
  channel,
  connector: null,
  state: "off",
  connector_type: channel === "email" ? "notify/email" : `chat/${channel}`,
  choices: [],
  members_can_link: channel === "email" ? null : true,
  ...over,
});
const view = (...channels: Setting[]): NoticeConnectors => ({ org: "acme", web_push: true, channels });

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
] as unknown as ConnectorType[];

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NotificationsPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.noticeConnectors).mockResolvedValue(
    view(setting("teams", { choices: ["teams-bot"] }), setting("slack"), setting("email")),
  );
  vi.mocked(api.connectorTypes).mockResolvedValue(TYPES);
  vi.mocked(api.createOrgConnector).mockResolvedValue({} as OrgConnector);
});

describe("the notice channels an organisation offers", () => {
  it("offers Teams through a connector it already has, and leaves the other channels as they were", async () => {
    vi.mocked(api.putNoticeConnectors).mockResolvedValue(
      view(setting("teams", { connector: "teams-bot", state: "ready", choices: ["teams-bot"] })),
    );
    show();
    fireEvent.change(await screen.findByLabelText("Microsoft Teams: Carried by"), { target: { value: "teams-bot" } });
    await waitFor(() =>
      expect(api.putNoticeConnectors).toHaveBeenCalledWith("acme", { teams: "teams-bot", slack: null, email: null }),
    );
    expect(await screen.findByText("Offered")).toBeTruthy();
  });

  it("sets the SMTP server up and offers it in one gesture", async () => {
    vi.mocked(api.putNoticeConnectors).mockResolvedValue(
      view(setting("email", { connector: "notices-email", state: "ready", choices: ["notices-email"] })),
    );
    show();
    const card = await screen.findByTestId("notices-email");
    fireEvent.click(within(card).getByRole("button", { name: "Set up a new connection" }));
    const form = await screen.findByTestId("notices-email-form");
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
    expect(api.putNoticeConnectors).toHaveBeenCalledWith("acme", {
      teams: null,
      slack: null,
      email: "notices-email",
    });
    await waitFor(() => expect(screen.queryByTestId("notices-email-form")).toBeNull());
  });

  it("does not declare a connector twice when offering it failed", async () => {
    vi.mocked(api.putNoticeConnectors).mockRejectedValueOnce(new Error("try again")).mockResolvedValue(view());
    show();
    const card = await screen.findByTestId("notices-email");
    fireEvent.click(within(card).getByRole("button", { name: "Set up a new connection" }));
    const form = await screen.findByTestId("notices-email-form");
    fireEvent.change(within(form).getByLabelText(/host/), { target: { value: "h" } });
    fireEvent.change(within(form).getByLabelText(/from address/), { target: { value: "f" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save and offer" }));
    expect(await within(form).findByText("try again")).toBeTruthy();
    fireEvent.click(within(form).getByRole("button", { name: "Save and offer" }));
    await waitFor(() => expect(api.putNoticeConnectors).toHaveBeenCalledTimes(2));
    expect(api.createOrgConnector).toHaveBeenCalledTimes(1);
  });

  it("tries a channel on the administrator and says what is missing", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(
      view(
        setting("teams", {
          connector: "teams-bot",
          state: "ready",
          choices: ["teams-bot"],
          members_can_link: false,
        }),
      ),
    );
    vi.mocked(api.testNoticeConnector).mockResolvedValue({ outcome: "failed", detail: "invalid_client" });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Send me a test" }));
    expect((await screen.findByTestId("notices-teams-tried")).textContent).toBe("Not sent: invalid_client");
    expect(api.testNoticeConnector).toHaveBeenCalledWith("acme", "teams");
    const warning = screen.getByTestId("notices-teams-cannot-link");
    expect(within(warning).getByRole("link").getAttribute("href")).toBe(
      "/connectors/installed/new?type=chat_account/entra-oidc",
    );
  });

  it("names a connector deleted since, and offers no test of it", async () => {
    vi.mocked(api.noticeConnectors).mockResolvedValue(view(setting("email", { connector: "relay", state: "missing" })));
    show();
    expect(await screen.findByText("Connector deleted")).toBeTruthy();
    expect(screen.getByRole("option", { name: "relay (deleted)" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send me a test" })).toBeNull();
  });
});
