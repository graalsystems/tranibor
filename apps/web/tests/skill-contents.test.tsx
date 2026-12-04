import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MarkdownView } from "@/components/markdown-view";
import { Findings } from "@/components/skills/gate";
import { SkillPreview } from "@/components/skills/skill-contents";
import { SkillView } from "@/components/skills/skill-view";
import { api } from "@/lib/api";
import { fileTree, groupFindings, parseSkillMd, summariseContents } from "@/lib/skill-contents";
import type { SkillFinding } from "@/lib/types";

vi.mock("next/navigation", () => ({ usePathname: () => "/skills/diametral-deck", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", orgs: [{ slug: "acme" }], me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, skill: vi.fn(), skillVersion: vi.fn() } };
});

// The shape of `diametral-deck` v2 in production (OR-1204-09): a script and a PowerPoint skeleton.
const LAYOUTS = Array.from({ length: 14 }, (_, i) => i + 1);
const SKILL_MD = `---
name: diametral-deck
description: >
  Builds a PowerPoint deck on the house template,
  from a JSON description.
license: Proprietary
---

# Diametral deck

Run \`build_deck.py\` on a **deck.json**.

- one idea per slide
`;
const DECK: Record<string, string> = {
  "SKILL.md": SKILL_MD,
  "build_deck.py": "print('deck')\n",
  "skeleton/ppt/media/image1.svg": "<svg/>",
  "skeleton/ppt/media/image2.png": "iVBORw0KGgo=",
  "skeleton/ppt/slideMasters/slideMaster1.xml": "<p:sldMaster/>",
  "skeleton/ppt/slideMasters/_rels/slideMaster1.xml.rels": "<Relationships/>",
  "skeleton/ppt/theme/theme1.xml": "<a:theme/>",
  ...Object.fromEntries(LAYOUTS.map((n) => [`skeleton/ppt/slideLayouts/slideLayout${n}.xml`, "<p:sldLayout/>"])),
  ...Object.fromEntries(LAYOUTS.map((n) => [`skeleton/ppt/slideLayouts/_rels/slideLayout${n}.xml.rels`, "<Relationships/>"])),
};

const outbound = (host: string, file: string): SkillFinding => ({
  code: "outbound_url",
  severity: "warning",
  detail: `an outbound URL to ${host}`,
  file,
  line: 2,
});
// What the gate stored for v2: 48 outbound URLs, one per host and file, and a few others.
const STORED: SkillFinding[] = [
  ...LAYOUTS.flatMap((n) => [
    outbound("schemas.openxmlformats.org", `skeleton/ppt/slideLayouts/slideLayout${n}.xml`),
    outbound("schemas.microsoft.com", `skeleton/ppt/slideLayouts/slideLayout${n}.xml`),
  ]),
  ...LAYOUTS.map((n) => outbound("schemas.openxmlformats.org", `skeleton/ppt/slideLayouts/_rels/slideLayout${n}.xml.rels`)),
  outbound("purl.org", "build_deck.py"),
  outbound("www.w3.org", "skeleton/ppt/media/image1.svg"),
  outbound("schemas.openxmlformats.org", "build_deck.py"),
  outbound("schemas.openxmlformats.org", "skeleton/ppt/slideMasters/slideMaster1.xml"),
  outbound("schemas.openxmlformats.org", "skeleton/ppt/theme/theme1.xml"),
  outbound("schemas.openxmlformats.org", "skeleton/ppt/slideMasters/_rels/slideMaster1.xml.rels"),
  { code: "script", severity: "warning", detail: "an executable script ships with the skill", file: "build_deck.py" },
  { code: "licence_missing", severity: "warning", detail: "no licence found: the right to use it is unknown" },
  { code: "prompt_injection", severity: "critical", detail: "a prompt-injection phrase", file: "SKILL.md", line: 9 },
];

describe("a skill read for a person (OR-1204-09)", () => {
  it("splits the frontmatter from the instructions, a folded description joined", () => {
    const parsed = parseSkillMd(SKILL_MD);
    expect(parsed.meta).toEqual([
      ["name", "diametral-deck"],
      ["description", "Builds a PowerPoint deck on the house template, from a JSON description."],
      ["license", "Proprietary"],
    ]);
    expect(parsed.body.startsWith("# Diametral deck")).toBe(true);
    expect(parseSkillMd("# no frontmatter\n")).toEqual({ meta: [], body: "# no frontmatter\n" });
  });

  it("an Office skeleton is one PowerPoint template, with its parts counted", () => {
    const groups = summariseContents(Object.keys(DECK));
    expect(groups.map((g) => [g.kind, g.folder, g.files.length])).toEqual([
      ["powerpoint", "skeleton/ppt", 33],
      ["script", undefined, 1],
    ]);
    expect(groups[0]!.parts).toEqual({ layouts: 14, masters: 1, themes: 1, media: 2 });
  });

  it("the package files beside a part folder belong to its template", () => {
    const groups = summariseContents(["SKILL.md", "t/[Content_Types].xml", "t/_rels/.rels", "t/docProps/core.xml", "t/word/document.xml", "refs/guide.md"]);
    expect(groups.map((g) => [g.kind, g.files.length])).toEqual([
      ["word", 4],
      ["reference", 1],
    ]);
  });

  it("the tree counts the files of each folder, folders first", () => {
    const tree = fileTree(Object.keys(DECK));
    expect(tree.map((n) => [n.name, n.count])).toEqual([
      ["skeleton", 33],
      ["build_deck.py", 1],
      ["SKILL.md", 1],
    ]);
    const layouts = tree[0]!.children![0]!.children!.find((n) => n.name === "slideLayouts")!;
    expect(layouts.count).toBe(28);
    expect(layouts.children!.map((n) => n.name).slice(0, 3)).toEqual(["_rels", "slideLayout1.xml", "slideLayout2.xml"]);
  });

  it("findings are grouped by kind, the most severe first, each host once with its count", () => {
    const groups = groupFindings(STORED);
    expect(groups.map((g) => [g.code, g.count])).toEqual([
      ["prompt_injection", 1],
      ["outbound_url", 48],
      ["script", 1],
      ["licence_missing", 1],
    ]);
    expect(groups[1]!.details.map((d) => [d.detail, d.places.length])).toEqual([
      ["an outbound URL to schemas.openxmlformats.org", 32],
      ["an outbound URL to schemas.microsoft.com", 14],
      ["an outbound URL to purl.org", 1],
      ["an outbound URL to www.w3.org", 1],
    ]);
  });

  it("the scan reads as one line per kind, a repeated kind folded with its count", () => {
    render(<Findings findings={STORED} />);
    const lines = screen.getAllByTestId("finding-group");
    expect(lines).toHaveLength(4);
    const urls = lines[1]!;
    expect(urls.textContent).toContain("Outbound url");
    expect(urls.textContent).toContain("×48");
    expect(urls.textContent).toContain("4 distinct");
    expect(urls.querySelector("details")).not.toHaveAttribute("open");
    expect(lines[0]!.textContent).toContain("SKILL.md:9");
  });

  it("Preview shows the header, what the skill holds and the instructions rendered, never the raw YAML", () => {
    const opened = vi.fn();
    render(<SkillPreview files={DECK} onOpen={opened} />);
    const header = screen.getByTestId("skill-header");
    expect(header.textContent).toContain("diametral-deck");
    expect(header.textContent).toContain("from a JSON description.");
    expect(header.textContent).toContain("Proprietary");
    expect(screen.getByTestId("skill-preview").textContent).not.toContain("---");
    expect(screen.getByTestId("content-powerpoint").textContent).toBe(
      "PowerPoint template · 33 files under skeleton/ppt14 slide layouts, 1 slide master(s), 1 theme(s), 2 media file(s)",
    );
    expect(screen.getByRole("heading", { name: "Diametral deck" })).toBeInTheDocument();
    expect(screen.getByText("deck.json").tagName).toBe("STRONG");
    fireEvent.click(within(screen.getByTestId("content-script")).getByRole("button", { name: "build_deck.py" }));
    expect(opened).toHaveBeenCalledWith("build_deck.py");
  });

  it("the skill page opens on Preview; Raw shows a file as stored, picked from the tree", async () => {
    vi.mocked(api.skill).mockResolvedValue({ slug: "diametral-deck", description: "", latest_version: 2, versions: [{ version: 2 }], used_by: [] } as never);
    vi.mocked(api.skillVersion).mockResolvedValue({ version: 2, digest: `sha256:${"a".repeat(64)}`, files: DECK, findings: STORED, risk: "high", review_status: "approved" } as never);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SkillView slug="diametral-deck" />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByTestId("skill-preview")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Preview" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByLabelText("SKILL.md")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Raw" }));
    expect(screen.getByLabelText("SKILL.md").textContent).toBe(SKILL_MD);
    fireEvent.click(screen.getByRole("button", { name: "theme1.xml" }));
    expect(screen.getByLabelText("skeleton/ppt/theme/theme1.xml").textContent).toBe("<a:theme/>");
    expect(screen.getByRole("button", { name: "theme1.xml" })).toHaveAttribute("aria-current", "true");
  });

  it("a fenced block indented under a step is that step's code, not inline text", () => {
    render(<MarkdownView text={"1. Run it:\n   ```bash\n   mkdir -p out\n   python3 build.py\n   ```\n2. Read the answer."} />);
    const steps = screen.getAllByRole("listitem");
    expect(steps).toHaveLength(2);
    expect(steps[0]!.querySelector("pre")?.textContent).toBe("mkdir -p out\npython3 build.py");
    expect(steps[0]!.textContent).not.toContain("```");
    expect(steps[1]!.textContent).toBe("Read the answer.");
  });
});
