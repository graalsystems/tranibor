import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import PluginPage from "@/app/library/plugins/[name]/page";
import { ApiError } from "@/lib/api";
import { LOCALE_KEY } from "@/lib/i18n";
import type { MeDto, PluginRequirement } from "@/lib/types";
import {
  ADMIN,
  DEFAULT_INSTANCE,
  PROFILE,
  SERVICENOW,
  SOURCES,
  TRIAGE,
  WAITING,
} from "./plugins-fixtures";

/**
 * S102-20: a plugin whose required plugins the organisation lacks. The refusal says, in the console's
 * language, which plugins the gesture will also install and offers the button that asks again with
 * `with_required`; the success says what was installed alongside; a request that waits says its reasons in
 * the console's language, the API's English sentence only when it has no structured reasons.
 */
const { api, session } = vi.hoisted(() => ({
  api: {
    plugins: vi.fn(),
    pluginSources: vi.fn(),
    pluginApprovals: vi.fn(),
    pluginProfiles: vi.fn(),
    pluginServerInstances: vi.fn(),
    installPlugin: vi.fn(),
    upgradePlugin: vi.fn(),
    getProcedure: vi.fn(),
  },
  session: { me: null as MeDto | null },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/library/plugins",
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: session.me }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...api } };
});

const NOTES: PluginRequirement = {
  name: "notes",
  range: ">=1.0.0,<2",
  version: "1.0.1",
  required_by: "servicenow",
  needs_approval: false,
};
const SHELF: PluginRequirement = {
  name: "shelf",
  range: "^1.0",
  version: "1.0.0",
  required_by: "servicenow",
  needs_approval: true,
};

function refusal(code: string, required: PluginRequirement[]): ApiError {
  return new ApiError(422, {
    title: "Unprocessable entity",
    detail: "`servicenow` requires `notes`, not installed",
    code,
    required_plugins: required,
  });
}

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  session.me = ADMIN;
  api.plugins.mockResolvedValue({ items: [SERVICENOW, TRIAGE] });
  api.pluginSources.mockResolvedValue({ sources: SOURCES });
  api.pluginApprovals.mockResolvedValue({ items: [] });
  api.pluginProfiles.mockResolvedValue({ items: [PROFILE] });
  api.pluginServerInstances.mockResolvedValue({ items: [DEFAULT_INSTANCE] });
});

afterEach(() => {
  window.localStorage.removeItem(LOCALE_KEY);
});

async function pluginPage(name: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense fallback="…">
          <PluginPage params={Promise.resolve({ name })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
}

describe("required plugins", () => {
  it("an upgrade refused for a missing required plugin offers to install it and replays with with_required", async () => {
    api.upgradePlugin
      .mockRejectedValueOnce(refusal("required_plugins_missing", [NOTES]))
      .mockResolvedValueOnce({
        plugin: { ...SERVICENOW, version: "0.2.0", latest: null },
        previous_version: "0.1.0",
        offered: [],
        held: [],
        also_installed: [{ name: "notes", version: "1.0.1" }],
      });
    await pluginPage("servicenow");
    const card = await screen.findByTestId("installed-servicenow");
    fireEvent.click(
      within(card).getByRole("button", { name: "Upgrade to 0.2.0" }),
    );
    const panel = await screen.findByTestId("required-plugins");
    expect(panel).toHaveTextContent(
      "This gesture also installs, from the same source and before it: notes 1.0.1.",
    );
    expect(screen.queryByText(/not installed/)).toBeNull(); // not the API's English sentence
    fireEvent.click(
      within(panel).getByRole("button", { name: "Install them and upgrade" }),
    );
    await waitFor(() =>
      expect(api.upgradePlugin).toHaveBeenLastCalledWith(
        "acme",
        "servicenow",
        { version: "0.2.0", with_required: true },
      ),
    );
    expect(api.upgradePlugin.mock.calls[0]?.[2]).toEqual({ version: "0.2.0" });
    expect(await screen.findByTestId("outcome-also-installed")).toHaveTextContent(
      "Also installed, as it requires them: notes 1.0.1.",
    );
    expect(screen.queryByTestId("required-plugins")).toBeNull();
  });

  it("an install refused the same way installs them and the plugin, which then waits with its reasons", async () => {
    api.installPlugin
      .mockRejectedValueOnce(
        refusal("required_plugins_missing", [{ ...NOTES, required_by: "notes" }]),
      )
      .mockResolvedValueOnce({
        status: "pending_approval",
        approval_id: "pa-9",
        reason: "it brings the server `notes` (ghcr.io/acme/notes@sha256:1)",
        reasons: [
          { kind: "server", name: "notes", detail: "ghcr.io/acme/notes@sha256:1" },
        ],
        also_installed: [{ name: "notes-base", version: "1.0.1" }],
      });
    await pluginPage("notes");
    const entry = await screen.findByTestId("entry-northwind-notes");
    fireEvent.click(within(entry).getByRole("button", { name: "Install" }));
    const panel = await within(entry).findByTestId("required-plugins");
    fireEvent.click(
      within(panel).getByRole("button", { name: "Install them and install" }),
    );
    await waitFor(() =>
      expect(api.installPlugin).toHaveBeenLastCalledWith("acme", {
        source: "northwind",
        name: "notes",
        version: "0.3.0",
        with_required: true,
      }),
    );
    const note = await screen.findByTestId("outcome-pending");
    expect(note).toHaveTextContent(
      "Reason: it brings the server notes (ghcr.io/acme/notes@sha256:1)",
    );
    expect(screen.getByTestId("outcome-also-installed")).toHaveTextContent(
      "notes-base 1.0.1",
    );
  });

  it("an unknown refusal is said as the API wrote it, with no offer to install anything", async () => {
    api.installPlugin.mockRejectedValueOnce(
      new ApiError(422, {
        title: "Unprocessable entity",
        detail: "the plugin is not valid",
      }),
    );
    await pluginPage("notes");
    const entry = await screen.findByTestId("entry-northwind-notes");
    fireEvent.click(within(entry).getByRole("button", { name: "Install" }));
    expect(
      await within(entry).findByText("the plugin is not valid"),
    ).toBeInTheDocument();
    expect(within(entry).queryByTestId("required-plugins")).toBeNull();
  });

  it("says the reasons of a request that waits in French, and a required plugin that needs approval", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    api.installPlugin.mockResolvedValueOnce({
      status: "pending_approval",
      approval_id: "pa-9",
      reason: "it brings the server `notes` (img); its skill `skills/greet` is high risk (script)",
      reasons: [
        { kind: "server", name: "notes", detail: "img" },
        { kind: "skill_risk", name: "skills/greet", detail: "script" },
      ],
    });
    await pluginPage("notes");
    const entry = await screen.findByTestId("entry-northwind-notes");
    fireEvent.click(within(entry).getByRole("button", { name: "Installer" }));
    const note = await screen.findByTestId("outcome-pending");
    expect(note).toHaveTextContent(
      "il apporte le serveur notes (img) ; sa compétence skills/greet est à haut risque (script)", // lang: fr-ok
    );
    expect(note).not.toHaveTextContent("it brings the server");

    api.installPlugin.mockRejectedValueOnce(
      refusal("required_plugin_needs_approval", [NOTES, SHELF]),
    );
    fireEvent.click(within(entry).getByRole("button", { name: "Installer" }));
    expect(await within(entry).findByText(/Rien n'a été installé/)).toHaveTextContent( // lang: fr-ok
      "Rien n'a été installé : shelf 1.0.0 nécessite l'approbation d'un second administrateur.", // lang: fr-ok
    );
    expect(within(entry).queryByTestId("required-plugins")).toBeNull();
  });

  it("keeps the API's sentence for an approval recorded without structured reasons", async () => {
    api.pluginApprovals.mockResolvedValue({ items: [WAITING] });
    await pluginPage("hello");
    expect(await screen.findByTestId("approval-pa-1")).toHaveTextContent(
      WAITING.reason,
    );
  });
});
