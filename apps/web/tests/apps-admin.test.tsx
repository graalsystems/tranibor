// SPDX-License-Identifier: Apache-2.0
/** Administration › Apps (S112-34): the partner's customers, a new one in one form, and what each is missing. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppInstallation, AppMissing, InstallableApp } from "@tranibor/contracts/api";
import AppsPage from "@/app/admin/apps/page";
import CustomerRoute from "@/app/admin/apps/customers/[app]/page";
import { AddCustomer, slugOf } from "@/components/admin/apps/add";
import { MissingList } from "@/components/admin/apps/missing";
import { adminGroups, adminTrail, useNavGroups } from "@/components/shell/navigation";
import { api, ApiError } from "@/lib/api";
import { orgAppApi } from "@/lib/apps/api";

const session = vi.hoisted(() => ({ role: "org_admin", project: null as string | null }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/admin/apps",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useParams: () => ({ app: "north" }),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    orgs: [{ slug: "acme", name: "Acme", currency: "EUR", apps_transcription_model: null, app_pages: "on" }],
    me: {
      id: "u1",
      email: "me@acme.test",
      display_name: "Me Myself",
      memberships: [{ org: "acme", role: session.role, project_slug: session.project }],
    },
  }),
}));
vi.mock("@/lib/apps/api", () => ({
  orgAppApi: Object.fromEntries(
    [
      "installable", "installations", "install", "installation", "updateInstallation", "removeInstallation",
      "people", "invite", "revokeInvitation", "removePerson", "exportCustomer", "exportFile",
    ].map((name) => [name, vi.fn()]),
  ),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const names = [
    "orgConnector", "createPluginServerInstance", "updateConnectorOperation", "pluginProfiles", "modelCatalogue",
    "updateOrg", "members", "adminSections",
  ];
  return { ...real, api: { ...real.api, ...Object.fromEntries(names.map((name) => [name, vi.fn()])) } };
});

const customer = (changes: Partial<AppInstallation> = {}): AppInstallation => ({
  slug: "north",
  plugin: "field",
  app: "desk",
  version: "1.3.0",
  customer: "North workshop",
  status: "ready",
  may_open: true,
  project: { id: "p1", slug: "north", name: "North workshop" },
  language: "en",
  time_zone: "Europe/Paris",
  currency: "EUR",
  settings: {},
  missing: [],
  people: 2,
  held: 0,
  owners: ["Ann Archer"],
  address: "https://console.test/a/acme/north",
  created_at: "2026-12-01T00:00:00Z",
  ...changes,
});

const installable: InstallableApp = {
  plugin: "field",
  app: "desk",
  display: "Field desk",
  version: "1.3.0",
  settings: { type: "object", required: ["signature"], properties: { signature: { type: "string", title: "Signature" } } },
  roles: [
    { name: "owner", display: "Owner of the business" },
    { name: "staff", display: "Staff" },
  ],
  needs: {},
};

const page = (items: AppInstallation[], more = false, versions = [{ app: "field/desk", version: "1.3.0", installations: items.length }]) => ({
  items,
  meta: { has_more: more, next_cursor: more ? "c2" : null },
  versions,
});

function show(element: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
}

beforeEach(() => {
  vi.resetAllMocks();
  session.role = "org_admin";
  session.project = null;
  vi.mocked(orgAppApi.installations).mockResolvedValue(page([customer()]));
  vi.mocked(orgAppApi.installation).mockResolvedValue(customer());
  vi.mocked(orgAppApi.installable).mockResolvedValue({ items: [installable] });
  vi.mocked(orgAppApi.people).mockResolvedValue({ people: [], invitations: [] });
  vi.mocked(api.modelCatalogue).mockResolvedValue({ entries: [] } as never);
  vi.mocked(api.pluginProfiles).mockResolvedValue({ items: [] });
  vi.mocked(api.adminSections).mockResolvedValue([]);
  vi.mocked(api.members).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } } as never);
});

describe("the list of customers", () => {
  it("says what an app is and where to get one when there is none", async () => {
    vi.mocked(orgAppApi.installations).mockResolvedValue(page([], false, []));
    show(<AppsPage />);
    expect(await screen.findByText("No customer yet")).toBeInTheDocument();
    expect(screen.getByText(/open them on their phone and never see this console/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See the plugins" })).toHaveAttribute("href", "/library/plugins");
    expect(screen.getByRole("link", { name: "Add a customer" })).toHaveAttribute("href", "/admin/apps/new");
  });

  it("shows one customer: what waits, what to approve, and whom to ask for access", async () => {
    vi.mocked(orgAppApi.installations).mockResolvedValue(
      page([
        customer({ held: 2, waiting_since: new Date(Date.now() - 3 * 3600_000).toISOString() }),
        customer({ slug: "south", customer: "<img src=x onerror=alert(1)>", may_open: false, project: { id: "p2", slug: "south", name: "South" } }),
      ]),
    );
    show(<AppsPage />);
    const table = await screen.findByTestId("apps-table");
    const [north, south] = within(table).getAllByTestId("apps-row");
    expect(within(north!).getByRole("link", { name: "North workshop" })).toHaveAttribute("href", "/admin/apps/customers/north");
    expect(within(north!).getByRole("link", { name: "2 to approve" })).toHaveAttribute("href", "/inbox?project=north");
    expect(within(north!).getByRole("link", { name: "Open the project" })).toHaveAttribute("href", "/p/north");
    // A customer's name is text, never markup.
    expect(south!.textContent).toContain("<img src=x onerror=alert(1)>");
    expect(south!.querySelector("img")).toBeNull();
    expect(within(south!).queryByRole("link", { name: "Open the project" })).toBeNull();
    fireEvent.click(within(south!).getByRole("button", { name: "Ask for access" }));
    expect(south!.textContent).toContain("Ask one of its owners: Ann Archer.");
  });

  it("pages 200 customers, says the versions of all of them and links the update", async () => {
    const many = Array.from({ length: 200 }, (_, n) => customer({ slug: `c${n}`, customer: `Customer ${n}` }));
    vi.mocked(orgAppApi.installations).mockResolvedValue(
      page(many, false, [
        { app: "field/desk", version: "1.3.0", installations: 12 },
        { app: "field/desk", version: "1.4.0", installations: 3 },
      ]),
    );
    show(<AppsPage />);
    const table = await screen.findByTestId("apps-table");
    expect(within(table).getAllByTestId("apps-row")).toHaveLength(25);
    expect(screen.getByTestId("apps-versions").textContent).toContain("12 on 1.3.0, 3 on 1.4.0");
    expect(screen.getByRole("link", { name: "Update customers" })).toHaveAttribute("href", "/admin/apps/updates");
  });

  it("searches and filters on the server", async () => {
    show(<AppsPage />);
    await screen.findByTestId("apps-table");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search a customer" }), { target: { value: " nor " } });
    fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "incomplete" } });
    fireEvent.change(screen.getByRole("combobox", { name: "App" }), { target: { value: "field/desk" } });
    await waitFor(() =>
      expect(orgAppApi.installations).toHaveBeenCalledWith(
        "acme",
        expect.objectContaining({ q: "nor", status: "incomplete", app: "field/desk" }),
      ),
    );
  });

  it("sets the transcription model among those that take audio, and whether partner pages run", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue({
      entries: [
        { model_name: "ears", display_name: "Ears", enabled: true, gateway: { input_modalities: ["audio"] } },
        { model_name: "text-only", display_name: "Text", enabled: true, gateway: { input_modalities: ["text"] } },
        { model_name: "off", display_name: "Off", enabled: false, gateway: { input_modalities: ["audio"] } },
      ],
    } as never);
    show(<AppsPage />);
    const card = await screen.findByTestId("apps-settings");
    const select = within(card).getByRole("combobox", { name: /Model that turns/ });
    await within(card).findByRole("option", { name: "Ears" });
    expect(within(select).getAllByRole("option")).toHaveLength(2);
    fireEvent.change(select, { target: { value: "ears" } });
    fireEvent.click(within(card).getByRole("checkbox"));
    fireEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.updateOrg).toHaveBeenCalledWith("acme", { apps_transcription_model: "ears", app_pages: "off" }),
    );
  });
});

describe("who sees the section", () => {
  it("is the organisation administrator's: a project's owner has no entry and the page reads nothing", async () => {
    const hrefs = (apps: boolean) => adminGroups([], { apps }).flatMap((g) => g.entries.map((e) => e.href));
    expect(hrefs(true)).toContain("/admin/apps");
    expect(hrefs(false)).not.toContain("/admin/apps");
    session.role = "project_owner";
    session.project = "north";
    let seen: string[] = [];
    const Probe = () => {
      seen = useNavGroups("/admin").groups.flatMap((g) => g.entries.map((e) => e.href));
      return null;
    };
    show(<Probe />);
    expect(seen.length).toBeGreaterThan(0);
    expect(seen).not.toContain("/admin/apps");
    show(<AppsPage />);
    show(<CustomerRoute />);
    show(<AddCustomer />);
    expect(await screen.findAllByText(/Only an administrator of the organisation manages apps/)).toHaveLength(3);
    expect(orgAppApi.installations).not.toHaveBeenCalled();
    expect(orgAppApi.installation).not.toHaveBeenCalled();
    expect(orgAppApi.installable).not.toHaveBeenCalled();
  });

  it("names its pages in the trail", () => {
    const section = adminGroups([], { apps: true }).flatMap((g) => g.entries).find((e) => e.href === "/admin/apps")!;
    expect(adminTrail("/admin/apps/new", section).map((s) => s.label)).toEqual(["Apps", "Add a customer"]);
    expect(adminTrail("/admin/apps/customers/north", section)).toHaveLength(2);
  });
});

describe("adding a customer", () => {
  it("is named by a slug that follows the name", () => {
    expect(slugOf("Plomberie Élodie & Fils !")).toBe("plomberie-elodie-fils"); // lang: fr-ok (the accents are the point)
    expect(slugOf("---")).toBe("");
    expect(slugOf("a".repeat(80))).toHaveLength(63);
  });

  it("is one request, and shows the link, its QR code and what is missing", async () => {
    vi.mocked(orgAppApi.install)
      .mockRejectedValueOnce(new ApiError(503, { title: "Unavailable", detail: "Try again" }))
      .mockResolvedValue(
        customer({
          status: "incomplete",
          missing: [{ code: "person", says: "Nobody is invited" }],
          invitations: [
            {
              invitation: { id: "i1", email: "owner@north.test", role: "owner", expires_at: "2027-01-01T00:00:00Z" },
              link: "https://console.test/a/acme/north/join#secret",
              mailed: false,
            },
          ],
        }),
      );
    show(<AddCustomer />);
    await screen.findByRole("option", { name: "Field desk" });
    fireEvent.change(screen.getByRole("textbox", { name: "Customer's name" }), { target: { value: "North workshop" } });
    expect(screen.getByRole("textbox", { name: "Short name, in the address" })).toHaveValue("north-workshop");
    fireEvent.change(screen.getByRole("textbox", { name: /Signature/ }), { target: { value: "North" } });
    fireEvent.change(screen.getByRole("combobox", { name: "E-mail address" }), { target: { value: "owner@north.test" } });
    const create = screen.getByRole("button", { name: "Create the customer" });
    fireEvent.click(create);
    expect(await screen.findByText("Try again")).toBeInTheDocument();
    fireEvent.click(create);
    expect(await screen.findByText("North workshop is added.")).toBeInTheDocument();
    expect(screen.getByText("https://console.test/a/acme/north/join#secret")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "QR code of the invitation link" })).toBeInTheDocument();
    expect(screen.getByText("Nobody is invited.")).toBeInTheDocument();
    const calls = vi.mocked(orgAppApi.install).mock.calls;
    expect(calls).toHaveLength(2);
    expect(calls[1]![1]).toMatchObject({
      plugin: "field",
      app: "desk",
      slug: "north-workshop",
      customer: "North workshop",
      settings: { signature: "North" },
      team: [{ user: "u1", role: "project_owner" }],
      people: [{ email: "owner@north.test", role: "owner" }],
    });
    // The same request again is the same customer.
    expect(calls[1]![2]).toBe(calls[0]![2]);
  });

  it("asks for an owner of the project and for the app's required settings before it sends anything", async () => {
    show(<AddCustomer />);
    await screen.findByRole("option", { name: "Field desk" });
    fireEvent.change(screen.getByRole("textbox", { name: "Customer's name" }), { target: { value: "North" } });
    const create = screen.getByRole("button", { name: "Create the customer" });
    expect(create).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: /Signature/ }), { target: { value: "N" } });
    expect(create).toBeEnabled();
    fireEvent.change(screen.getByRole("combobox", { name: "Role on the project" }), { target: { value: "viewer" } });
    expect(screen.getByText("Name one owner of the project at least.")).toBeInTheDocument();
    expect(create).toBeDisabled();
  });
});

const contract = readFileSync(join(import.meta.dirname, "../../../packages/contracts/openapi.yaml"), "utf8");
const block = contract.slice(contract.indexOf("\n    AppMissing:"));
const CODES = /code: \{ type: string, enum: \[([^\]]+)\]/.exec(block)![1]!.split(",").map((c) => c.trim()) as AppMissing["code"][];

describe("what is missing", () => {
  it("reads the codes of the contract", () => {
    expect(CODES).toContain("sends_alone");
    expect(CODES.length).toBeGreaterThanOrEqual(10);
  });

  it.each(CODES)("says %s in words and offers its gesture", async (code) => {
    vi.mocked(api.orgConnector).mockRejectedValue(new ApiError(404, { title: "Not found" }));
    show(
      <MissingList
        org="acme"
        installation={customer({ missing: [{ code, says: "SERVER SENTENCE", name: "north-mailbox", operation: "send_message", server: "plugin:mail/box" }] })}
        onChanged={() => {}}
        onInvite={() => {}}
        onSettings={() => {}}
      />,
    );
    const item = screen.getByTestId(`missing-${code}`);
    expect(item.textContent).not.toContain("appsAdmin.");
    expect(item.textContent).not.toContain("SERVER SENTENCE");
    await waitFor(() => expect(item.querySelector("a[href], button")).not.toBeNull());
  });

  it("creates the connector under the name given, reserved to the customer's project", async () => {
    vi.mocked(api.orgConnector).mockRejectedValue(new ApiError(404, { title: "Not found" }));
    vi.mocked(api.createPluginServerInstance).mockResolvedValue({} as never);
    const changed = vi.fn();
    show(
      <MissingList
        org="acme"
        installation={customer({ missing: [{ code: "connector", says: "x", name: "north-mailbox", server: "plugin:mail/box" }] })}
        onChanged={changed}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Create the connector “north-mailbox”" }));
    await waitFor(() =>
      expect(api.createPluginServerInstance).toHaveBeenCalledWith("acme", "mail", "box", {
        name: "north-mailbox",
        exclusive_project: "p1",
        serves_as: "mailbox",
      }),
    );
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it("sends the secrets to the connectors' page, never a field of its own", async () => {
    vi.mocked(api.orgConnector).mockResolvedValue({ name: "north-mailbox" } as never);
    const { container } = show(
      <MissingList org="acme" installation={customer({ missing: [{ code: "connector", says: "x", name: "north-mailbox" }] })} onChanged={() => {}} />,
    );
    expect(await screen.findByRole("link", { name: /Type its settings and secrets/ })).toHaveAttribute(
      "href",
      "/connectors/installed/north-mailbox",
    );
    expect(container.querySelector("input[type=password]")).toBeNull();
  });

  it("changes an operation's policy only after the consequence was read", async () => {
    vi.mocked(api.updateConnectorOperation).mockResolvedValue({} as never);
    show(
      <MissingList
        org="acme"
        installation={customer({ missing: [{ code: "sends_alone", says: "x", name: "north-mailbox", operation: "send_message" }] })}
        onChanged={() => {}}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Let it run once the person decided" }));
    expect(screen.getByTestId("confirmation").textContent).toContain("with no other approval");
    expect(api.updateConnectorOperation).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Let it run once the person decided" }));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "north-mailbox", "send_message", { policy: "after_person" }),
    );
  });
});

describe("one customer", () => {
  it("never opens the app by itself, and offers an administrator without access to invite themselves", async () => {
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    vi.mocked(orgAppApi.invite).mockResolvedValue({
      invitation: { id: "i1", email: "me@acme.test", role: "owner", expires_at: "2027-01-01T00:00:00Z" },
      link: "https://console.test/a/acme/north/join#mine",
      mailed: false,
    });
    show(<CustomerRoute />);
    const own = await screen.findByTestId("apps-own");
    expect(within(own).queryByRole("link", { name: "Open the app" })).toBeNull();
    expect(orgAppApi.invite).not.toHaveBeenCalled();
    fireEvent.click(await within(own).findByRole("button", { name: "Invite myself" }));
    await waitFor(() =>
      expect(orgAppApi.invite).toHaveBeenCalledWith("acme", "north", { email: "me@acme.test", display_name: "Me Myself", role: "owner" }),
    );
    expect(await within(own).findByText("https://console.test/a/acme/north/join#mine")).toBeInTheDocument();
    expect(open).not.toHaveBeenCalled();
  });

  it("links the app for who has access, and removes a person only once told what ends", async () => {
    vi.mocked(orgAppApi.people).mockResolvedValue({
      people: [{ id: "g1", email: "ME@acme.test", role: "owner", since: "2026-12-01T00:00:00Z" }],
      invitations: [{ id: "i2", email: "new@north.test", role: "staff", expires_at: "2027-01-01T00:00:00Z" }],
    });
    show(<CustomerRoute />);
    const own = await screen.findByTestId("apps-own");
    expect(await within(own).findByRole("link", { name: "Open the app" })).toHaveAttribute("href", "/a/acme/north");
    const people = screen.getByTestId("apps-people");
    fireEvent.click(await within(people).findByRole("button", { name: "Remove" }));
    expect(within(people).getByTestId("confirmation").textContent).toContain("their sessions on every device");
    expect(orgAppApi.removePerson).not.toHaveBeenCalled();
    fireEvent.click(within(within(people).getByTestId("confirmation")).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(orgAppApi.removePerson).toHaveBeenCalledWith("acme", "north", "g1"));
    fireEvent.click(within(people).getByRole("button", { name: "Revoke" }));
    fireEvent.click(within(within(people).getByTestId("confirmation")).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(orgAppApi.revokeInvitation).toHaveBeenCalledWith("acme", "north", "i2"));
  });

  it("says what removing keeps, what erases it and that the short name is then gone for good", async () => {
    show(<CustomerRoute />);
    const access = await screen.findByTestId("apps-access");
    fireEvent.click(within(access).getByRole("button", { name: "Remove this customer" }));
    const asked = within(access).getByTestId("confirmation").textContent!;
    expect(asked).toContain("Kept: the project “North workshop”");
    expect(asked).toContain("Danger zone");
    expect(asked).toContain("“north” can never be used again");
    expect(orgAppApi.removeInstallation).not.toHaveBeenCalled();
    fireEvent.click(within(access).getByRole("button", { name: "Remove the customer" }));
    await waitFor(() => expect(orgAppApi.removeInstallation).toHaveBeenCalledWith("acme", "north"));
  });

  it("suspends once told what stops, resumes, and asks for an export", async () => {
    vi.mocked(orgAppApi.updateInstallation).mockResolvedValue(customer({ status: "suspended" }));
    vi.mocked(orgAppApi.exportCustomer).mockResolvedValue({ id: "e1", status: "preparing", asked_at: "2026-12-28T00:00:00Z" });
    show(<CustomerRoute />);
    const access = await screen.findByTestId("apps-access");
    fireEvent.click(within(access).getByRole("button", { name: "Suspend" }));
    fireEvent.click(within(within(access).getByTestId("confirmation")).getByRole("button", { name: "Suspend" }));
    await waitFor(() => expect(orgAppApi.updateInstallation).toHaveBeenCalledWith("acme", "north", { status: "suspended" }));
    fireEvent.click(within(access).getByRole("button", { name: "Export this customer's data" }));
    await waitFor(() => expect(orgAppApi.exportCustomer).toHaveBeenCalledWith("acme", "north"));
  });

  it("changes the settings from the app's schema", async () => {
    vi.mocked(orgAppApi.updateInstallation).mockResolvedValue(customer());
    show(<CustomerRoute />);
    fireEvent.click(await screen.findByRole("button", { name: "Change them" }));
    fireEvent.change(await screen.findByRole("textbox", { name: /Signature/ }), { target: { value: "N & sons" } });
    fireEvent.click(within(screen.getByTestId("apps-edit")).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(orgAppApi.updateInstallation).toHaveBeenCalledWith(
        "acme",
        "north",
        expect.objectContaining({ customer: "North workshop", settings: { signature: "N & sons" } }),
      ),
    );
  });
});

describe("a member's own app", () => {
  it("offers no invitation, no copy and no setting, and says whose it is", async () => {
    vi.mocked(orgAppApi.installation).mockResolvedValue(customer({ personal: true, may_open: false, people: 1 }));
    show(<CustomerRoute />);
    expect(await screen.findByText(/A member’s own app/)).toBeInTheDocument();
    expect(screen.queryByTestId("apps-edit")).toBeNull();
    expect(screen.queryByText("Export this customer's data")).toBeNull();
    expect(screen.queryByRole("button", { name: /invit/i })).toBeNull();
    expect(orgAppApi.people).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Suspend" })).toBeInTheDocument();
  });
});
