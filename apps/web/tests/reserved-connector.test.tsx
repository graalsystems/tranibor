import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { OrgConnector } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/** ADR 0393: a reserved connector says for whom it is kept, and offers no availability to change. */
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));

const { mailbox } = vi.hoisted(() => ({
  mailbox: {
    name: "mail-hr",
    kind: "mcp",
    type: "mcp",
    status: "connected",
    config: { url: "https://mail.example.test/mcp" },
    secrets: [],
    operations: [],
    availability: "selected_projects",
    enabled_projects: [],
    exclusive_project: "acme:hr",
    serves_as: "mailbox",
  } as unknown as OrgConnector,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(async () => mailbox),
      connectorTypes: vi.fn().mockResolvedValue([]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

describe("a reserved connector", () => {
  it("names its project and the name its workflows use, with no availability to pick", async () => {
    showConnector("mail-hr");
    const note = await screen.findByTestId("reserved-to");
    expect(note.textContent).toBe(
      "Reserved to the project acme:hr, whose workflows call it mailbox",
    );
    expect(screen.queryByRole("option", { name: "Selected projects" })).toBeNull();
  });
});
