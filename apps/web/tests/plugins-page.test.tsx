import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PluginsPage from "@/app/library/plugins/page";
import { ApiError } from "@/lib/api";
import { isPending, shortDigest, trustLabel } from "@/lib/plugins";
import type { InstalledPlugin, MeDto } from "@/lib/types";
import {
  ADMIN,
  DIGEST,
  installed,
  MEMBER,
  SERVICENOW,
  SOURCES,
  TRIAGE,
  WAITING,
} from "./plugins-fixtures";

/**
 * OR-1209-plugins: Library → Plugins as one table (rule A, ADR 0265): a row per plugin installed, offered
 * by a source or waiting for approval; search, filters kept in the address, bulk Install, Upgrade and
 * Uninstall for an administrator with each 202 named, and the sources as a second table. What a plugin is
 * and does is on its own page (`plugin-page.test.tsx`).
 */
const { api, session, push, replace, search } = vi.hoisted(() => ({
  api: {
    plugins: vi.fn(),
    checkPluginUpdates: vi.fn(),
    pluginSources: vi.fn(),
    pluginApprovals: vi.fn(),
    installPlugin: vi.fn(),
    upgradePlugin: vi.fn(),
    uninstallPlugin: vi.fn(),
  },
  session: { me: null as MeDto | null },
  push: vi.fn(),
  replace: vi.fn(),
  search: { value: "" },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/library/plugins",
  useRouter: () => ({ push, replace }),
  useSearchParams: () => new URLSearchParams(search.value),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: session.me }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, ...api } };
});

beforeEach(() => {
  search.value = "";
  for (const fn of Object.values(api)) fn.mockReset();
  push.mockReset();
  replace.mockReset();
  session.me = ADMIN;
  api.plugins.mockResolvedValue({ items: [SERVICENOW, TRIAGE] });
  api.pluginSources.mockResolvedValue({ sources: SOURCES });
  api.pluginApprovals.mockResolvedValue({ items: [WAITING] });
});

function page() {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <PluginsPage />
    </QueryClientProvider>,
  );
}

const names = () =>
  within(screen.getByTestId("plugins-table"))
    .getAllByRole("row")
    .map((row) => row.getAttribute("data-testid"))
    .filter((id): id is string => !!id && id.startsWith("plugin-"));

const tick = (name: string) =>
  fireEvent.click(
    within(screen.getByTestId(`plugin-${name}`)).getByRole("checkbox"),
  );

describe("the plugins page's pure parts", () => {
  it("tells a 202 from a 201 by its status, shortens a digest and says a trust policy", () => {
    expect(
      isPending({ status: "pending_approval", approval_id: "x", reason: "r" }),
    ).toBe(true);
    expect(isPending(SERVICENOW)).toBe(false);
    expect(shortDigest(DIGEST)).toBe("sha256:ab12ab12ab12");
    expect(trustLabel(SOURCES[0]!.trust)).toMatch(
      /tranibor-agents.*token\.actions/,
    );
    expect(trustLabel(SOURCES[1]!.trust)).toContain("sha256:9c2e");
    expect(trustLabel({ mode: "none" })).toMatch(/Offline/);
  });
});

describe("Library → Plugins", () => {
  it("lists one row per plugin, installed or offered or waiting, each opening its own page", async () => {
    page();
    const row = await screen.findByTestId("plugin-servicenow");
    expect(row.tagName).toBe("TR");
    expect(row).toHaveTextContent("Default");
    expect(row).toHaveTextContent("0.2.0 available");
    expect(row).toHaveTextContent("the platform (a default plugin)");
    expect(row).toHaveTextContent(
      "Agents 1 · Skills 1 · Templates 1 · Evals 1 · Procedures 1 · Servers 1",
    );
    expect(
      within(row).getByRole("link", { name: /^servicenow/ }),
    ).toHaveAttribute("href", "/library/plugins/servicenow");
    // Rows that need a person come first: waiting, then updates, then installed, then what can be installed.
    expect(names()).toEqual([
      "plugin-hello",
      "plugin-servicenow",
      "plugin-triage",
      "plugin-notes",
    ]);
    expect(screen.getByTestId("plugin-hello")).toHaveTextContent(
      "Waiting for approval",
    );
    expect(screen.getByTestId("plugin-notes")).toHaveTextContent(
      "Not installed",
    );
    expect(screen.getByTestId("plugin-notes")).toHaveTextContent("0.3.0");
    expect(
      within(screen.getByTestId("plugin-hello")).getByRole("link", {
        name: /^hello/,
      }),
    ).toHaveAttribute("href", "/library/plugins/hello");
    // What a plugin brought in detail, its servers and its gestures are on its page, not in the list.
    expect(screen.queryByTestId("server-servicenow")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Upgrade to/ })).toBeNull();
    expect(screen.queryByTestId("approval-pa-1")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Approve and install" }),
    ).toBeNull();
  });

  it("finds a plugin by its name, a content id or its version", async () => {
    page();
    await screen.findByTestId("plugin-servicenow");
    fireEvent.change(screen.getAllByRole("searchbox")[0]!, {
      target: { value: "incident-triager" },
    });
    expect(names()).toEqual(["plugin-servicenow"]);
    fireEvent.change(screen.getAllByRole("searchbox")[0]!, {
      target: { value: "0.3.0" },
    });
    expect(names()).toEqual(["plugin-notes"]);
  });

  it("keeps its filters in the address: the status read, the status changed", async () => {
    search.value = "status=updates";
    page();
    await screen.findByTestId("plugin-servicenow");
    expect(names()).toEqual(["plugin-servicenow", "plugin-triage"]);
    expect(screen.getByRole("button", { name: /^Updates/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      screen.getByRole("button", { name: "Updates (2)" }),
    ).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: /^Waiting for approval/ }),
    );
    expect(replace).toHaveBeenCalledWith("/library/plugins?status=waiting", {
      scroll: false,
    });
    fireEvent.click(screen.getByRole("button", { name: /^All/ }));
    expect(replace).toHaveBeenLastCalledWith("/library/plugins", {
      scroll: false,
    });
  });

  it("narrows to one source from the address or from the selector", async () => {
    search.value = "source=northwind&status=available";
    page();
    await screen.findByTestId("plugin-notes");
    expect(names()).toEqual(["plugin-hello", "plugin-notes"]);
    fireEvent.change(
      screen.getByRole("combobox", { name: "Filter by source" }),
      { target: { value: "partner" } },
    );
    expect(replace).toHaveBeenCalledWith(
      "/library/plugins?status=available&source=partner",
      { scroll: false },
    );
  });

  it("an empty filter still shows the filters, and says so", async () => {
    search.value = "source=partner";
    page();
    expect(
      await screen.findByText("No plugin matches this filter."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("group", { name: "Show the plugins that" }),
    ).toBeInTheDocument();
  });

  it("says so when there is no plugin at all", async () => {
    api.plugins.mockResolvedValue({ items: [] });
    api.pluginSources.mockResolvedValue({ sources: [] });
    api.pluginApprovals.mockResolvedValue({ items: [] });
    page();
    expect(await screen.findByText("No plugin yet")).toBeInTheDocument();
    expect(await screen.findByText("No source declared")).toBeInTheDocument();
  });

  it("lists the sources as a table, with each trust and what could not be read", async () => {
    page();
    expect(await screen.findByTestId("trust-northwind")).toHaveTextContent(
      "keyless",
    );
    const partner = screen.getByTestId("source-partner");
    expect(partner).toHaveTextContent("did not answer");
    expect(screen.getByTestId("source-northwind")).toHaveTextContent("Read");
    expect(
      within(partner).getByRole("link", { name: "partner" }),
    ).toHaveAttribute("href", "/library/plugins?source=partner");
    expect(screen.getByTestId("source-error-partner")).toHaveTextContent(
      "the plugins it offers are missing from this list",
    );
  });

  it("shows the shape of the list while it is read, then the rows, even before the sources answer (OR-1204-13)", async () => {
    let answer: (value: { items: InstalledPlugin[] }) => void = () => undefined;
    api.plugins.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    api.pluginSources.mockReturnValue(new Promise(() => undefined));
    page();
    const skeleton = await screen.findByTestId("plugins-skeleton");
    expect(screen.getAllByTestId("plugins-skeleton")).toHaveLength(1);
    expect(skeleton).toHaveAttribute("aria-busy", "true");
    expect(skeleton).toHaveAccessibleName(/installed plugins/i);
    answer({ items: [SERVICENOW] });
    expect(await screen.findByTestId("plugin-servicenow")).toBeInTheDocument();
    expect(screen.queryByTestId("plugins-skeleton")).toBeNull();
    expect(screen.getByTestId("plugins-sources-reading")).toHaveAttribute(
      "aria-busy",
      "true",
    );
  });

  it("uninstalls the ticked plugins from the table, once confirmed, and names each refusal", async () => {
    api.uninstallPlugin.mockImplementation(
      async (_org: string, name: string) => {
        if (name === "servicenow")
          throw new ApiError(409, { title: "a project pins its agent" });
        return {
          name,
          version: "1.0.0",
          removed: { agents: [], skills: [] },
          kept: { agents: [], skills: [] },
        };
      },
    );
    page();
    await screen.findByTestId("plugin-servicenow");
    tick("servicenow");
    tick("triage");
    fireEvent.click(screen.getByRole("button", { name: "Uninstall" }));
    expect(api.uninstallPlugin).not.toHaveBeenCalled();
    expect(
      await screen.findByText(
        /Uninstall 2 plugin\(s\): servicenow 0\.1\.0, triage 1\.0\.0\?/,
      ),
    ).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Uninstall" });
    fireEvent.click(buttons[buttons.length - 1]!);
    const outcome = await screen.findByTestId("plugins-bulk-outcome");
    expect(outcome).toHaveTextContent("Done for 1.");
    expect(outcome).toHaveTextContent("servicenow: a project pins its agent");
    expect(api.uninstallPlugin).toHaveBeenCalledWith("acme", "triage");
  });

  it("refuses to uninstall a plugin that is not installed", async () => {
    page();
    await screen.findByTestId("plugin-servicenow");
    tick("notes");
    expect(screen.getByRole("button", { name: "Uninstall" })).toBeDisabled();
  });

  it("upgrades the ticked plugins after a confirmation, and names the one that waits for a second administrator", async () => {
    api.upgradePlugin.mockImplementation(async (_org: string, name: string) =>
      name === "servicenow"
        ? {
            status: "pending_approval",
            approval_id: "pa-3",
            reason: "it brings the server `servicenow`",
          }
        : {
            plugin: { ...TRIAGE, version: "1.2.0", latest: null },
            previous_version: "1.0.0",
            offered: [],
            held: [
              { agent: "triage-lead", version: 3, reason: "78% of cases pass" },
            ],
          },
    );
    page();
    await screen.findByTestId("plugin-servicenow");
    tick("servicenow");
    tick("triage");
    expect(screen.getByRole("button", { name: "Upgrade" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Upgrade" }));
    expect(api.upgradePlugin).not.toHaveBeenCalled();
    expect(
      await screen.findByText(
        /servicenow 0\.1\.0 → 0\.2\.0, triage 1\.0\.0 → 1\.2\.0/,
      ),
    ).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Upgrade" });
    fireEvent.click(buttons[buttons.length - 1]!);
    const outcome = await screen.findByTestId("plugins-bulk-outcome");
    expect(api.upgradePlugin).toHaveBeenCalledWith("acme", "servicenow", {
      version: "0.2.0",
    });
    expect(api.upgradePlugin).toHaveBeenCalledWith("acme", "triage", {
      version: "1.2.0",
    });
    // A 202 is not a success: one is done, one waits and is named with its reason.
    expect(outcome).toHaveTextContent("Done for 1.");
    const waiting = screen.getByTestId("plugins-bulk-waiting");
    expect(waiting).toHaveTextContent("servicenow 0.2.0");
    expect(waiting).toHaveTextContent("it brings the server `servicenow`");
    expect(waiting).not.toHaveTextContent("triage");
    // An upgrade whose agent its suites refuse is done, and says which agent still answers as before.
    const held = screen.getByTestId("plugins-held");
    expect(held).toHaveTextContent("triage-lead: version 3 is saved");
    expect(held).toHaveTextContent("78% of cases pass");
  });

  it("refuses to upgrade a plugin that has no newer version", async () => {
    api.plugins.mockResolvedValue({ items: [installed("notes")] });
    page();
    await screen.findByTestId("plugin-notes");
    tick("notes");
    expect(screen.getByRole("button", { name: "Upgrade" })).toBeDisabled();
  });

  it("installs the ticked plugins at the version their one source offers, and refuses what cannot be", async () => {
    api.installPlugin.mockResolvedValue(
      installed("notes", { version: "0.3.0" }),
    );
    page();
    await screen.findByTestId("plugin-notes");
    tick("notes");
    expect(screen.getByRole("button", { name: "Install" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Upgrade" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    expect(api.installPlugin).not.toHaveBeenCalled();
    expect(
      await screen.findByText(
        /Install 1 plugin\(s\): notes 0\.3\.0 \(northwind\)\?/,
      ),
    ).toBeInTheDocument();
    const buttons = screen.getAllByRole("button", { name: "Install" });
    fireEvent.click(buttons[buttons.length - 1]!);
    await waitFor(() =>
      expect(api.installPlugin).toHaveBeenCalledWith("acme", {
        source: "northwind",
        name: "notes",
        version: "0.3.0",
      }),
    );
    expect(await screen.findByTestId("plugins-bulk-outcome")).toHaveTextContent(
      "Done for 1.",
    );
    expect(screen.queryByTestId("plugins-bulk-waiting")).toBeNull();

    // An installed plugin or a request that waits is installed from its page, not from here.
    tick("notes");
    tick("triage");
    expect(screen.getByRole("button", { name: "Install" })).toBeDisabled();
    tick("triage");
    tick("hello");
    expect(screen.getByRole("button", { name: "Install" })).toBeDisabled();
  });

  it("an install answered 202 is reported as waiting, not done", async () => {
    api.installPlugin.mockResolvedValue({
      status: "pending_approval",
      approval_id: "pa-2",
      reason: "it brings the server `notes`",
    });
    page();
    await screen.findByTestId("plugin-notes");
    tick("notes");
    fireEvent.click(screen.getByRole("button", { name: "Install" }));
    const buttons = await screen.findAllByRole("button", { name: "Install" });
    fireEvent.click(buttons[buttons.length - 1]!);
    expect(await screen.findByTestId("plugins-bulk-outcome")).toHaveTextContent(
      "Done for 0.",
    );
    expect(screen.getByTestId("plugins-bulk-waiting")).toHaveTextContent(
      "notes 0.3.0",
    );
  });

  it("a member reads everything, and every gesture is disabled with the reason", async () => {
    session.me = MEMBER;
    page();
    await screen.findByTestId("plugin-servicenow");
    expect(screen.getByTestId("plugins-rights")).toHaveTextContent(
      "Only an organisation administrator",
    );
    // Whatever is ticked, the bulk gestures stay disabled (ADR 0074).
    tick("notes");
    expect(screen.getByRole("button", { name: "Install" })).toBeDisabled();
    tick("notes");
    tick("triage");
    expect(screen.getByRole("button", { name: "Upgrade" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Uninstall" })).toBeDisabled();
    const check = screen.getByRole("button", { name: "Check for updates" });
    expect(check).toBeDisabled();
    expect(check).toHaveAttribute("aria-describedby", "plugins-not-admin");
    expect(api.installPlugin).not.toHaveBeenCalled();
    expect(api.checkPluginUpdates).not.toHaveBeenCalled();
  });
});

describe("checking the sources for new versions", () => {
  it("reads the sources now and offers the upgrade the kept copy did not know", async () => {
    api.plugins.mockResolvedValue({ items: [installed("notes")] });
    api.checkPluginUpdates.mockResolvedValue({
      items: [installed("notes", { latest: "1.1.0" })],
    });
    page();
    const row = await screen.findByTestId("plugin-notes");
    expect(row).not.toHaveTextContent("available");
    const sourcesRead = api.pluginSources.mock.calls.length;

    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByTestId("outcome-checked")).toHaveTextContent(
      "Available: notes 1.1.0.",
    );
    expect(api.checkPluginUpdates).toHaveBeenCalledWith("acme");
    await waitFor(() =>
      expect(screen.getByTestId("plugin-notes")).toHaveTextContent(
        "1.1.0 available",
      ),
    );
    await waitFor(() =>
      expect(api.pluginSources.mock.calls.length).toBeGreaterThan(sourcesRead),
    );
  });

  it("says so when every plugin is at its newest version", async () => {
    api.checkPluginUpdates.mockResolvedValue({ items: [installed("notes")] });
    page();
    await screen.findByTestId("plugin-servicenow");
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByTestId("outcome-checked")).toHaveTextContent(
      "Every installed plugin is at the newest",
    );
  });

  it("shows the API's refusal and keeps the list it had", async () => {
    api.checkPluginUpdates.mockRejectedValue(
      new ApiError(403, { title: "Forbidden", detail: "the administrator's" }),
    );
    page();
    await screen.findByTestId("plugin-servicenow");
    fireEvent.click(screen.getByRole("button", { name: "Check for updates" }));
    expect(await screen.findByText("the administrator's")).toBeInTheDocument();
    expect(screen.getByTestId("plugin-servicenow")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Check for updates" }),
    ).toBeEnabled();
  });
});
