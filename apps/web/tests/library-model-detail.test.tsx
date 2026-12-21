import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LibraryModelPage from "@/app/library/models/[...name]/page";
import { api } from "@/lib/api";
import { modelHref, modelNameOf } from "@/lib/library-models";
import type { ModelDataHandling, UsableModel } from "@/lib/types";
import { usableModelsOf } from "@/mocks/data";

/** Library › Models, one model (S106-17): every fact in words, three states each, no raw key. */
vi.mock("next/navigation", () => ({
  usePathname: () => "/library/models/x",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "ada@acme.dev" } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, usableModels: vi.fn(), dataPolicy: vi.fn() } };
});

const demo = () => usableModelsOf("/orgs/acme/models/usable").items.map((m) => ({ ...m, usages: ["agent"] }));
const policy = (mode: "off" | "report" | "enforce") =>
  vi.mocked(api.dataPolicy).mockResolvedValue({ mode, default_class: "internal", rules: { public: [{}], internal: [{}], secret: [] } });
const base: UsableModel = { model_name: "x/model", display_name: "Model", provider: "x", tiers: [], priced_by: "gateway" };

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.usableModels).mockResolvedValue(demo());
  policy("enforce");
});
afterEach(cleanup);

/** The route's params, already settled: React's `use` reads a fulfilled promise without suspending. */
const paramsOf = (name: string[]) => Object.assign(Promise.resolve({ name }), { status: "fulfilled", value: { name } });

async function open(segments: string[], models?: UsableModel[]) {
  if (models) vi.mocked(api.usableModels).mockResolvedValue(models);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>
        <LibraryModelPage params={paramsOf(segments)} />
      </Suspense>
    </QueryClientProvider>,
  );
  return await screen.findByTestId("section-price");
}

const section = (id: string) => within(screen.getByTestId(`section-${id}`));
const withHandling = (data_handling: ModelDataHandling | null): UsableModel => ({ ...base, data_handling });
const withClasses = (allowed_classes?: UsableModel["allowed_classes"]): UsableModel => ({ ...base, allowed_classes });

describe("the page of one model", () => {
  it("has its five sections, a back link and the model's tags and description", async () => {
    await open(["platform", "strong"]);
    for (const title of ["Price", "Provider", "What it can do", "Data and security", "Where to use it"])
      expect(screen.getByRole("heading", { name: title })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the models" })).toHaveAttribute("href", "/library/models");
    expect(within(screen.getByTestId("model-tags")).getByText("approved")).toBeInTheDocument();
    expect(screen.getByText("The strongest model for long, careful work.")).toBeInTheDocument();
  });

  it("resolves a name with slashes and a colon, from the segments of the address", async () => {
    const name = "openrouter/google/some-model:free";
    expect(modelNameOf(["openrouter", "google", "some-model%3Afree"])).toBe(name);
    await open(["openrouter", "google", "some-model%3Afree"], [{ ...base, model_name: name, display_name: "Some model", free: true }]);
    expect(section("price").getByText("Free")).toBeInTheDocument();
  });

  it("encodes each segment of a name on its own, keeping the slashes", () => {
    expect(modelHref("openrouter/google/some-model:free")).toBe("/library/models/openrouter/google/some-model%3Afree");
    expect(modelHref("a b/c")).toBe("/library/models/a%20b/c");
    expect(modelNameOf(modelHref("a b/c:d").split("/").slice(3))).toBe("a b/c:d");
  });

  it("says an unknown model is not available to this organisation, with the way back", async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Suspense fallback={null}>
          <LibraryModelPage params={paramsOf(["nobody", "home"])} />
        </Suspense>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("This model is not available")).toBeInTheDocument();
    expect(screen.getByText(/not available to this organisation/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Back to the models" }).length).toBeGreaterThan(0);
    expect(screen.queryByTestId("section-price")).toBeNull();
  });
});

describe("price", () => {
  it("says a priced model per million tokens", async () => {
    await open(["platform", "strong"]);
    expect(section("price").getByText("Input, per million tokens").nextElementSibling).toHaveTextContent(/15\.00$/);
    expect(section("price").getByText("Output, per million tokens").nextElementSibling).toHaveTextContent(/75\.00$/);
  });

  it("says a free model is free, with its shared quota", async () => {
    await open(["aggregator", "free-llama"]);
    expect(section("price").getByText("Free")).toBeInTheDocument();
    expect(section("price").getByText(/shares a daily quota across the whole organisation/)).toBeInTheDocument();
    expect(section("price").getByText(/availability is not guaranteed/)).toBeInTheDocument();
  });

  it("says an unpriced model must be priced by an administrator before use", async () => {
    await open(["x", "model"], [{ ...base, priced_by: "none" }]);
    expect(section("price").getByText("No price")).toBeInTheDocument();
    expect(section("price").getByText(/administrator must price this model before it can be used/)).toBeInTheDocument();
  });
});

describe("provider", () => {
  it("says the maker and the gateway, with no intermediary sentence when it serves at the maker", async () => {
    await open(["platform", "strong"]);
    expect(section("provider").getByText("Anthropic")).toBeInTheDocument();
    expect(section("provider").getByText("organisation's gateway")).toBeInTheDocument();
    expect(section("provider").queryByText(/intermediary/)).toBeNull();
  });

  it("says a model reached through a provider that is not its maker", async () => {
    await open(["platform", "standard"]);
    expect(section("provider").getByText("Aggregator")).toBeInTheDocument();
    expect(section("provider").getByText("This model is reached through an intermediary, not at its maker.")).toBeInTheDocument();
  });

  it("says an unknown maker as not stated", async () => {
    await open(["x", "model"], [{ ...base, provider: "" }]);
    expect(section("provider").getByText("Not stated")).toBeInTheDocument();
  });
});

describe("what it can do", () => {
  it("says modalities, windows and capabilities, yes and no", async () => {
    await open(["platform", "strong"]);
    const can = section("can");
    expect(can.getByText("Reads").nextElementSibling).toHaveTextContent("TextImages");
    expect(can.getByText("Writes").nextElementSibling).toHaveTextContent("Text");
    expect(can.getByText("Context window").nextElementSibling).toHaveTextContent("200k tokens");
    expect(can.getByText("Maximum output").nextElementSibling).toHaveTextContent("32k tokens");
    for (const label of ["Tools", "Vision", "Reasoning"]) expect(can.getByText(label).nextElementSibling).toHaveTextContent("Yes");
  });

  it("says an absent capability as not stated and a false one as no", async () => {
    await open(["x", "model"], [{ ...base, supports_vision: false }]);
    const can = section("can");
    expect(can.getByText("Vision").nextElementSibling).toHaveTextContent("No");
    for (const label of ["Reads", "Writes", "Context window", "Maximum output", "Tools", "Reasoning"])
      expect(can.getByText(label).nextElementSibling).toHaveTextContent("Not stated");
  });
});

describe("data and security", () => {
  const fact = (label: string) => section("data").getByText(label).nextElementSibling;
  it.each<[string, ModelDataHandling, string, string]>([
    ["retention none", { retention_days: 0 }, "Retention", "Keeps nothing after the call"],
    ["retention days", { retention_days: 30 }, "Retention", "Keeps prompts up to 30 days"],
    ["retention one day", { retention_days: 1 }, "Retention", "Keeps prompts up to 1 day"],
    ["retention unknown", { retention_days: null }, "Retention", "Not stated by the provider"],
    ["training no", { training_use: false }, "Training", "Does not train on what you send"],
    ["training yes", { training_use: true }, "Training", "May train on what you send"],
    ["training unknown", { training_use: null }, "Training", "Not stated by the provider"],
    ["hosting on premise", { hosting: "on_premise" }, "Hosting", "Runs on the organisation's own infrastructure"],
    ["hosting vendor", { hosting: "vendor" }, "Hosting", "Called at its maker"],
    ["hosting aggregator", { hosting: "aggregator" }, "Hosting", "Called through an intermediary"],
    ["hosting unknown", { hosting: null }, "Hosting", "Not stated by the provider"],
    ["region", { region: "EU" }, "Region", "Processed in EU"],
    ["region unknown", { region: null }, "Region", "Not stated by the provider"],
    ["assurance contract", { assurance: "contract" }, "Who says so", "Under a contract held by the platform's operator"],
    ["assurance declared", { assurance: "declared" }, "Who says so", "Declared by the provider, not verified"],
    ["assurance none", { assurance: null }, "Who says so", "Nobody vouches for these facts"],
    ["terms unknown", { terms_ref: null }, "Terms", "Not stated by the provider"],
  ])("says %s", async (_name, handling, label, sentence) => {
    await open(["x", "model"], [withHandling(handling)]);
    expect(fact(label)).toHaveTextContent(sentence);
  });

  it("renders terms as a link when they are a web address, and as plain text otherwise", async () => {
    await open(["x", "model"], [withHandling({ terms_ref: "https://example.com/terms" })]);
    expect(section("data").getByRole("link", { name: "https://example.com/terms" })).toHaveAttribute("href", "https://example.com/terms");
    cleanup();
    await open(["x", "model"], [withHandling({ terms_ref: "Master agreement, annex 3" })]);
    expect(section("data").getByText("Master agreement, annex 3")).toBeInTheDocument();
    expect(section("data").queryByRole("link")).toBeNull();
    cleanup();
    await open(["x", "model"], [withHandling({ terms_ref: "javascript:alert(1)" })]);
    expect(section("data").queryByRole("link")).toBeNull();
  });

  it("says in one sentence that nothing is known when the model has no data handling at all", async () => {
    await open(["platform", "cheap"]);
    expect(section("data").getByText("Nothing is known about how this model handles data.")).toBeInTheDocument();
    expect(section("data").queryByText("Retention")).toBeNull();
  });
});

describe("a policy that is off or reports (S106-26)", () => {
  it("says in one sentence that nothing is restricted when the policy is off, and keeps the facts", async () => {
    policy("off");
    await open(["platform", "strong"]);
    const sentence = await screen.findByTestId("use-unrestricted");
    expect(sentence).toHaveTextContent("This organisation does not restrict models by data class.");
    expect(screen.queryByTestId("section-use")).toBeNull();
    expect(screen.queryByTestId("use-public")).toBeNull();
    expect(screen.queryByText(/Where to use it/)).toBeNull();
    // what the model is stays: those are facts, not a restriction
    expect(screen.getByTestId("section-data")).toBeInTheDocument();
  });

  it("asks for every usage", async () => {
    await open(["platform", "strong"]);
    expect(api.usableModels).toHaveBeenCalledWith("acme", { usage: "any" });
  });

  it("shows the card in report and in enforce, and reads the policy as off while it cannot be read", async () => {
    for (const mode of ["report", "enforce"] as const) {
      policy(mode);
      await open(["platform", "strong"]);
      expect(await screen.findByTestId("section-use")).toBeInTheDocument();
      expect(screen.queryByTestId("use-unrestricted")).toBeNull();
      cleanup();
    }
    vi.mocked(api.dataPolicy).mockRejectedValue(new Error("unreadable"));
    await open(["platform", "strong"]);
    expect(await screen.findByTestId("use-unrestricted")).toBeInTheDocument();
  });
});

describe("where it may be used", () => {
  const classes = ["public", "internal", "secret"] as const;
  it("says yes for the classes it holds and no, with the policy's sentence, for the others", async () => {
    await open(["x", "model"], [withClasses(["public", "internal"])]);
    const use = (c: string) => within(screen.getByTestId(`use-${c}`));
    expect(use("public").getByText("Yes")).toBeInTheDocument();
    expect(use("internal").getByText("Yes")).toBeInTheDocument();
    expect(use("secret").getByText("No")).toBeInTheDocument();
    expect(screen.getByTestId("use-secret")).toHaveTextContent("The organisation's data policy does not allow this model for secret data");
    expect(screen.getByTestId("use-public")).toHaveTextContent("Allowed by the organisation's data policy");
  });

  it("says not assessed yet for all three when the field is absent, not a no", async () => {
    await open(["x", "model"], [withClasses(undefined)]);
    for (const c of classes) {
      expect(within(screen.getByTestId(`use-${c}`)).getByText("Not assessed yet")).toBeInTheDocument();
      expect(within(screen.getByTestId(`use-${c}`)).queryByText("No")).toBeNull();
    }
  });

  it("says no for all three when the list is empty", async () => {
    await open(["x", "model"], [withClasses([])]);
    for (const c of classes) expect(within(screen.getByTestId(`use-${c}`)).getByText("No")).toBeInTheDocument();
  });

  it("links each class to the list filtered by it, and explains what the classes are", async () => {
    await open(["x", "model"], [withClasses(["public"])]);
    expect(screen.getByText(/Data classes say how sensitive data is/)).toBeInTheDocument();
    for (const c of classes)
      expect(within(screen.getByTestId(`use-${c}`)).getByRole("link")).toHaveAttribute("href", `/library/models?class=${c}`);
  });
});

describe("every demo model", () => {
  it.each(demo().map((m) => m.model_name))("%s shows no brace, raw key, null or undefined", async (name) => {
    await open(name.split("/"));
    // The model label's own screen-reader line names its route, and is the shared component's, not this page's.
    const page = document.body.cloneNode(true) as HTMLElement;
    page.querySelectorAll('[data-testid="model-label"]').forEach((label) => label.remove());
    const text = page.textContent ?? "";
    expect(text).not.toMatch(/[{}]/);
    expect(text).not.toMatch(/\b(null|undefined)\b/);
    expect(text).not.toMatch(/\b[a-z]+_[a-z_]+\b/);
  });
});
