import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import DataClassesPage from "@/app/admin/data-classes/page";
import { api, ApiError } from "@/lib/api";
import {
  alternativeSentence,
  emptyAlternative,
  policyFaults,
  ruleSentences,
  validateAlternative,
} from "@/lib/data-policy";
import { translate } from "@/lib/i18n";
import type { DataPolicy, DataPolicyReport, ModelFilter } from "@/lib/types";
import { pageOf } from "./page";

/**
 * The data policy's page (S106-19, ADR 0351): the rules said in words and edited through a form, the mode, the
 * default class, the report. The sentence generator is tested alone, then the page against the API's contract.
 */
const replace = vi.hoisted(() => vi.fn());
const search = vi.hoisted(() => ({ current: "" }));
const who = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  usePathname: () => "/admin/data-classes",
  useSearchParams: () => new URLSearchParams(search.current),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: { memberships: [{ org: "acme", project_slug: null, role: who.role }] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, dataPolicy: vi.fn(), saveDataPolicy: vi.fn(), dataPolicyReport: vi.fn(), orgProviders: vi.fn() },
  };
});

const en = (key: Parameters<typeof translate>[1], values?: Record<string, string | number>) => translate("en", key, values);
const fr = (key: Parameters<typeof translate>[1], values?: Record<string, string | number>) => translate("fr", key, values);

const policy = (): DataPolicy => ({
  mode: "report",
  default_class: "internal",
  rules: {
    public: [{}],
    internal: [{ max_retention_days: 0 }, { hosting: ["on_premise"] }],
    secret: [{ max_retention_days: 0, assurance: ["contract"] }, { hosting: ["on_premise"] }],
  },
});
const row = (over: Partial<DataPolicyReport["rows"][number]>): DataPolicyReport["rows"][number] => ({
  subject: "billing-api",
  subject_kind: "project",
  project: "billing-api",
  data_class: "secret",
  raised_by: "connector entra-acme",
  model: "platform/strong",
  verdict: "would_refuse",
  message: "The connector entra-acme raises this project to secret.",
  ...over,
});
const rows = [
  row({}),
  row({ subject: "helper", subject_kind: "agent", data_class: "internal", raised_by: null, verdict: "allowed", message: "Admitted." }),
  row({ subject: "checkout-web", project: "checkout-web", model: "free-model", verdict: "refused", message: "Refused for the free model." }),
  row({ subject: "embed", subject_kind: "usage", project: null, data_class: "public", verdict: "allowed", message: "Admitted too." }),
];

beforeEach(() => {
  who.role = "org_admin";
  search.current = "";
  replace.mockReset();
  vi.mocked(api.dataPolicy).mockReset().mockResolvedValue(policy());
  vi.mocked(api.saveDataPolicy).mockReset().mockImplementation(async (_org, body) => structuredClone(body));
  vi.mocked(api.dataPolicyReport).mockReset().mockResolvedValue({ mode: "report", rows, truncated: false });
  vi.mocked(api.orgProviders).mockReset().mockResolvedValue(pageOf([{ name: "openrouter" }]) as never);
});
afterEach(cleanup);

function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DataClassesPage />
    </QueryClientProvider>,
  );
}
const card = (c: string) => within(screen.getByTestId(`rules-${c}`));

describe("the sentence of an alternative (one generator)", () => {
  it.each<[string, ModelFilter, string]>([
    ["{}", {}, "Any model"],
    ["tag", { tag: "onpremise" }, "A model tagged onpremise"],
    ["vendor", { vendor: "Anthropic" }, "A model of the vendor Anthropic"],
    ["provider", { provider: "openrouter" }, "A model served by the provider openrouter"],
    ["name glob", { model: "claude-*" }, "A model whose name starts with claude-"],
    ["any name", { model: "*" }, "A model of any name"],
    ["no retention", { max_retention_days: 0 }, "A model that keeps nothing after the call"],
    ["one day", { max_retention_days: 1 }, "A model that keeps what it receives for at most 1 day"],
    ["days", { max_retention_days: 30 }, "A model that keeps what it receives for at most 30 days"],
    ["no training", { training_use: false }, "A model that does not train on what it receives"],
    ["contract", { assurance: ["contract"] }, "A model under a contract held by the platform's operator"],
    ["either voucher", { assurance: ["contract", "declared"] }, "A model under a contract held by the platform's operator or declared by the provider"],
    ["on premise", { hosting: ["on_premise"] }, "A model run on the organisation's own infrastructure"],
    ["two hostings", { hosting: ["vendor", "aggregator"] }, "A model called at its maker or called through an intermediary"],
    ["regions", { region: ["EU", "US"] }, "A model processed in EU or US"],
    [
      "a full alternative",
      { vendor: "Anthropic", hosting: ["vendor"], max_retention_days: 0, assurance: ["contract"] },
      "A model of the vendor Anthropic, called at its maker, that keeps nothing after the call, under a contract held by the platform's operator",
    ],
  ])("%s", (_name, alternative, sentence) => {
    expect(alternativeSentence(en, alternative)).toBe(sentence);
  });

  it("says each alternative of a class, and the same in French", () => {
    expect(ruleSentences(en, [{}, { tag: "x" }])).toEqual(["Any model", "A model tagged x"]);
    expect(alternativeSentence(fr, {})).toBe("Tout modèle"); // lang: fr-ok
    expect(alternativeSentence(fr, { max_retention_days: 0 })).toBe("Un modèle qui ne conserve rien après l'appel"); // lang: fr-ok
  });

  it("checks what the API checks: facts, not versions; no empty list; whole days", () => {
    expect(emptyAlternative()).toEqual({});
    expect(validateAlternative(en, {})).toEqual({});
    expect(validateAlternative(en, { model: "claude-*" })).toEqual({});
    for (const model of [">=5", "claude<5", "v=2"]) {
      expect(validateAlternative(en, { model }).model).toBe("Rules are written on facts, not on versions");
    }
    expect(Object.keys(validateAlternative(en, { assurance: [], hosting: [], region: [] })).sort()).toEqual(["assurance", "hosting", "region"]);
    expect(validateAlternative(en, { max_retention_days: -1 }).max_retention_days).toBeDefined();
    expect(validateAlternative(en, { max_retention_days: 1.5 }).max_retention_days).toBeDefined();
    expect(validateAlternative(en, { max_retention_days: 0 })).toEqual({});
  });

  it("places a 422 on the alternative and the key it names", () => {
    expect(
      policyFaults([
        { loc: ["body", "internal[1].hosting"], msg: "an empty list" },
        { loc: ["body", "mode"], msg: "unknown mode" },
        { loc: ["body"], msg: "something else" },
      ]),
    ).toEqual([
      { kind: "alternative", class: "internal", index: 1, key: "hosting", message: "an empty list" },
      { kind: "field", field: "mode", message: "unknown mode" },
      { kind: "general", message: "something else" },
    ]);
  });
});

describe("the page", () => {
  it("shows the introduction, the mode, the default class and a card per class with its sentences", async () => {
    show();
    await screen.findByTestId("data-classes");
    expect(screen.getByText(/A run's class is the highest class of what its agent can reach/)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Report" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Off" })).not.toBeChecked();
    expect(screen.getByRole("combobox", { name: "Default class" })).toHaveValue("internal");
    expect(card("public").getByText("Any model")).toBeInTheDocument();
    expect(card("internal").getByText("A model that keeps nothing after the call")).toBeInTheDocument();
    expect(card("internal").getByText("A model run on the organisation's own infrastructure")).toBeInTheDocument();
    // The alternatives of a class are joined by a visible "Or", in sentence case as every text the console writes.
    expect(card("internal").getAllByText("Or")).toHaveLength(1);
    expect(card("secret").getByText("A model that keeps nothing after the call, under a contract held by the platform's operator")).toBeInTheDocument();
  });

  it("adds an alternative through the form, with a live preview, and saves the exact policy", async () => {
    show();
    await screen.findByTestId("rules-public");
    fireEvent.click(card("public").getByRole("button", { name: "Add an alternative" }));
    const form = within(screen.getByTestId("alternative-form"));
    expect(form.getByTestId("alternative-preview")).toHaveTextContent("Any model");
    fireEvent.change(form.getByLabelText("Vendor"), { target: { value: "Anthropic" } });
    fireEvent.click(form.getByRole("button", { name: "Keeps nothing" }));
    fireEvent.click(form.getByLabelText("A contract"));
    expect(form.getByTestId("alternative-preview")).toHaveTextContent(
      "A model of the vendor Anthropic, that keeps nothing after the call, under a contract held by the platform's operator",
    );
    fireEvent.click(form.getByRole("button", { name: "Keep this alternative" }));
    expect(screen.queryByTestId("alternative-form")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save the policy" }));
    await waitFor(() => expect(api.saveDataPolicy).toHaveBeenCalledTimes(1));
    const sent = policy();
    sent.rules.public.push({ vendor: "Anthropic", max_retention_days: 0, assurance: ["contract"] });
    expect(api.saveDataPolicy).toHaveBeenCalledWith("acme", sent);
    expect(await screen.findByText("The data policy is saved.")).toBeInTheDocument();
    // What was saved is what the report is read again for.
    await waitFor(() => expect(api.dataPolicyReport).toHaveBeenCalledTimes(2));
  });

  it("edits an alternative in place and removes one", async () => {
    show();
    await screen.findByTestId("rules-internal");
    fireEvent.click(screen.getByRole("button", { name: "Edit alternative 2 of Internal data" }));
    const form = within(screen.getByTestId("alternative-form"));
    expect(form.getByLabelText("Run on the organisation's own infrastructure")).toBeChecked();
    fireEvent.change(form.getByLabelText("Tag"), { target: { value: "onpremise" } });
    expect(form.getByTestId("alternative-preview")).toHaveTextContent(
      "A model tagged onpremise, run on the organisation's own infrastructure",
    );
    fireEvent.click(form.getByRole("button", { name: "Keep this alternative" }));
    expect(card("internal").getByText("A model tagged onpremise, run on the organisation's own infrastructure")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove alternative 1 of Internal data" }));
    expect(card("internal").queryByText("A model that keeps nothing after the call")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save the policy" }));
    await waitFor(() => expect(api.saveDataPolicy).toHaveBeenCalled());
    const sent = policy();
    sent.rules.internal = [{ hosting: ["on_premise"], tag: "onpremise" }];
    expect(vi.mocked(api.saveDataPolicy).mock.calls[0]?.[1]).toEqual(sent);
  });

  it("will not save a class left with no alternative, and a reset gives the platform's defaults back", async () => {
    show();
    await screen.findByTestId("rules-public");
    fireEvent.click(screen.getByRole("button", { name: "Remove alternative 1 of Public data" }));
    expect(screen.getByTestId("problem-public")).toHaveTextContent(
      "At least one alternative: without one, no model may see this data",
    );
    expect(screen.getByRole("button", { name: "Save the policy" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /Reset to the platform's defaults \(Public data\)/ }));
    expect(screen.queryByTestId("problem-public")).toBeNull();
    expect(card("public").getByText("Any model")).toBeInTheDocument();
    // Back to what is saved: nothing to save.
    expect(screen.getByRole("button", { name: "Save the policy" })).toBeDisabled();
  });

  it("refuses a version comparator locally, with the sentence, and does not keep it", async () => {
    show();
    await screen.findByTestId("rules-public");
    fireEvent.click(card("public").getByRole("button", { name: "Add an alternative" }));
    const form = within(screen.getByTestId("alternative-form"));
    fireEvent.change(form.getByLabelText("Model name pattern"), { target: { value: "claude->=5" } });
    expect(form.getByText("Rules are written on facts, not on versions")).toBeInTheDocument();
    expect(form.getByRole("button", { name: "Keep this alternative" })).toBeDisabled();
    fireEvent.change(form.getByLabelText("Model name pattern"), { target: { value: "claude-*" } });
    expect(form.getByRole("button", { name: "Keep this alternative" })).toBeEnabled();
  });

  it("changes the default class and the mode, and sends them", async () => {
    show();
    await screen.findByTestId("rules-public");
    fireEvent.change(screen.getByRole("combobox", { name: "Default class" }), { target: { value: "secret" } });
    fireEvent.click(screen.getByRole("radio", { name: "Off" }));
    fireEvent.click(screen.getByRole("button", { name: "Save the policy" }));
    await waitFor(() => expect(api.saveDataPolicy).toHaveBeenCalledWith("acme", { ...policy(), mode: "off", default_class: "secret" }));
  });

  it("puts a 422 on the alternative and the key the API names", async () => {
    vi.mocked(api.saveDataPolicy).mockRejectedValue(
      new ApiError(422, {
        title: "Unprocessable",
        detail: "The hosting of internal alternative 2 is empty.",
        errors: [{ loc: ["body", "internal[1].hosting"], msg: "The hosting of internal alternative 2 is empty." }],
      } as never),
    );
    show();
    await screen.findByTestId("rules-internal");
    fireEvent.change(screen.getByRole("combobox", { name: "Default class" }), { target: { value: "public" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the policy" }));
    const fault = await screen.findByTestId("fault-internal-1-hosting");
    expect(fault).toHaveTextContent("Hosting: The hosting of internal alternative 2 is empty.");
    expect(within(screen.getByTestId("alternative-internal-1")).getByTestId("fault-internal-1-hosting")).toBe(fault);
  });

  it("falls back on the API's sentences when it names nothing the page can place", async () => {
    vi.mocked(api.saveDataPolicy).mockRejectedValue(new ApiError(422, { title: "Unprocessable", detail: "The policy is refused as a whole." }));
    show();
    await screen.findByTestId("rules-internal");
    fireEvent.change(screen.getByRole("combobox", { name: "Default class" }), { target: { value: "public" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the policy" }));
    expect(await screen.findByText("The policy is refused as a whole.")).toBeInTheDocument();
  });

  it("is read-only for a member, with the sentence that says who can change it", async () => {
    who.role = "contributor";
    show();
    await screen.findByTestId("rules-public");
    expect(screen.getByTestId("data-classes-read-only")).toHaveTextContent(
      "Only an organisation administrator can change the data policy.",
    );
    expect(screen.queryByRole("button", { name: "Save the policy" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add an alternative" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Remove alternative/ })).toBeNull();
    expect(screen.getByRole("combobox", { name: "Default class" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: "Enforce" })).toBeDisabled();
    // The rules and the report are still read.
    expect(card("public").getByText("Any model")).toBeInTheDocument();
    expect(await screen.findByTestId("data-policy-report")).toBeInTheDocument();
  });

  it("asks before enforcing, says how many rows of the report would be refused, then saves it", async () => {
    show();
    await screen.findByTestId("rules-public");
    await screen.findByTestId("data-policy-report");
    fireEvent.click(screen.getByRole("radio", { name: "Enforce" }));
    const dialog = within(screen.getByTestId("confirmation"));
    expect(dialog.getByText("Enforce the data policy?")).toBeInTheDocument();
    expect(dialog.getByTestId("enforce-count")).toHaveTextContent("2 rows of the current report would be refused.");
    expect(api.saveDataPolicy).not.toHaveBeenCalled();
    fireEvent.click(dialog.getByRole("button", { name: "Enforce" }));
    await waitFor(() => expect(api.saveDataPolicy).toHaveBeenCalledWith("acme", { ...policy(), mode: "enforce" }));
  });

  it("does not change the mode when the confirmation is cancelled", async () => {
    show();
    await screen.findByTestId("data-policy-report");
    fireEvent.click(screen.getByRole("radio", { name: "Enforce" }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Cancel" }));
    expect(api.saveDataPolicy).not.toHaveBeenCalled();
    expect(screen.getByRole("radio", { name: "Report" })).toBeChecked();
  });
});

describe("the report", () => {
  it("lists each row: subject, class, what raises it in words, model, verdict in words, message", async () => {
    show();
    const table = within(await screen.findByTestId("data-policy-report"));
    expect(table.getByText("Would be refused")).toBeInTheDocument();
    expect(table.getByText("Refused")).toBeInTheDocument();
    expect(table.getAllByText("Allowed")).toHaveLength(2);
    expect(table.getAllByText("Raised by connector entra-acme")).toHaveLength(3);
    expect(table.getAllByText("The default class").length).toBeGreaterThan(0);
    expect(table.getByText("Refused for the free model.")).toBeInTheDocument();
    expect(table.getByText("Platform use")).toBeInTheDocument();
    expect(table.getByText(/Agent · billing-api/)).toBeInTheDocument();
  });

  it("says a verdict it has no word for as not assessed, never as a raw value", async () => {
    vi.mocked(api.dataPolicyReport).mockResolvedValue({ mode: "report", rows: [row({ verdict: "later" as never })], truncated: false });
    show();
    const table = within(await screen.findByTestId("data-policy-report"));
    expect(table.getByText("Not assessed")).toBeInTheDocument();
    expect(table.queryByText("later")).toBeNull();
  });

  it("keeps its filters in the address and applies the ones that are there", async () => {
    show();
    await screen.findByTestId("data-policy-report");
    fireEvent.change(screen.getByLabelText("Verdict"), { target: { value: "refused" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/data-classes?verdict=refused", { scroll: false });
    fireEvent.change(screen.getByLabelText("Data class"), { target: { value: "secret" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/data-classes?class=secret", { scroll: false });
    cleanup();
    search.current = "verdict=refused";
    show();
    const table = within(await screen.findByTestId("data-policy-report"));
    expect(table.getByText("checkout-web")).toBeInTheDocument();
    expect(table.queryByText("helper")).toBeNull();
    cleanup();
    search.current = "class=public";
    show();
    const publicOnly = within(await screen.findByTestId("data-policy-report"));
    expect(publicOnly.getByText("embed")).toBeInTheDocument();
    expect(publicOnly.queryByText("checkout-web")).toBeNull();
  });

  it("says a cut report is cut, and nothing of the sort of a whole one", async () => {
    show();
    await screen.findByTestId("data-policy-report");
    expect(screen.queryByText(en("partsB.dataClasses.report.cut"))).toBeNull();
    cleanup();
    vi.mocked(api.dataPolicyReport).mockResolvedValue({ mode: "report", rows, truncated: true });
    show();
    expect(await screen.findByText(en("partsB.dataClasses.report.cut"))).toBeInTheDocument();
  });

  it("says there is nothing to report when no project uses a model yet", async () => {
    vi.mocked(api.dataPolicyReport).mockResolvedValue({ mode: "report", rows: [], truncated: false });
    show();
    expect(await screen.findByText("Nothing to report: no project uses a model yet")).toBeInTheDocument();
  });

  it("is written in French too, with the words of the brief", async () => {
    expect(fr("partsB.dataClasses.mode.off")).toBe("Désactivé"); // lang: fr-ok
    expect(fr("partsB.dataClasses.mode.enforce")).toBe("Appliqué"); // lang: fr-ok
    expect(fr("partsB.dataClasses.report.verdict.unassessed")).toBe("Non évalué"); // lang: fr-ok
    expect(fr("partsB.dataClasses.fault.noAlternative")).toBe(
      "Au moins une alternative : sans elle, aucun modèle ne peut voir ces données", // lang: fr-ok
    );
    expect(fr("partsB.dataClasses.fault.version")).toBe("Les règles portent sur des faits, pas sur des versions"); // lang: fr-ok
    expect(fr("shell.nav.dataClasses")).toBe("Classes de données"); // lang: fr-ok
  });
});
