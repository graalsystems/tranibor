// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AgentBuilder } from "@/components/agents/builder";
import { ModeChip } from "@/components/ask/mode-chip";
import { ProviderLogo, providerMark } from "@/components/provider-logo";
import { MARK_PATHS } from "@/components/provider-marks";
import { AgentsModelsSection, ModelsEditor } from "@/components/project-settings/agents-models-section";
import { api } from "@/lib/api";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";
import { usableModels } from "@/lib/usable-models";
import { byFilters } from "./page";

// S106-20: a picker greys the models the data forbids, and says why (ADR 0351); vendors show their marks.

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/", useParams: () => ({}) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      usableModels: vi.fn(),
      dataPolicy: vi.fn(),
      platformModels: vi.fn().mockResolvedValue([]),
      projects: vi.fn().mockResolvedValue({ items: [{ slug: "billing-api", name: "Billing API" }], meta: { has_more: false } }),
      backends: vi.fn().mockResolvedValue([{ name: "claude-code", enabled: true, capabilities: [] }]),
      agentImages: vi.fn().mockResolvedValue([]),
      orgConnectors: vi.fn(),
      skills: vi.fn().mockResolvedValue([]),
      knowledgeBases: vi.fn().mockResolvedValue([]),
      memories: vi.fn().mockResolvedValue([]),
      policyCeiling: vi.fn().mockResolvedValue({ ceiling: null }),
      modelMatrix: vi.fn().mockResolvedValue({ entries: [] }),
      models: vi.fn(),
      project: vi.fn().mockResolvedValue({ slug: "billing-api", config: {} }),
    },
  };
});

const SENTENCE =
  'platform/standard is not allowed for secret data: this agent reaches the connector "hr-suite", which is classified secret, and the model is cleared for public and internal data only.';
const forbidden = { model_name: "platform/standard", display_name: "platform/standard", allowed_classes: ["public", "internal"], allowed: false, refusal: SENTENCE };
const allowed = { model_name: "platform/strong", display_name: "platform/strong", allowed_classes: ["public", "internal", "secret"], allowed: true, refusal: null };
const bare = { model_name: "platform/cheap", display_name: "platform/cheap" };

const wrap = (ui: ReactNode) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

const policy = (mode: "off" | "report" | "enforce") =>
  vi.mocked(api.dataPolicy).mockResolvedValue({ mode, default_class: "internal", rules: { public: [{}], internal: [{}], secret: [] } });

beforeEach(() => {
  policy("enforce");
  vi.mocked(api.usableModels).mockReset();
  vi.mocked(api.orgConnectors).mockImplementation(byFilters([]));
  vi.mocked(api.models).mockResolvedValue({ profiles: {}, inherited: {} } as never);
});

describe("the list asks for its context", () => {
  it("passes the project and the agent as query parameters, and only what it was given", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([]);
    await usableModels("acme", { usage: "agent", project: "billing-api", agent: "developer" });
    expect(api.usableModels).toHaveBeenCalledWith("acme", { usage: "agent", project: "billing-api", agent: "developer" });
    await usableModels("acme", { usage: "agent" });
    expect(api.usableModels).toHaveBeenLastCalledWith("acme", { usage: "agent" });
  });

  it("the client puts project and agent in the address", async () => {
    const { api: real } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    const seen: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      seen.push(String(url));
      return new Response(JSON.stringify({ items: [], meta: { has_more: false } }), { status: 200, headers: { "content-type": "application/json" } });
    });
    await real.usableModels("acme", { usage: "agent", project: "billing-api", agent: "dev" });
    vi.unstubAllGlobals();
    expect(seen[0]).toMatch(/\/orgs\/acme\/models\/usable\?/);
    expect(seen[0]).toContain("project=billing-api");
    expect(seen[0]).toContain("agent=dev");
  });

  it("the project's section asks for its project", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([bare]);
    wrap(<AgentsModelsSection slug="billing-api" />);
    await waitFor(() => expect(api.usableModels).toHaveBeenCalled());
    expect(vi.mocked(api.usableModels).mock.calls[0]![1]).toMatchObject({ usage: "agent", project: "billing-api" });
  });

  it("the builder asks for the agent it edits and its project; a new agent sends the project alone", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([bare]);
    const agent = { slug: "developer-billing-api", project: "billing-api", scope: "project", latest_version: 1, versions: [] };
    const edit = wrap(<AgentBuilder org="acme" mode={{ kind: "version", agent: agent as never }} start={{ model: "platform/cheap" }} />);
    await waitFor(() => expect(api.usableModels).toHaveBeenCalled());
    expect(vi.mocked(api.usableModels).mock.calls[0]![1]).toMatchObject({ project: "billing-api", agent: "developer-billing-api" });
    edit.unmount();
    vi.mocked(api.usableModels).mockClear();
    wrap(
      <AgentBuilder
        org="acme"
        mode={{ kind: "create" }}
        initial={{ scope: "project", project: "billing-api" }}
        scopes={{ options: ["project"], projects: ["billing-api"] }}
      />,
    );
    await waitFor(() => expect(api.usableModels).toHaveBeenCalled());
    const asked = vi.mocked(api.usableModels).mock.calls[0]![1] as Record<string, unknown>;
    expect(asked.project).toBe("billing-api");
    expect(asked.agent).toBeUndefined();
  });
});

describe("the agent builder's model select", () => {
  const open = (model: string | null) => {
    vi.mocked(api.usableModels).mockResolvedValue([allowed, forbidden, bare] as never);
    const agent = { slug: "developer-billing-api", project: "billing-api", scope: "project", latest_version: 1, versions: [] };
    return wrap(<AgentBuilder org="acme" mode={{ kind: "version", agent: agent as never }} start={{ model }} />);
  };

  it("lists the forbidden model in its place, disabled and labelled, with the API's sentence reachable", async () => {
    open("platform/strong");
    const select = screen.getByLabelText("Model");
    const option = await within(select).findByRole("option", { name: `platform/standard${en["agents.model.notAllowedSuffix"]}` });
    expect(option).toBeDisabled();
    const names = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(names.indexOf(option.textContent!)).toBe(names.indexOf("platform/strong") + 1);
    // Reachable for assistive technology: the select is described by the disclosure, which holds the sentence.
    const summary = screen.getByText(en["agents.model.notAllowedCount"].replace("{count}", "1"));
    expect(select).toHaveAccessibleDescription(summary.textContent!);
    const list = screen.getByTestId("builder-model-forbidden");
    expect(within(list).getByText(SENTENCE, { exact: false })).toBeInTheDocument();
    expect(within(list).getByRole("link", { name: en["agents.model.seeUse"] })).toHaveAttribute("href", "/library/models/platform/standard");
  });

  it("cannot be chosen: a change to it is not offered, the value stays", async () => {
    open("platform/strong");
    const select = screen.getByLabelText("Model") as HTMLSelectElement;
    await within(select).findByRole("option", { name: /not allowed for this data/ });
    expect(select.value).toBe("platform/strong");
    const disabledOption = within(select).getByRole("option", { name: /not allowed for this data/ }) as HTMLOptionElement;
    expect(disabledOption.disabled).toBe(true);
    // a browser skips a disabled option with the keyboard, and never lets a click select it
    expect(select.selectedOptions[0]!.value).toBe("platform/strong");
  });

  it("a current value the policy forbids stays selected, with a warning and the sentence, and saving is not blocked", async () => {
    open("platform/standard");
    const select = (await screen.findByLabelText("Model")) as HTMLSelectElement;
    await within(select).findByRole("option", { name: /not allowed for this data/ });
    expect(select.value).toBe("platform/standard");
    expect(select).toHaveAttribute("aria-invalid", "true");
    const warning = screen.getByTestId("model-refusal-current");
    expect(warning).toHaveTextContent(en["agents.model.forbiddenNow"]);
    expect(warning).toHaveTextContent(SENTENCE);
    expect(select).toHaveAccessibleDescription(warning.textContent!);
    // Not blocked by the console (the API judges): with the message a new version needs, the form publishes.
    fireEvent.change(screen.getByPlaceholderText(en["agents.builder.messagePlaceholder"]), { target: { value: "Keep the model" } });
    expect(screen.getByRole("button", { name: "Publish v2" })).not.toBeDisabled();
  });

  it("without the fields, today's rendering: no disabled option, no note, no disclosure", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([bare, { model_name: "platform/strong", display_name: "platform/strong" }] as never);
    wrap(<AgentBuilder org="acme" mode={{ kind: "create" }} />);
    const select = screen.getByLabelText("Model");
    await within(select).findByRole("option", { name: "platform/strong" });
    expect(within(select).getAllByRole("option").some((o) => (o as HTMLOptionElement).disabled)).toBe(false);
    expect(screen.queryByTestId("builder-model-forbidden")).toBeNull();
    expect(screen.queryByTestId("model-refusal")).toBeNull();
    expect(select).not.toHaveAttribute("aria-describedby");
    expect(select).not.toHaveAttribute("aria-invalid");
    expect(within(select).getByRole("option", { name: "platform/cheap" }).outerHTML).toBe('<option value="platform/cheap">platform/cheap</option>');
  });
});

describe("the project's model profiles", () => {
  const options = [
    { value: "platform/strong", label: "platform/strong" },
    {
      value: "platform/standard",
      label: `platform/standard${en["agents.model.notAllowedSuffix"]}`,
      disabled: true,
      note: SENTENCE,
      link: { href: "/library/models/platform/standard", label: en["agents.model.seeUse"] },
    },
  ];

  it("lists the forbidden model disabled, with its sentence and link, and choosing it does nothing", () => {
    const onSave = vi.fn(async () => {});
    render(<ModelsEditor models={{ profiles: {}, inherited: {} }} disponibles={options} onSave={onSave} />);
    const field = screen.getByRole("combobox", { name: "profile:standard" });
    fireEvent.click(field);
    const rows = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(rows.map((r) => r.dataset.value)).toEqual(["platform/strong", "platform/standard"]);
    const row = rows[1]!;
    expect(row).toHaveAttribute("aria-disabled", "true");
    expect(row).toHaveAccessibleDescription(`${SENTENCE} ${en["agents.model.seeUse"]}`);
    expect(within(row).getByRole("link", { name: en["agents.model.seeUse"] })).toHaveAttribute("href", "/library/models/platform/standard");
    // Mouse and keyboard: neither chooses it.
    fireEvent.click(row);
    expect(field).toHaveValue("");
    fireEvent.keyDown(field, { key: "ArrowDown" });
    fireEvent.keyDown(field, { key: "ArrowDown" });
    expect(field).toHaveAttribute("aria-activedescendant", row.id);
    fireEvent.keyDown(field, { key: "Enter" });
    expect(field).toHaveValue("");
    expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(2);
  });

  it("a profile whose model became forbidden keeps it, with the warning, and saves unchanged", async () => {
    const onSave = vi.fn(async () => {});
    render(
      <ModelsEditor
        models={{ profiles: { standard: { litellm_model: "platform/standard" } }, inherited: {} }}
        disponibles={options}
        onSave={onSave}
      />,
    );
    const field = screen.getByRole("combobox", { name: "profile:standard" });
    expect(field).toHaveValue("platform/standard");
    expect(field).toHaveAttribute("aria-invalid", "true");
    const warning = screen.getByTestId("model-refusal-current");
    expect(warning).toHaveTextContent(en["agents.model.forbiddenNow"]);
    expect(warning).toHaveTextContent(SENTENCE);
    expect(field).toHaveAccessibleDescription(warning.textContent!);
    fireEvent.click(screen.getByRole("button", { name: "Save the profiles" }));
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ profiles: { standard: expect.objectContaining({ litellm_model: "platform/standard" }) } }));
  });

  it("an option without the fields is drawn as before", () => {
    render(
      <ModelsEditor
        models={{ profiles: {}, inherited: {} }}
        disponibles={[{ value: "platform/strong", label: "platform/strong" }]}
        onSave={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("combobox", { name: "profile:standard" }));
    const row = within(screen.getByRole("listbox")).getByRole("option");
    expect(row).not.toHaveAttribute("aria-disabled");
    expect(row).not.toHaveAttribute("aria-describedby");
    expect(row.innerHTML).toBe('<span class="truncate" data-verbatim="true">platform/strong</span>');
    expect(screen.queryByTestId("model-refusal-current")).toBeNull();
  });

  it("the section turns the API's refusal into that option", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([allowed, forbidden] as never);
    vi.mocked(api.models).mockResolvedValue({ profiles: { standard: { litellm_model: "platform/standard" } }, inherited: {} } as never);
    wrap(<AgentsModelsSection slug="billing-api" />);
    await screen.findByTestId("model-refusal-current");
    fireEvent.click(screen.getByRole("combobox", { name: "profile:cheap" }));
    const row = within(screen.getByRole("listbox")).getAllByRole("option").find((o) => o.dataset.value === "platform/standard")!;
    expect(row).toHaveAttribute("aria-disabled", "true");
    expect(row).toHaveTextContent(`platform/standard${en["agents.model.notAllowedSuffix"]}`);
    expect(row).toHaveTextContent(SENTENCE);
  });
});

describe("Ask's list of models, in the mode's menu", () => {
  const sonnet = { name: "platform/sonnet", label: "Sonnet", description: "Balanced.", profile: null, default: true, allowed: true, refusal: null };
  const mistral = { name: "platform/mistral", label: "Mistral", description: "Runs on site.", profile: null, allowed: false, refusal: SENTENCE };
  const listed = (items: unknown[]) => ({ items, default: "platform/sonnet" }) as never;

  it("lists the forbidden model in its place, disabled, labelled and described by the API's sentence", async () => {
    const onChange = vi.fn();
    wrap(<ModeChip models={listed([sonnet, mistral])} model={null} effort={null} onChange={onChange} />);
    fireEvent.click(screen.getByTestId("mode-chip"));
    await waitFor(() => expect(screen.getAllByRole("menuitemradio")[2]).toHaveAttribute("aria-disabled", "true"));
    const items = within(screen.getAllByRole("menu")[0]!).getAllByRole("menuitemradio");
    expect(items).toHaveLength(3);
    const item = items[2]!;
    expect(item).toHaveAttribute("aria-disabled", "true");
    expect(item).toHaveAccessibleName(`Mistral${en["agents.model.notAllowedSuffix"]}`);
    expect(item).toHaveAccessibleDescription(SENTENCE);
    expect(screen.getByRole("menuitem", { name: en["agents.model.seeUse"] })).toHaveAttribute("href", "/library/models/platform/mistral");
    fireEvent.click(item);
    fireEvent.keyDown(item, { key: "Enter" });
    expect(onChange).not.toHaveBeenCalled();
    // the others still choose
    fireEvent.click(items[1]!);
    expect(onChange).toHaveBeenCalledWith({ model: "platform/sonnet" });
  });

  it("a forbidden current model stays checked, with the warning, and the chip says so", async () => {
    const onChange = vi.fn();
    wrap(<ModeChip models={listed([sonnet, mistral])} model="platform/mistral" effort={null} onChange={onChange} />);
    await screen.findByTestId("mode-chip-warning");
    const chip = screen.getByTestId("mode-chip");
    expect(chip).toHaveAccessibleName("Mode: Custom · Mistral");
    expect(screen.getByTestId("mode-chip-warning")).toBeInTheDocument();
    expect(chip).toHaveAccessibleDescription(en["agents.model.forbiddenNow"]);
    fireEvent.click(chip);
    const item = screen.getAllByRole("menuitemradio")[2]!;
    expect(item).toHaveAttribute("aria-checked", "true");
    expect(item).toHaveAccessibleDescription(`${en["agents.model.forbiddenNow"]} ${SENTENCE}`);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("without the fields, the menu is drawn as before", () => {
    const plain = { name: "platform/haiku", label: "Haiku", description: "Fast.", profile: null };
    wrap(<ModeChip models={listed([sonnet, plain])} model={null} effort={null} onChange={vi.fn()} />);
    fireEvent.click(screen.getByTestId("mode-chip"));
    for (const item of screen.getAllByRole("menuitemradio")) expect(item).not.toHaveAttribute("aria-disabled");
    expect(screen.queryByRole("menuitem")).toBeNull();
    expect(screen.queryByTestId("mode-chip-warning")).toBeNull();
    expect(screen.getByTestId("mode-chip")).not.toHaveAttribute("aria-describedby");
  });
});

describe("the vendors' marks", () => {
  it.each([
    ["nvidia", "NVIDIA", "nvidia"],
    ["meta", "Meta", "meta"],
    ["meta-llama", "Meta", "meta"],
    ["deepseek", "DeepSeek", "deepseek"],
    ["deepseek-ai", "DeepSeek", "deepseek"],
    ["qwen", "Qwen", "qwen"],
    ["alibaba", "Alibaba", "qwen"],
    ["mistralai", "Mistral AI", "mistral"],
    ["x-ai", "xAI", "xai"],
    ["z-ai", "Z.ai", "zai"],
    ["moonshotai", "Moonshot AI", "moonshot"],
    ["cohere", "Cohere", "cohere"],
    ["perplexity", "Perplexity", "perplexity"],
    ["microsoft", "Microsoft", "microsoft"],
  ] as const)("%s draws %s's own mark", (slug, label, mark) => {
    expect(providerMark(slug)).toMatchObject({ label, mark });
    const { unmount } = render(<ProviderLogo provider={slug} />);
    const logo = screen.getByRole("img", { name: label });
    expect(logo).toHaveAttribute("data-mark", mark);
    expect(logo.querySelectorAll("svg path").length).toBe(MARK_PATHS[mark].length);
    unmount();
  });

  it("an OpenRouter-style id shows its vendor's mark, and the aggregator's own name keeps OpenRouter's", () => {
    expect(providerMark("openrouter/nvidia/nemotron-nano")).toMatchObject({ label: "NVIDIA", mark: "nvidia" });
    expect(providerMark("openrouter/meta-llama/llama-4")).toMatchObject({ label: "Meta", mark: "meta" });
    expect(providerMark("openrouter/x-ai/grok-4")).toMatchObject({ mark: "xai" });
    expect(providerMark("openrouter")).toMatchObject({ label: "OpenRouter", mark: "openrouter" });
    // a vendor with no mark keeps the aggregator's: who serves it is still said
    expect(providerMark("openrouter/acme-labs/model")).toMatchObject({ mark: "openrouter" });
  });

  it("a vendor the source does not provide falls back to its name, with no mark", () => {
    expect(providerMark("amazon")).toMatchObject({ label: "amazon", mark: null });
    expect(providerMark("some-lab")).toMatchObject({ label: "some-lab", mark: null, monogram: "S" });
  });
});

describe("the messages", () => {
  it("are in both languages, and the French is the plan's", () => {
    for (const key of ["agents.model.notAllowedSuffix", "agents.model.seeUse", "agents.model.forbiddenNow", "agents.model.notAllowedCount"] as const) {
      expect(en[key], key).toBeTruthy();
      expect(fr[key], key).toBeTruthy();
      expect(fr[key]).not.toBe(en[key]);
    }
    expect(fr["agents.model.notAllowedSuffix"]).toBe(" — non autorisé pour ces données"); // lang: fr-ok
    expect(fr["agents.model.seeUse"]).toBe("Voir pour quelles données ce modèle est utilisable"); // lang: fr-ok
    expect(fr["agents.model.forbiddenNow"]).toBe(
      "Ce modèle n'est plus autorisé pour les données que cet agent peut atteindre : ses exécutions seront refusées quand la politique est appliquée.", // lang: fr-ok
    );
  });
});

// ───────────── S106-26: a data policy that is off changes nothing a member sees ─────────────

describe("the pickers follow the policy's mode (S106-26)", () => {
  const sonnet = { name: "platform/sonnet", label: "Sonnet", description: "Balanced.", profile: null, default: true, allowed: true, refusal: null };
  const mistral = { name: "platform/mistral", label: "Mistral", description: "Runs on site.", profile: null, allowed: false, refusal: SENTENCE };
  const listed = (items: unknown[]) => ({ items, default: "platform/sonnet" }) as never;

  const builder = (model: string | null) => {
    vi.mocked(api.usableModels).mockResolvedValue([allowed, forbidden, bare] as never);
    const agent = { slug: "developer-billing-api", project: "billing-api", scope: "project", latest_version: 1, versions: [] };
    wrap(<AgentBuilder org="acme" mode={{ kind: "version", agent: agent as never }} start={{ model }} />);
  };
  const section = () => {
    vi.mocked(api.usableModels).mockResolvedValue([allowed, forbidden] as never);
    vi.mocked(api.models).mockResolvedValue({ profiles: { standard: { litellm_model: "platform/standard" } }, inherited: {} } as never);
    wrap(<AgentsModelsSection slug="billing-api" />);
  };
  const chip = (value: string | null) => wrap(<ModeChip models={listed([sonnet, mistral])} model={value} effort={null} onChange={vi.fn()} />);
  // The mode is read once, then every picker follows it.
  const settled = async () => {
    await waitFor(() => expect(api.dataPolicy).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
  };

  describe("the agent builder's select", () => {
    it("off: today's pre-stream rendering, nothing shown, even with a stale verdict in the data", async () => {
      policy("off");
      builder("platform/standard");
      const select = screen.getByLabelText("Model");
      await within(select).findByRole("option", { name: "platform/standard" });
      await settled();
      expect(within(select).getAllByRole("option").some((o) => (o as HTMLOptionElement).disabled)).toBe(false);
      expect(screen.queryByTestId("builder-model-forbidden")).toBeNull();
      expect(screen.queryByTestId("model-refusal-current")).toBeNull();
      expect(screen.queryByTestId("model-would-refuse")).toBeNull();
      expect(select).not.toHaveAttribute("aria-invalid");
      expect(select).not.toHaveAttribute("aria-describedby");
      expect(within(select).getByRole("option", { name: "platform/standard" }).outerHTML).toBe('<option value="platform/standard">platform/standard</option>');
    });

    it("report: selectable, with the soft note, the sentence and the link; the current value is not invalid", async () => {
      policy("report");
      builder("platform/standard");
      const select = screen.getByLabelText("Model") as HTMLSelectElement;
      await screen.findAllByTestId("model-would-refuse", {}, { timeout: 3000 });
      const note = screen.getAllByTestId("model-would-refuse").find((n) => n.id.endsWith("-refusal-current"))!;
      expect(within(select).getByRole("option", { name: "platform/standard" })).not.toBeDisabled();
      expect(select.value).toBe("platform/standard");
      expect(select).not.toHaveAttribute("aria-invalid");
      expect(note).toHaveTextContent(en["agents.model.wouldBeRefused"]);
      expect(note).toHaveTextContent(SENTENCE);
      expect(within(note).getByRole("link", { name: en["agents.model.seeUse"] })).toHaveAttribute("href", "/library/models/platform/standard");
      expect(screen.queryByTestId("model-refusal-current")).toBeNull();
      expect(select).toHaveAccessibleDescription(note.textContent!);
    });

    it("report: another model with a verdict is listed in the disclosure and stays selectable", async () => {
      policy("report");
      builder("platform/strong");
      const select = screen.getByLabelText("Model");
      const list = await screen.findByTestId("builder-model-forbidden", {}, { timeout: 3000 });
      expect(within(list).getByText(SENTENCE, { exact: false })).toBeInTheDocument();
      expect(screen.getByText(en["agents.model.wouldBeRefusedCount"].replace("{count}", "1"))).toBeInTheDocument();
      expect(within(select).getByRole("option", { name: "platform/standard" })).not.toBeDisabled();
      expect(within(select).queryByRole("option", { name: /not allowed for this data/ })).toBeNull();
    });

    it("enforce: what S106-20 built", async () => {
      policy("enforce");
      builder("platform/standard");
      const select = screen.getByLabelText("Model");
      const option = await within(select).findByRole("option", { name: `platform/standard${en["agents.model.notAllowedSuffix"]}` });
      expect(option).toBeDisabled();
      expect(select).toHaveAttribute("aria-invalid", "true");
      expect(screen.getByTestId("model-refusal-current")).toHaveTextContent(en["agents.model.forbiddenNow"]);
      expect(screen.queryByTestId("model-would-refuse")).toBeNull();
    });

    it("a policy that cannot be read is off: the picker never blocks", async () => {
      vi.mocked(api.dataPolicy).mockRejectedValue(new Error("unreadable"));
      builder("platform/standard");
      const select = screen.getByLabelText("Model");
      await within(select).findByRole("option", { name: "platform/standard" });
      await settled();
      expect(within(select).getAllByRole("option").some((o) => (o as HTMLOptionElement).disabled)).toBe(false);
      expect(screen.queryByTestId("builder-model-forbidden")).toBeNull();
    });
  });

  describe("the project's model profiles", () => {
    it("off: the option is drawn as any other, and the current value carries nothing", async () => {
      policy("off");
      section();
      await settled();
      await screen.findByRole("combobox", { name: "profile:standard" });
      await settled();
      expect(screen.queryByTestId("model-refusal-current")).toBeNull();
      expect(screen.queryByTestId("model-would-refuse")).toBeNull();
      const field = screen.getByRole("combobox", { name: "profile:standard" });
      expect(field).not.toHaveAttribute("aria-invalid");
      fireEvent.click(screen.getByRole("combobox", { name: "profile:cheap" }));
      const row = within(screen.getByRole("listbox")).getAllByRole("option").find((o) => o.dataset.value === "platform/standard")!;
      expect(row).not.toHaveAttribute("aria-disabled");
      expect(row).not.toHaveTextContent(SENTENCE);
    });

    it("report: the option stays selectable with its soft note, and the current value is not invalid", async () => {
      policy("report");
      section();
      const note = await screen.findByTestId("model-would-refuse", {}, { timeout: 3000 });
      expect(note).toHaveTextContent(en["agents.model.wouldBeRefused"]);
      expect(note).toHaveTextContent(SENTENCE);
      expect(screen.getByRole("combobox", { name: "profile:standard" })).not.toHaveAttribute("aria-invalid");
      expect(screen.queryByTestId("model-refusal-current")).toBeNull();
      fireEvent.click(screen.getByRole("combobox", { name: "profile:cheap" }));
      const row = within(screen.getByRole("listbox")).getAllByRole("option").find((o) => o.dataset.value === "platform/standard")!;
      expect(row).not.toHaveAttribute("aria-disabled");
      expect(row).toHaveTextContent(en["agents.model.wouldBeRefused"]);
      expect(row).toHaveTextContent(SENTENCE);
      expect(row).not.toHaveTextContent(en["agents.model.notAllowedSuffix"]);
      fireEvent.click(row);
      expect(screen.getByRole("combobox", { name: "profile:cheap" })).toHaveValue("platform/standard");
    });

    it("enforce: what S106-20 built", async () => {
      policy("enforce");
      section();
      await screen.findByTestId("model-refusal-current", {}, { timeout: 3000 });
      expect(screen.getByRole("combobox", { name: "profile:standard" })).toHaveAttribute("aria-invalid", "true");
      fireEvent.click(screen.getByRole("combobox", { name: "profile:cheap" }));
      const row = within(screen.getByRole("listbox")).getAllByRole("option").find((o) => o.dataset.value === "platform/standard")!;
      expect(row).toHaveAttribute("aria-disabled", "true");
    });

    it("a policy that cannot be read is off", async () => {
      vi.mocked(api.dataPolicy).mockRejectedValue(new Error("unreadable"));
      section();
      await settled();
      await screen.findByRole("combobox", { name: "profile:standard" });
      expect(screen.queryByTestId("model-refusal-current")).toBeNull();
      expect(screen.getByRole("combobox", { name: "profile:standard" })).not.toHaveAttribute("aria-invalid");
    });
  });

  describe("Ask's list of models, in the mode's menu", () => {
    it("off: the menu is drawn as before, whatever the data says", async () => {
      policy("off");
      chip("platform/mistral");
      await settled();
      expect(screen.queryByTestId("mode-chip-warning")).toBeNull();
      fireEvent.click(screen.getByTestId("mode-chip"));
      const items = screen.getAllByRole("menuitemradio");
      for (const item of items) expect(item).not.toHaveAttribute("aria-disabled");
      expect(items[2]).toHaveAccessibleName("Mistral");
      expect(items[2]).toHaveAccessibleDescription("Runs on site.");
      expect(screen.queryByRole("menuitem")).toBeNull();
    });

    it("report: chosen as any other, with the soft note, the sentence and the link; no warning", async () => {
      policy("report");
      const onChange = vi.fn();
      wrap(<ModeChip models={listed([sonnet, mistral])} model="platform/mistral" effort={null} onChange={onChange} />);
      await waitFor(() => expect(screen.getByTestId("mode-chip")).toBeInTheDocument());
      fireEvent.click(screen.getByTestId("mode-chip"));
      await waitFor(() => expect(screen.getAllByRole("menuitemradio")[2]).toHaveAccessibleDescription(new RegExp(en["agents.model.wouldBeRefused"])));
      const item = screen.getAllByRole("menuitemradio")[2]!;
      expect(item).not.toHaveAttribute("aria-disabled");
      expect(item).toHaveAccessibleName("Mistral");
      expect(item).toHaveAccessibleDescription(`${en["agents.model.wouldBeRefused"]} ${SENTENCE}`);
      expect(screen.getByRole("menuitem", { name: en["agents.model.seeUse"] })).toHaveAttribute("href", "/library/models/platform/mistral");
      expect(screen.queryByTestId("mode-chip-warning")).toBeNull();
      expect(screen.getByTestId("mode-chip")).not.toHaveAccessibleDescription(en["agents.model.forbiddenNow"]);
      fireEvent.click(screen.getAllByRole("menuitemradio")[1]!);
      expect(onChange).toHaveBeenCalledWith({ model: "platform/sonnet" });
    });

    it("report: a model with a verdict can be chosen", async () => {
      policy("report");
      const onChange = vi.fn();
      wrap(<ModeChip models={listed([sonnet, mistral])} model={null} effort={null} onChange={onChange} />);
      await settled();
      fireEvent.click(screen.getByTestId("mode-chip"));
      await waitFor(() => expect(screen.getAllByRole("menuitemradio")[2]).toHaveAccessibleDescription(new RegExp(en["agents.model.wouldBeRefused"])));
      fireEvent.click(screen.getAllByRole("menuitemradio")[2]!);
      expect(onChange).toHaveBeenCalledWith({ model: "platform/mistral" });
    });

    it("enforce: what S106-20 built", async () => {
      policy("enforce");
      chip("platform/mistral");
      await screen.findByTestId("mode-chip-warning");
      fireEvent.click(screen.getByTestId("mode-chip"));
      expect(screen.getAllByRole("menuitemradio")[2]).toHaveAttribute("aria-disabled", "true");
    });

    it("a policy that cannot be read is off", async () => {
      vi.mocked(api.dataPolicy).mockRejectedValue(new Error("unreadable"));
      chip("platform/mistral");
      await settled();
      expect(screen.queryByTestId("mode-chip-warning")).toBeNull();
    });
  });

  it("the mode is spoken in both languages", () => {
    expect(fr["agents.model.wouldBeRefused"]).toMatch(/Serait refusé si la politique de données était appliquée/); // lang: fr-ok
    expect(en["agents.model.wouldBeRefused"]).toMatch(/Would be refused if the data policy were applied/);
  });
});
