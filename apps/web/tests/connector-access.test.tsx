import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { slugsOf } from "@/components/connectors/connector-access";
import { ApiError } from "@/lib/api";
import type { ConnectorType, OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * OR-1209-03 (ADR 0279): the connector's page says who manages it and who uses it, as two lists of
 * groups with the organisation's own as suggestions; saving sends both, each slug once, and the API's
 * refusal (only an organisation administrator saves them) is shown rather than swallowed.
 */
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed/dns-ovh",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const { dns, update } = vi.hoisted(() => ({
  update: vi.fn(),
  dns: {
    name: "dns-ovh",
    kind: "mcp",
    type: "mcp",
    status: "ok",
    config: {},
    secrets: [],
    operations: [],
    availability: "all_projects",
    enabled_projects: [],
    manager_groups: ["ops"],
    user_groups: [],
    server: null,
  } as unknown as OrgConnector,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(async () => dns),
      updateOrgConnector: update,
      orgGroups: vi.fn().mockResolvedValue({
        items: [
          { slug: "infrastructure-admins", name: "Infrastructure admins" },
          { slug: "ops", name: "Operations" },
        ],
        meta: { has_more: false },
      }),
      projects: vi
        .fn()
        .mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([] as ConnectorType[]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

beforeEach(() => {
  update.mockReset().mockResolvedValue({});
});

describe("slugsOf", () => {
  it("keeps each group once, in the order typed", () => {
    expect(slugsOf(" a, b ,a,, c")).toEqual(["a", "b", "c"]);
    expect(slugsOf("")).toEqual([]);
  });
});

describe("the Access fact of a connector's page", () => {
  it("shows who manages and who uses it, with the organisation's groups as suggestions", async () => {
    showConnector("dns-ovh");
    const form = await screen.findByTestId("connector-access-dns-ovh");
    expect(within(form).getByLabelText("Managed by (groups)")).toHaveValue(
      "ops",
    );
    expect(within(form).getByLabelText("Used by (groups)")).toHaveValue("");
    await waitFor(() =>
      expect(
        form.querySelector("datalist")?.querySelectorAll("option"),
      ).toHaveLength(2),
    );
    expect(
      within(form).getByRole("button", { name: "Save access" }),
    ).toBeDisabled();
  });

  it("saves both lists, each slug once", async () => {
    showConnector("dns-ovh");
    const form = await screen.findByTestId("connector-access-dns-ovh");
    fireEvent.change(within(form).getByLabelText("Used by (groups)"), {
      target: { value: "infrastructure-admins, infrastructure-admins" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Save access" }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith("acme", "dns-ovh", {
        manager_groups: ["ops"],
        user_groups: ["infrastructure-admins"],
      }),
    );
  });

  it("shows the API's refusal", async () => {
    update.mockImplementation(async () => {
      throw new ApiError(403, {
        title: "Forbidden",
        detail:
          "who manages and who uses the connector are decided by the administrator",
      });
    });
    showConnector("dns-ovh");
    const form = await screen.findByTestId("connector-access-dns-ovh");
    fireEvent.change(within(form).getByLabelText("Managed by (groups)"), {
      target: { value: "" },
    });
    fireEvent.click(within(form).getByRole("button", { name: "Save access" }));
    expect(
      await within(form).findByText(/decided by the administrator/),
    ).toBeInTheDocument();
  });
});
