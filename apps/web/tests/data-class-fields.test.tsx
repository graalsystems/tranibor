import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OperationDataClass } from "@/components/connectors/connector-data-class";
import { KnowledgeDataClass } from "@/components/knowledge-data-class";
import { ProjectDataClass } from "@/components/project-settings/data-class-card";
import { api, ApiError } from "@/lib/api";
import type { ConnectorOperation, KnowledgeBase, OrgConnector, ProjectDto } from "@/lib/types";
import { showConnector } from "./installed-connector-kit";

/**
 * Where a source is classified (S106-19, ADR 0351 §3): a connector, one of its operations, a knowledge base and a
 * project's floor. Each saves through the resource's own PATCH and is read-only for who may not change it.
 */
vi.mock("next/navigation", () => ({
  usePathname: () => "/connectors/installed/entra",
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
const who = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { memberships: [{ org: "acme", project_slug: null, role: who.role }] } }),
}));

const entra = vi.hoisted(
  () =>
    ({
      name: "entra",
      kind: "identity",
      type: "entra",
      status: "ok",
      config: {},
      secrets: [],
      operations: [],
      availability: "all_projects",
      enabled_projects: [],
      data_class: null,
      data_class_declared: "secret",
    }) as unknown as OrgConnector,
);

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgConnector: vi.fn(),
      updateOrgConnector: vi.fn(),
      updateConnectorOperation: vi.fn(),
      updateKnowledgeBase: vi.fn(),
      dataPolicy: vi.fn(),
      project: vi.fn(),
      updateProject: vi.fn(),
      orgGroups: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      projects: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false } }),
      connectorTypes: vi.fn().mockResolvedValue([]),
      listProcedures: vi.fn().mockResolvedValue([]),
    },
  };
});

function wrap(ui: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  who.role = "org_admin";
  vi.mocked(api.orgConnector).mockReset().mockImplementation(async () => structuredClone(entra));
  vi.mocked(api.updateOrgConnector).mockReset().mockResolvedValue({} as never);
  vi.mocked(api.updateConnectorOperation).mockReset().mockResolvedValue({} as never);
  vi.mocked(api.updateKnowledgeBase).mockReset().mockResolvedValue({} as never);
  vi.mocked(api.dataPolicy).mockReset().mockResolvedValue({ mode: "off", default_class: "internal", rules: { public: [{}], internal: [{}], secret: [{}] } });
});
afterEach(cleanup);

describe("a connector's data class", () => {
  const field = async () => within(await screen.findByTestId("connector-data-class-entra"));

  it("shows what the server declares and the default an unset class takes", async () => {
    showConnector("entra");
    const f = await field();
    expect(f.getByTestId("connector-data-class-entra-declared")).toHaveTextContent("Declared by the server: secret");
    expect(f.getByRole("combobox", { name: "Data class" })).toHaveValue("");
    expect(f.getByRole("option", { name: "Not set — uses the organisation's default (internal)" })).toBeInTheDocument();
  });

  it("warns when the administrator goes below the declared class, and not at or above it", async () => {
    showConnector("entra");
    const f = await field();
    const select = f.getByRole("combobox", { name: "Data class" });
    expect(f.queryByTestId("connector-data-class-entra-warning")).toBeNull();
    fireEvent.change(select, { target: { value: "internal" } });
    expect(f.getByTestId("connector-data-class-entra-warning")).toHaveTextContent(
      "The server says it serves secret data. Classifying it lower lets models that may not see secret data read it.",
    );
    fireEvent.change(select, { target: { value: "public" } });
    expect(f.getByTestId("connector-data-class-entra-warning")).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "secret" } });
    expect(f.queryByTestId("connector-data-class-entra-warning")).toBeNull();
  });

  it("saves through the connector's PATCH, and a lower class is allowed", async () => {
    showConnector("entra");
    const f = await field();
    expect(f.getByRole("button", { name: "Save the class" })).toBeDisabled();
    fireEvent.change(f.getByRole("combobox", { name: "Data class" }), { target: { value: "internal" } });
    fireEvent.click(f.getByRole("button", { name: "Save the class" }));
    await waitFor(() => expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "entra", { data_class: "internal" }));
  });

  it("clears the class with null when set back to Not set", async () => {
    entra.data_class = "internal";
    try {
      showConnector("entra");
      const f = await field();
      fireEvent.change(f.getByRole("combobox", { name: "Data class" }), { target: { value: "" } });
      fireEvent.click(f.getByRole("button", { name: "Save the class" }));
      await waitFor(() => expect(api.updateOrgConnector).toHaveBeenCalledWith("acme", "entra", { data_class: null }));
    } finally {
      entra.data_class = null;
    }
  });

  it("shows the API's refusal", async () => {
    vi.mocked(api.updateOrgConnector).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "Only an administrator classifies a connector." }));
    showConnector("entra");
    const f = await field();
    fireEvent.change(f.getByRole("combobox", { name: "Data class" }), { target: { value: "public" } });
    fireEvent.click(f.getByRole("button", { name: "Save the class" }));
    expect(await f.findByText("Only an administrator classifies a connector.")).toBeInTheDocument();
  });

  it("is read-only for who may not classify, with the sentence", async () => {
    who.role = "contributor";
    showConnector("entra");
    const f = await field();
    expect(f.getByRole("combobox", { name: "Data class" })).toBeDisabled();
    expect(f.queryByRole("button", { name: "Save the class" })).toBeNull();
    expect(f.getByText("Only an organisation administrator can classify this.")).toBeInTheDocument();
    expect(f.getByTestId("connector-data-class-entra-declared")).toBeInTheDocument();
  });
});

describe("an operation's data class", () => {
  const operation = { name: "read_user", access: "read", policy: "allowed", groups: [], data_class: null } as unknown as ConnectorOperation;

  it("is its own class or the same as the connector, and saves through the operation's PATCH", async () => {
    wrap(<OperationDataClass org="acme" connector="entra" operation={operation} />);
    const f = within(screen.getByTestId("operation-data-class-read_user"));
    const select = f.getByRole("combobox", { name: "Data class of read_user" });
    expect(select).toHaveValue("");
    expect(f.getByRole("option", { name: "Same as the connector" })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "secret" } });
    fireEvent.click(f.getByRole("button", { name: "Save the class" }));
    await waitFor(() => expect(api.updateConnectorOperation).toHaveBeenCalledWith("acme", "entra", "read_user", { data_class: "secret" }));
  });

  it("is read-only for who may not classify", () => {
    who.role = "contributor";
    wrap(<OperationDataClass org="acme" connector="entra" operation={{ ...operation, data_class: "secret" }} />);
    const f = within(screen.getByTestId("operation-data-class-read_user"));
    expect(f.getByRole("combobox")).toBeDisabled();
    expect(f.getByRole("combobox")).toHaveValue("secret");
    expect(f.getByText("Only an organisation administrator can classify this.")).toBeInTheDocument();
  });
});

describe("a knowledge base's data class", () => {
  const base = { slug: "runbooks", name: "Runbooks", restricted: false, data_class: null } as unknown as KnowledgeBase;

  it("saves through the base's PATCH", async () => {
    const onChange = vi.fn();
    wrap(<KnowledgeDataClass org="acme" base={base} onChange={onChange} />);
    const f = within(screen.getByTestId("knowledge-data-class"));
    fireEvent.change(f.getByRole("combobox", { name: "Data class" }), { target: { value: "internal" } });
    fireEvent.click(f.getByRole("button", { name: "Save the class" }));
    await waitFor(() => expect(api.updateKnowledgeBase).toHaveBeenCalledWith("acme", "runbooks", { data_class: "internal" }));
    await waitFor(() => expect(onChange).toHaveBeenCalled());
  });

  it("is fixed to secret when the base is restricted, with the sentence, and offers no choice", () => {
    wrap(<KnowledgeDataClass org="acme" base={{ ...base, restricted: true }} onChange={vi.fn()} />);
    const fixed = within(screen.getByTestId("knowledge-data-class-fixed"));
    expect(fixed.getByText("Secret data")).toBeInTheDocument();
    expect(fixed.getByText("A restricted base is always secret")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("is read-only for who may not classify", () => {
    who.role = "contributor";
    wrap(<KnowledgeDataClass org="acme" base={base} onChange={vi.fn()} />);
    expect(screen.getByRole("combobox", { name: "Data class" })).toBeDisabled();
    expect(screen.getByText("Only an organisation administrator can classify this.")).toBeInTheDocument();
  });
});

describe("a project's minimum data class", () => {
  const project = (data_class?: string) =>
    ({ slug: "billing-api", name: "Billing", config: { data_class }, config_revision: "r1" }) as unknown as ProjectDto;

  it("raises the floor, merged into the configuration the API holds", async () => {
    vi.mocked(api.project).mockResolvedValue(project());
    vi.mocked(api.updateProject).mockResolvedValue(project("internal"));
    wrap(<ProjectDataClass slug="billing-api" config={project().config as never} />);
    const select = screen.getByRole("combobox", { name: "Minimum data class of this project" });
    expect(select).toHaveValue("");
    fireEvent.change(select, { target: { value: "internal" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the class" }));
    await waitFor(() =>
      expect(api.updateProject).toHaveBeenCalledWith("billing-api", { config: { data_class: "internal" }, base_revision: "r1" }),
    );
    expect(await screen.findByText("The data class is saved.")).toBeInTheDocument();
  });

  it("shows the API's sentence when lowering is refused", async () => {
    vi.mocked(api.project).mockResolvedValue(project("secret"));
    vi.mocked(api.updateProject).mockRejectedValue(
      new ApiError(403, { title: "Forbidden", detail: "Only an organisation administrator can lower a project's data class." }),
    );
    wrap(<ProjectDataClass slug="billing-api" config={project("secret").config as never} />);
    const select = screen.getByRole("combobox", { name: "Minimum data class of this project" });
    expect(select).toHaveValue("secret");
    fireEvent.change(select, { target: { value: "public" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the class" }));
    expect(await screen.findByText("Only an organisation administrator can lower a project's data class.")).toBeInTheDocument();
  });

  it("clears the floor by leaving the key out", async () => {
    vi.mocked(api.project).mockResolvedValue(project("internal"));
    vi.mocked(api.updateProject).mockResolvedValue(project());
    wrap(<ProjectDataClass slug="billing-api" config={project("internal").config as never} />);
    fireEvent.change(screen.getByRole("combobox", { name: "Minimum data class of this project" }), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the class" }));
    await waitFor(() => expect(api.updateProject).toHaveBeenCalledWith("billing-api", { config: {}, base_revision: "r1" }));
  });
});
