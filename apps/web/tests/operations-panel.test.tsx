import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  ALL_OPERATIONS,
  countByPolicy,
  filterOperations,
  isCustomised,
  OperationsPanel,
  operationsSummary,
} from "@/components/connectors/operations-panel";
import { api } from "@/lib/api";
import { translate, type MessageKey } from "@/lib/i18n";
import type { ConnectorOperation } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateConnectorOperation: vi.fn().mockResolvedValue({}) } };
});

const op = (name: string, access: "read" | "write", policy: string, extra: Partial<ConnectorOperation> = {}) =>
  ({ name, access, policy, groups: [], description: `does ${name}`, ...extra }) as unknown as ConnectorOperation;

const TOOLS = [
  op("list_streams", "read", "forbidden"),
  op("get_person", "read", "forbidden"),
  op("add_member", "write", "forbidden"),
  op("archive_stream", "write", "approval", { approver_group: "dar" }),
  op("search", "read", "allowed"),
];

function show(operations = TOOLS, atOutpost?: (o: ConnectorOperation) => boolean) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <OperationsPanel org="acme" connector="ada" operations={operations} atOutpost={atOutpost} />
    </QueryClientProvider>,
  );
  return screen.getByTestId("operations-ada");
}

beforeEach(() => vi.mocked(api.updateConnectorOperation).mockClear());

describe("the tools of a connector, readable at a glance", () => {
  it("counts, summarises and filters", () => {
    expect(countByPolicy(TOOLS)).toEqual({ allowed: 1, after_person: 0, approval: 1, forbidden: 3 });
    const t = (key: MessageKey, values?: Record<string, string | number>) => translate("en", key, values);
    expect(operationsSummary(TOOLS, t)).toBe("Tools: 5 · allowed: 1 · on approval: 1");
    expect(operationsSummary([op("a", "read", "forbidden")], t, "operations")).toBe("Operations: 1 · all closed to agents");
    expect(filterOperations(TOOLS, { ...ALL_OPERATIONS, access: "write" }).map((o) => o.name)).toEqual([
      "add_member",
      "archive_stream",
    ]);
    expect(filterOperations(TOOLS, { ...ALL_OPERATIONS, text: "PERSON" }).map((o) => o.name)).toEqual(["get_person"]);
    expect(isCustomised(TOOLS[3]!)).toBe(true);
    expect(isCustomised(TOOLS[0]!)).toBe(false);
  });

  it("filters by the summary's chips and by search, and marks what was customised", () => {
    const panel = show();
    fireEvent.click(within(panel).getByRole("button", { name: "Forbidden 3" }));
    expect(within(panel).queryByTestId("operation-search")).toBeNull();
    expect(within(panel).getByTestId("operation-add_member")).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "All 5" }));
    fireEvent.change(within(panel).getByRole("textbox", { name: "Search the tools of ada" }), { target: { value: "archive" } });
    expect(within(panel).getAllByRole("listitem")).toHaveLength(1);
    expect(within(panel).getByTestId("customised-archive_stream")).toBeInTheDocument();
    expect(within(panel).queryByLabelText("Approver group of archive_stream")).toBeNull();
  });

  it("tightens at once, and confirms before loosening", async () => {
    const panel = show();
    const search = within(panel).getByRole("radiogroup", { name: "Policy of search" });
    fireEvent.click(within(search).getByRole("radio", { name: "Closed" }));
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ada", "search", { policy: "forbidden" }),
    );
    const list = within(panel).getByRole("radiogroup", { name: "Policy of list_streams" });
    fireEvent.click(within(list).getByRole("radio", { name: "Runs by itself" }));
    expect(await screen.findByTestId("confirmation")).toHaveTextContent("Loosen list_streams to “Runs by itself”?");
    expect(api.updateConnectorOperation).toHaveBeenCalledTimes(1);
  });

  it("offers the usual first step when every tool is closed, behind a confirmation", async () => {
    const closed = [op("a_read", "read", "forbidden"), op("b_read", "read", "forbidden"), op("a_write", "write", "forbidden")];
    const panel = show(closed);
    fireEvent.click(within(panel).getByRole("button", { name: "Allow the reads (2)" }));
    const confirmation = await screen.findByTestId("confirmation");
    expect(confirmation).toHaveTextContent("Set the reads (2) to “Runs by itself”?");
    fireEvent.click(within(confirmation).getByRole("button", { name: "Set 2 to “Runs by itself”" }));
    await waitFor(() => expect(api.updateConnectorOperation).toHaveBeenCalledTimes(2));
    expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ada", "a_read", { policy: "allowed" });
    expect(api.updateConnectorOperation).not.toHaveBeenCalledWith("acme", "ada", "a_write", expect.anything());
  });

  it("sets several tools at once, never an outpost's write, which carries its statements", async () => {
    const panel = show(TOOLS, (o) => o.name === "add_member");
    for (const name of ["search", "archive_stream", "add_member"]) {
      fireEvent.click(within(panel).getByRole("checkbox", { name: `Select ${name}` }));
    }
    const bar = within(panel).getByRole("toolbar", { name: "Selected tools" });
    expect(bar).toHaveTextContent("Selected: 3");
    expect(bar).toHaveTextContent("A write at an outpost is set on its own line");
    fireEvent.click(within(bar).getByRole("button", { name: "Forbid" }));
    await waitFor(() => expect(api.updateConnectorOperation).toHaveBeenCalledTimes(2));
    expect(api.updateConnectorOperation).not.toHaveBeenCalledWith("acme", "ada", "add_member", expect.anything());
  });
});

describe("the four policies (S112-66)", () => {
  it("read as they are said, and `after_person` sits between running by itself and waiting", async () => {
    const panel = show();
    const choices = within(panel).getByRole("radiogroup", { name: "Policy of search" });
    expect(within(choices).getAllByRole("radio").map((radio) => radio.closest("label")?.textContent)).toEqual([
      "Runs by itself",
      "Runs once a person decided on the step before",
      "Waits for an approval",
      "Closed",
    ]);
    fireEvent.click(within(choices).getByRole("radio", { name: "Runs once a person decided on the step before" }));
    // From "runs by itself" it tightens: applied at once, nothing to confirm.
    await waitFor(() =>
      expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "ada", "search", { policy: "after_person" }),
    );
    expect(screen.queryByTestId("confirmation")).toBeNull();
  });
});

describe("the tools panel in French (ADR 0241)", () => {
  it("reads every word from the French catalogue", async () => {
    const { loadCatalogue, setLocale } = await import("@/lib/i18n");
    await loadCatalogue("fr");
    setLocale("fr");
    try {
      const panel = show();
      expect(within(panel).getByRole("button", { name: "Interdit 3" })).toBeInTheDocument(); // lang: fr-ok
      expect(within(panel).getByRole("radiogroup", { name: "Politique de search" }).textContent).toContain("S'exécute seule"); // lang: fr-ok
      expect(within(panel).getByRole("button", { name: "Réglages de search" })).toHaveTextContent("Réglages"); // lang: fr-ok
      expect(within(panel).getByRole("textbox", { name: "Chercher dans les outils de ada" })).toBeInTheDocument(); // lang: fr-ok
    } finally {
      setLocale("en");
    }
  });
});
