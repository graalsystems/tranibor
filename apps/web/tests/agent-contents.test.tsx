import { EditorView } from "@codemirror/view";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import AgentPage from "@/app/agents/[slug]/page";
import { ApiError, api } from "@/lib/api";
import type { Agent, AgentSpec, HostedSource } from "@/lib/types";
import { toYaml } from "@/lib/yaml-dump";

/**
 * The Contents tab of an agent (S90-24, reworking S90-23): one version's raw content as files, as an editor
 * shows them — a tree on the left (`agent.yaml`, `instructions.md`, a hosted zip's `source/`, the bound
 * skills' `skills/<slug>/`), the file on the right in a read-only CodeMirror with its language's colours.
 */
/** The address the page reads; a change through the router re-renders its readers, as Next's does. */
const query = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  return {
    current: new URLSearchParams(),
    listeners,
    move(href: string) {
      this.current = new URLSearchParams(href.split("?")[1]);
      listeners.forEach((listener) => listener());
    },
  };
});
const nav = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  const subscribe = (listener: () => void) => {
    query.listeners.add(listener);
    return () => query.listeners.delete(listener);
  };
  return {
    useRouter: () => nav,
    usePathname: () => "/agents/triager",
    useSearchParams: () => useSyncExternalStore(subscribe, () => query.current),
  };
});
vi.mock("next/dynamic", () => ({ default: () => () => null }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "lea@acme.dev", memberships: [] } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      agent: vi.fn(),
      agents: vi.fn().mockResolvedValue([]),
      agentMetrics: vi.fn().mockResolvedValue({ agent: "x", days: 30, runs: 0, succeeded: 0, failed: 0, cost_usd: 0 }),
      agentRuns: vi.fn().mockResolvedValue({ items: [] }),
      skill: vi.fn(),
      skillVersion: vi.fn(),
      orgConnector: vi.fn(),
      pluginProfiles: vi.fn(),
      hostedSource: vi.fn(),
      agentSourceFile: vi.fn(),
      agentImages: vi.fn().mockResolvedValue([{ name: "triager", digest_pinned: false }]),
      modelCatalogue: vi.fn().mockResolvedValue({ entries: [], tiers: {} }),
    },
  };
});

const SHA = `sha256:${"a".repeat(64)}`;
const MAIN = "from triager.rules import route\n\n\ndef main():\n    print(route('hello'))\n";
const REQUIREMENTS = "# the agent's dependencies\nhttpx==0.28.1\nrich\n";
const INSTRUCTIONS = "# Triage\n\nRead {{ ticket.title }}, then say which **queue**:\n\n- `billing`\n- `ops`";

const SPEC: AgentSpec = {
  instructions: INSTRUCTIONS,
  skills: [{ slug: "madr-4", version: 2 }, { slug: "house-style" }],
  runtime: {
    kind: "hosted",
    source: { type: "zip", sha256: SHA, runtime: "python_3_13", entry_point: ["python", "main.py"] },
    protocols: ["responses"],
    port: 8088,
    env: { LOG_LEVEL: "debug", QUEUE_NAMES: "billing,ops" },
    build: { status: "ready", key: `sha256:${"c".repeat(64)}`, image: `harbor.example.com/agents/triager@sha256:${"d".repeat(64)}` },
  } as AgentSpec["runtime"],
};

const triager = (spec: AgentSpec = SPEC, over: Partial<Agent> = {}): Agent => ({
  slug: "triager",
  kind: "internal",
  display_name: "Triager",
  description: "Routes tickets.",
  tags: [],
  status: "active",
  lifecycle: "active",
  latest_version: 2,
  scope: "org",
  can: { publish: true, manage: true, pin: true, fork_scopes: [] },
  versions: [
    { version: 2, spec, checksum: "sha256:2", pinned_by: [] },
    { version: 1, spec: { instructions: "The first instructions." }, checksum: "sha256:1", pinned_by: [] },
  ],
  ...over,
});

async function open(node: ReactNode) {
  document.body.innerHTML = "";
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => {
    render(
      <QueryClientProvider client={client}>
        <Suspense fallback="…">{node}</Suspense>
      </QueryClientProvider>,
    );
  });
}
const page = () => <AgentPage params={Promise.resolve({ slug: "triager" })} />;

/** The text of the file the viewer shows, as CodeMirror holds it. */
function shownText(): string {
  const editor = screen.getByTestId("code-viewer").querySelector<HTMLElement>(".cm-editor");
  return EditorView.findFromDOM(editor!)!.state.doc.toString();
}

const item = (path: string) =>
  within(screen.getByTestId("agent-file-tree")).getAllByRole("treeitem").find((i) => i.dataset.path === path);
const paths = () =>
  within(screen.getByTestId("agent-file-tree"))
    .getAllByRole("treeitem")
    .map((i) => i.dataset.path);

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  // The router moves the address the page reads, as Next's does: a click re-renders on the new file.
  nav.replace.mockImplementation((href: string) => query.move(href));
  query.current = new URLSearchParams("tab=contents");
  vi.mocked(api.agent).mockResolvedValue(triager());
  vi.mocked(api.skill).mockImplementation(async (_org, slug) => ({ slug, status: "active", latest_version: 5 }));
  vi.mocked(api.skillVersion).mockImplementation(async (_org, slug, version) => ({
    version,
    digest: "sha256:abc",
    files: { "SKILL.md": `---\nname: ${slug}\n---\nThe body of ${slug} v${version}.`, "templates/adr.md": "# {title}" },
  }));
  vi.mocked(api.hostedSource).mockResolvedValue({
    sha256: SHA,
    size_bytes: 900,
    files: ["main.py", "requirements.txt", "triager/__init__.py", "triager/rules.py", "triager/logo.png", "triager/big.json"],
    dependencies: "requirements.txt",
  });
  vi.mocked(api.agentSourceFile).mockImplementation(async (_org, _slug, _version, path) => {
    if (path === "triager/logo.png") return { path, size_bytes: 2048, text: null, unreadable: "binary" };
    if (path === "triager/big.json") return { path, size_bytes: 3 * 1024 * 1024, text: null, unreadable: "too_large" };
    if (path === "main.py") return { path, size_bytes: MAIN.length, text: MAIN, unreadable: null };
    if (path === "requirements.txt") return { path, size_bytes: 40, text: REQUIREMENTS, unreadable: null };
    return { path, size_bytes: 12, text: `# ${path}\n`, unreadable: null };
  });
});

describe("the Contents tab", () => {
  it("is a tab of the agent's page, after Definition, named in the address", async () => {
    query.current = new URLSearchParams();
    await open(page());
    const tabs = await screen.findByRole("navigation", { name: /Sections of Triager/ });
    const names = within(tabs).getAllByRole("link").map((l) => l.textContent);
    expect(names.slice(0, 3)).toEqual(["Overview", "Definition", "Contents"]);
    expect(screen.queryByTestId("agent-contents")).toBeNull();
  });

  it("lists the agent as files: its spec, its instructions, its zip under source/, its skills under skills/", async () => {
    await open(page());
    await waitFor(() => expect(item("skills/house-style/SKILL.md")).toBeDefined());
    expect(paths()).toEqual([
      "skills",
      "skills/house-style",
      "skills/house-style/templates",
      "skills/house-style/templates/adr.md",
      "skills/house-style/SKILL.md",
      "skills/madr-4",
      "skills/madr-4/templates",
      "skills/madr-4/templates/adr.md",
      "skills/madr-4/SKILL.md",
      "source",
      "source/triager",
      "source/triager/__init__.py",
      "source/triager/big.json",
      "source/triager/logo.png",
      "source/triager/rules.py",
      "source/main.py",
      "source/requirements.txt",
      "agent.yaml",
      "instructions.md",
    ]);
    expect(screen.getByRole("tree", { name: "Files of v2" })).toBeInTheDocument();
    // A pinned skill at its pin, an unpinned one at the skill's current version.
    expect(api.skillVersion).toHaveBeenCalledWith("acme", "madr-4", 2);
    expect(api.skillVersion).toHaveBeenCalledWith("acme", "house-style", 5);
    expect(api.hostedSource).toHaveBeenCalledWith("acme", SHA);
  });

  it("opens the entry point by default, fetched through the source route, raw and highlighted as Python", async () => {
    await open(page());
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("source/main.py"));
    expect(api.agentSourceFile).toHaveBeenCalledWith("acme", "triager", 2, "main.py");
    expect(shownText()).toBe(MAIN);
    expect(item("source/main.py")).toHaveAttribute("aria-selected", "true");
    const viewer = screen.getByTestId("code-viewer");
    await waitFor(() => expect(viewer).toHaveAttribute("data-language", "python"));
    await waitFor(() => {
      const keywords = [...viewer.querySelectorAll(".tok-keyword")].map((k) => k.textContent);
      expect(keywords).toEqual(expect.arrayContaining(["from", "import", "def"]));
    });
    expect(viewer.querySelector(".cm-lineNumbers")).not.toBeNull();
    expect(viewer.querySelector(".cm-content")).toHaveAttribute("aria-readonly", "true");
    expect(EditorView.findFromDOM(viewer.querySelector<HTMLElement>(".cm-editor")!)!.state.readOnly).toBe(true);
    expect(screen.getByTestId("contents-status").textContent).toContain("Python");
    expect(screen.getByTestId("contents-status").textContent).toContain("5 lines");
    expect(screen.getByRole("button", { name: "Copy the file" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download the file" })).toBeInTheDocument();
  });

  it("selecting a file puts it in the address, and &file= opens it", async () => {
    await open(page());
    await waitFor(() => expect(item("source/triager/rules.py")).toBeDefined());
    fireEvent.click(item("source/triager/rules.py")!);
    expect(nav.replace).toHaveBeenCalledWith("/agents/triager?tab=contents&file=source%2Ftriager%2Frules.py");

    query.current = new URLSearchParams("tab=contents&file=source/triager/rules.py");
    await open(page());
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("source/triager/rules.py"));
    expect(api.agentSourceFile).toHaveBeenCalledWith("acme", "triager", 2, "triager/rules.py");
    expect(shownText()).toBe("# triager/rules.py\n");
  });

  it("shows agent.yaml as the writer's YAML and instructions.md raw", async () => {
    query.current = new URLSearchParams("tab=contents&file=agent.yaml");
    await open(page());
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("agent.yaml"));
    expect(shownText()).toBe(toYaml(SPEC));
    await waitFor(() => expect(screen.getByTestId("code-viewer")).toHaveAttribute("data-language", "yaml"));

    query.current = new URLSearchParams("tab=contents&file=instructions.md");
    await open(page());
    await waitFor(() => expect(shownText()).toBe(INSTRUCTIONS));
    await waitFor(() => expect(screen.getByTestId("code-viewer")).toHaveAttribute("data-language", "markdown"));
    const viewer = screen.getByTestId("code-viewer");
    await waitFor(() => expect(viewer.querySelector(".tok-heading")?.textContent).toBe("# Triage"));
    expect([...viewer.querySelectorAll(".tok-string")].map((n) => n.textContent)).toEqual(["`billing`", "`ops`"]);
    expect(viewer.querySelector(".tok-strong")?.textContent).toBe("**queue**");
  });

  it("names a binary or oversize file of the source and never shows it", async () => {
    query.current = new URLSearchParams("tab=contents&file=source/triager/logo.png");
    await open(page());
    expect((await screen.findByTestId("contents-binary")).textContent).toBe("A binary file (2.0 KiB): it is not shown.");
    expect(screen.queryByTestId("code-viewer")).toBeNull();

    query.current = new URLSearchParams("tab=contents&file=source/triager/big.json");
    await open(page());
    expect((await screen.findByTestId("contents-too-large")).textContent).toBe(
      "3.0 MiB: larger than the 1 MiB the console shows.",
    );
  });

  it("an image-sourced agent shows a note in place of source/, and opens its instructions", async () => {
    const spec: AgentSpec = {
      instructions: "Answer.",
      runtime: {
        kind: "hosted",
        source: { type: "image", ref: "registry.example.com/triager:1", digest: `sha256:${"b".repeat(64)}` },
      } as AgentSpec["runtime"],
    };
    vi.mocked(api.agent).mockResolvedValue(triager(spec));
    await open(page());
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("instructions.md"));
    expect(paths()).toEqual(["agent.yaml", "instructions.md", "source"]);
    expect(api.hostedSource).not.toHaveBeenCalled();
    fireEvent.click(item("source")!);
    query.current = new URLSearchParams("tab=contents&file=source");
    await open(page());
    expect((await screen.findByTestId("contents-note-image")).textContent).toBe(
      `This version runs the image registry.example.com/triager:1@sha256:${"b".repeat(64)}. Its files are inside the image and cannot be read from the console.`,
    );
  });

  it("a code agent's source is a note naming its image and command", async () => {
    vi.mocked(api.agent).mockResolvedValue(
      triager({ runtime: { kind: "code", image: "triager", command: ["python", "-m", "triager"] } }),
    );
    query.current = new URLSearchParams("tab=contents&file=source");
    await open(page());
    expect((await screen.findByTestId("contents-note-code")).textContent).toContain(
      "the operator's image triager with the command python -m triager",
    );
  });

  it("a skill the reader cannot read is a note in the tree, and the rest of the tree shows", async () => {
    vi.mocked(api.skillVersion).mockImplementation(async (_org, slug, version) => {
      if (slug === "madr-4") throw new ApiError(404, { title: "Not found" });
      return { version, digest: "sha256:abc", files: { "SKILL.md": "ok" } };
    });
    query.current = new URLSearchParams("tab=contents&file=skills/madr-4");
    await open(page());
    expect((await screen.findByTestId("contents-note-skillUnreadable")).textContent).toBe(
      "You cannot read this skill (HTTP 404).",
    );
    expect(paths()).toContain("skills/house-style/SKILL.md");
    expect(paths()).toContain("source/main.py");
  });

  it("moves through the tree with the keyboard: down, up, left to fold, Enter to open", async () => {
    query.current = new URLSearchParams("tab=contents&file=agent.yaml");
    await open(page());
    await waitFor(() => expect(item("source/main.py")).toBeDefined());
    const spec = item("agent.yaml")!;
    expect(spec).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(spec, { key: "ArrowDown" });
    expect(item("instructions.md")).toHaveFocus();
    fireEvent.keyDown(item("instructions.md")!, { key: "ArrowUp" });
    fireEvent.keyDown(item("agent.yaml")!, { key: "ArrowUp" });
    expect(item("source/requirements.txt")).toHaveFocus();
    fireEvent.keyDown(item("source/requirements.txt")!, { key: "Enter" });
    expect(nav.replace).toHaveBeenCalledWith("/agents/triager?tab=contents&file=source%2Frequirements.txt");
    fireEvent.keyDown(item("source/requirements.txt")!, { key: "ArrowLeft" });
    expect(item("source")).toHaveFocus();
    expect(item("source")).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(item("source")!, { key: "ArrowLeft" });
    expect(item("source")).toHaveAttribute("aria-expanded", "false");
    expect(item("source/main.py")).toBeUndefined();
  });

  it("reads the version ?version= names, and its picker moves between versions", async () => {
    query.current = new URLSearchParams("tab=contents&version=1");
    await open(page());
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("instructions.md"));
    expect(shownText()).toBe("The first instructions.");
    expect(paths()).toEqual(["agent.yaml", "instructions.md"]);
    fireEvent.click(item("agent.yaml")!);
    expect(nav.replace).toHaveBeenCalledWith("/agents/triager?tab=contents&version=1&file=agent.yaml");
    fireEvent.change(screen.getByLabelText("Version"), { target: { value: "2" } });
    expect(nav.push).toHaveBeenCalledWith("/agents/triager?tab=contents");
  });

  it("a remote agent is its spec and its pinned card", async () => {
    const card = { url: "https://a2a.example.com/a2a", digest: "sha256:card", protocol_version: "0.3" };
    const spec: AgentSpec = {
      runtime: {
        kind: "a2a",
        card_url: "https://a2a.example.com/.well-known/agent.json",
        credential: "rovo",
        pinned_card: card,
      } as AgentSpec["runtime"],
    };
    vi.mocked(api.agent).mockResolvedValue(
      triager(spec, { kind: "remote", latest_version: 1, versions: [{ version: 1, spec, checksum: "sha256:1", pinned_by: [] }] }),
    );
    query.current = new URLSearchParams("tab=contents&file=card.json");
    await open(page());
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("card.json"));
    expect(paths()).toEqual(["agent.yaml", "card.json"]);
    expect(JSON.parse(shownText())).toEqual(card);
    await waitFor(() => expect(screen.getByTestId("code-viewer")).toHaveAttribute("data-language", "json"));
  });

  it("keeps a tab for each file opened, and closing the shown one shows its neighbour", async () => {
    await open(page());
    await waitFor(() => expect(item("source/triager/rules.py")).toBeDefined());
    fireEvent.click(item("source/triager/rules.py")!);
    fireEvent.click(item("agent.yaml")!);
    const tabs = screen.getByRole("navigation", { name: "Open files" });
    await waitFor(() =>
      expect(within(tabs).getAllByRole("button", { name: /^(?!Close)/ }).map((b) => b.textContent)).toEqual([
        "main.py",
        "rules.py",
        "agent.yaml",
      ]),
    );
    expect(within(tabs).getByRole("button", { name: "agent.yaml" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByTestId("contents-status").textContent).toContain("v2");
    fireEvent.click(within(tabs).getByRole("button", { name: "Close agent.yaml" }));
    expect(nav.replace).toHaveBeenLastCalledWith("/agents/triager?tab=contents&file=source%2Ftriager%2Frules.py");
    await waitFor(() => expect(screen.getByTestId("contents-path").textContent).toBe("source/triager/rules.py"));
    expect(within(tabs).queryByRole("button", { name: "agent.yaml" })).toBeNull();
  });

  it("says what the version is: kind, runtime, entry point, port, its zip, its pinned dependencies, its image, its variables' names", async () => {
    await open(page());
    const facts = await screen.findByRole("complementary", { name: "What it is" });
    expect(within(facts).getByTestId("facts-kind").textContent).toContain("Hosted agent, built from a source zip");
    expect(facts.textContent).toContain("python_3_13");
    expect(within(facts).getByTestId("facts-entry-point").textContent).toContain("python main.py");
    expect(within(facts).getByTestId("facts-protocols").textContent).toContain("responses · port 8088");
    await waitFor(() => expect(within(facts).getByTestId("facts-source").textContent).toContain("6 files, 900 B"));
    expect(within(facts).getByTestId("facts-built").textContent).toBe(
      `Built imageharbor.example.com/agents/triager@sha256:${"d".repeat(64)}`,
    );
    // The dependencies are read through the source route: each requirement, an unpinned one said so.
    const requirements = await within(facts).findByTestId("facts-requirements");
    expect([...requirements.querySelectorAll("li")].map((l) => l.textContent)).toEqual(["httpx==0.28.1", "richnot pinned"]);
    expect(api.agentSourceFile).toHaveBeenCalledWith("acme", "triager", 2, "requirements.txt");
    // A variable's name, never its value.
    const env = within(facts).getByTestId("facts-env");
    expect(env.textContent).toContain("LOG_LEVEL");
    expect(env.textContent).toContain("QUEUE_NAMES");
    expect(facts.textContent).not.toContain("billing,ops");
    expect(facts.textContent).not.toContain("debug");
  });

  it("names the open Python files that import the one shown", async () => {
    await open(page());
    await waitFor(() => expect(item("source/triager/rules.py")).toBeDefined());
    fireEvent.click(item("source/triager/rules.py")!);
    const facts = screen.getByRole("complementary", { name: "What it is" });
    await waitFor(() => expect(within(facts).getByTestId("facts-imported-by").textContent).toContain("source/main.py"));
    fireEvent.click(item("source/main.py")!);
    await waitFor(() => expect(within(facts).getByTestId("facts-imported-by").textContent).toContain("None of the open files"));
  });

  it("folds the What it is pane, and this browser remembers it folded", async () => {
    await open(page());
    const facts = await screen.findByRole("complementary", { name: "What it is" });
    const hide = within(facts).getByRole("button", { name: "Hide what it is" });
    expect(hide).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(hide);
    const show = within(facts).getByRole("button", { name: "Show what it is" });
    expect(show).toHaveAttribute("aria-expanded", "false");
    expect(within(facts).queryByTestId("facts-kind")).not.toBeVisible();
    expect(window.localStorage.getItem("tranibor.agent-contents.facts-folded")).toBe("1");

    await open(page());
    const again = await screen.findByRole("complementary", { name: "What it is" });
    expect(within(again).getByRole("button", { name: "Show what it is" })).toHaveAttribute("aria-expanded", "false");
  });

  it("Ctrl+P inside the explorer opens a quick-open that filters the paths, moves with the arrows and opens with Enter", async () => {
    await open(page());
    await waitFor(() => expect(item("source/triager/rules.py")).toBeDefined());
    // Bound to the explorer, not to the whole console.
    fireEvent.keyDown(document.body, { key: "p", ctrlKey: true });
    expect(screen.queryByTestId("quick-open")).toBeNull();
    fireEvent.keyDown(item("agent.yaml")!, { key: "p", ctrlKey: true });
    const dialog = screen.getByRole("dialog", { name: "Go to a file" });
    const field = within(dialog).getByRole("combobox", { name: "File name or path" });
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "rul" } });
    const options = within(dialog).getAllByRole("option").map((o) => o.textContent);
    expect(options[0]).toBe("rules.py source/triager");
    fireEvent.change(field, { target: { value: "py" } });
    const first = within(dialog).getAllByRole("option")[0]!.textContent;
    fireEvent.keyDown(field, { key: "ArrowDown" });
    expect(within(dialog).getAllByRole("option")[1]).toHaveAttribute("aria-selected", "true");
    const second = within(dialog).getAllByRole("option")[1]!;
    const picked = second.textContent!.split(" ");
    fireEvent.keyDown(field, { key: "Enter" });
    expect(first).not.toBe(second.textContent);
    expect(nav.replace).toHaveBeenLastCalledWith(
      `/agents/triager?tab=contents&file=${encodeURIComponent(`${picked[1]}/${picked[0]}`)}`,
    );
    expect(screen.queryByTestId("quick-open")).toBeNull();
  });

  it("the quick-open has a button, Cmd+P opens it too, and Escape closes it and gives the focus back", async () => {
    await open(page());
    await waitFor(() => expect(item("agent.yaml")).toBeDefined());
    fireEvent.click(screen.getByRole("button", { name: /Go to file/ }));
    expect(screen.getByTestId("quick-open")).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole("combobox", { name: "File name or path" }), { key: "Escape" });
    expect(screen.queryByTestId("quick-open")).toBeNull();
    item("agent.yaml")!.focus();
    fireEvent.keyDown(item("agent.yaml")!, { key: "P", metaKey: true });
    fireEvent.keyDown(screen.getByRole("combobox", { name: "File name or path" }), { key: "Escape" });
    expect(item("agent.yaml")).toHaveFocus();
  });
});

describe("the Contents tab compares two versions (S90-25)", () => {
  const SHA1 = `sha256:${"1".repeat(64)}`;
  const SHA2 = `sha256:${"2".repeat(64)}`;
  const zipSpec = (sha256: string, instructions: string): AgentSpec => ({
    instructions,
    runtime: {
      kind: "hosted",
      source: {
        type: "zip",
        sha256,
        runtime: "python_3_13",
        entry_point: ["python", "main.py"],
      },
      protocols: ["responses"],
      port: 8088,
    } as AgentSpec["runtime"],
  });
  const MAIN_V1 = "def main():\n    print('v1')\n";
  const MAIN_V2 = "def main():\n    print('v2')\n";
  const twoZips = (): Agent =>
    triager(zipSpec(SHA2, "Same instructions."), {
      versions: [
        {
          version: 2,
          spec: zipSpec(SHA2, "Same instructions."),
          checksum: "sha256:2",
          pinned_by: [],
        },
        {
          version: 1,
          spec: zipSpec(SHA1, "Same instructions."),
          checksum: "sha256:1",
          pinned_by: [],
        },
      ],
    });

  beforeEach(() => {
    vi.mocked(api.agent).mockResolvedValue(twoZips());
    vi.mocked(api.hostedSource).mockImplementation(
      async (_org, sha256): Promise<HostedSource> =>
        sha256 === SHA1
          ? {
              sha256,
              size_bytes: 300,
              files: ["main.py", "old.py", "requirements.txt", "logo.png"],
              digests: {
                "main.py": "a".repeat(64),
                "old.py": "b".repeat(64),
                "requirements.txt": "c".repeat(64),
                "logo.png": "d".repeat(64),
              },
            }
          : {
              sha256,
              size_bytes: 310,
              files: ["main.py", "new.py", "requirements.txt", "logo.png"],
              digests: {
                "main.py": "e".repeat(64),
                "new.py": "f".repeat(64),
                "requirements.txt": "c".repeat(64),
                "logo.png": "9".repeat(64),
              },
            },
    );
    vi.mocked(api.agentSourceFile).mockImplementation(
      async (_org, _slug, version, path) => {
        if (path === "main.py")
          return {
            path,
            size_bytes: 30,
            text: version === 1 ? MAIN_V1 : MAIN_V2,
            unreadable: null,
          };
        if (path === "logo.png")
          return { path, size_bytes: 2048, text: null, unreadable: "binary" };
        return { path, size_bytes: 12, text: `# ${path}\n`, unreadable: null };
      },
    );
  });

  const marks = () =>
    Object.fromEntries(
      within(screen.getByTestId("agent-file-tree"))
        .getAllByRole("treeitem")
        .flatMap((i) => {
          const mark = within(i).queryByTestId("tree-mark");
          return mark
            ? [
                [
                  i.dataset.path,
                  mark.querySelector("[aria-hidden]")!.textContent,
                ],
              ]
            : [];
        }),
    );

  it("marks each file modified, added or deleted from the zips' digests, and an unchanged file not at all", async () => {
    query.current = new URLSearchParams("tab=contents&against=1");
    await open(page());
    await waitFor(() =>
      expect(screen.getByTestId("compare-summary").textContent).toContain(
        "3 modified",
      ),
    );
    // agent.yaml too: the version names another zip.
    expect(marks()).toEqual({
      "agent.yaml": "M",
      "source/main.py": "M",
      "source/logo.png": "M",
      "source/new.py": "A",
      "source/old.py": "D",
    });
    expect(screen.getByTestId("compare-summary").textContent).toBe(
      "From v1 to v2: 3 modified, 1 added, 1 deleted.",
    );
    expect(
      screen.getByRole("tree", { name: "Files of v1 and v2" }),
    ).toBeInTheDocument();
    // Marked from the listings alone: no file was read to know it changed.
    expect(api.agentSourceFile).not.toHaveBeenCalledWith(
      "acme",
      "triager",
      1,
      "requirements.txt",
    );
  });

  it("opens a modified file side by side, the older version on the left, its changed line marked", async () => {
    query.current = new URLSearchParams(
      "tab=contents&against=1&file=source/main.py",
    );
    await open(page());
    const split = await screen.findByTestId("compare-split");
    expect(
      within(split)
        .getAllByRole("columnheader")
        .map((h) => h.textContent),
    ).toEqual(["v1", "v2"]);
    const changed = within(split)
      .getAllByTestId("compare-row")
      .filter((r) => r.querySelector(".bg-failed-soft, .bg-succeeded-soft"));
    expect(changed).toHaveLength(1);
    const cells = changed[0]!.querySelectorAll("td");
    expect(cells[1]!.textContent).toContain("print('v1')");
    expect(cells[1]!.className).toContain("bg-failed-soft");
    expect(cells[3]!.textContent).toContain("print('v2')");
    expect(cells[3]!.className).toContain("bg-succeeded-soft");
    expect(api.agentSourceFile).toHaveBeenCalledWith(
      "acme",
      "triager",
      1,
      "main.py",
    );
    expect(api.agentSourceFile).toHaveBeenCalledWith(
      "acme",
      "triager",
      2,
      "main.py",
    );
  });

  it("opens an added file on its one side, and says an unchanged file is the same", async () => {
    query.current = new URLSearchParams(
      "tab=contents&against=1&file=source/new.py",
    );
    await open(page());
    const split = await screen.findByTestId("compare-split");
    expect(
      within(split)
        .getAllByRole("columnheader")
        .map((h) => h.textContent),
    ).toEqual(["Not in v1", "v2"]);
    expect(api.agentSourceFile).not.toHaveBeenCalledWith(
      "acme",
      "triager",
      1,
      "new.py",
    );
    await act(async () => fireEvent.click(item("source/requirements.txt")!));
    expect(await screen.findByTestId("compare-same")).toHaveTextContent(
      "This file is the same in v1 and v2.",
    );
    expect(query.current.get("against")).toBe("1");
  });

  it("says a file one side cannot read is not compared, never compares it as garbage", async () => {
    query.current = new URLSearchParams(
      "tab=contents&against=1&file=source/logo.png",
    );
    await open(page());
    expect(await screen.findByTestId("compare-unreadable")).toHaveTextContent(
      /^v1: A binary file/,
    );
    expect(screen.queryByTestId("compare-split")).toBeNull();
  });

  it("puts both versions in the address from its picker, and Nothing goes back to one version", async () => {
    await open(page());
    const picker = await screen.findByTestId("contents-compare-with");
    expect(
      within(picker)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Nothing (this version alone)", "v1"]);
    fireEvent.change(picker, { target: { value: "1" } });
    expect(nav.push).toHaveBeenLastCalledWith(
      expect.stringContaining("against=1"),
    );
    query.move("/agents/triager?tab=contents&against=1");
    await waitFor(() =>
      expect(screen.getByTestId("contents-compare")).toBeInTheDocument(),
    );
    fireEvent.change(screen.getByTestId("contents-compare-with"), {
      target: { value: "" },
    });
    expect(nav.push).toHaveBeenLastCalledWith(
      expect.not.stringContaining("against"),
    );
  });
});
