import { describe, expect, it } from "vitest";
import {
  agentFiles,
  defaultFile,
  entryFile,
  fuzzyFilter,
  importedBy,
  languageOf,
  pythonImports,
  requirementLines,
} from "@/lib/agent-files";
import type { AgentSpec } from "@/lib/types";

/** The model behind the Contents tab's explorer (S90-24): which files an agent version is, which opens first. */
const zip = (entry_point: string[]): AgentSpec => ({
  runtime: {
    kind: "hosted",
    source: { type: "zip", sha256: `sha256:${"a".repeat(64)}`, runtime: "node_22", entry_point },
  } as AgentSpec["runtime"],
});

describe("the agent's files", () => {
  it("finds the file an entry point runs, whatever its interpreter", () => {
    const files = ["dist/index.js", "start.sh", "main.py"];
    expect(entryFile(zip(["node", "--enable-source-maps", "dist/index.js"]), files)).toBe("dist/index.js");
    expect(entryFile(zip(["./start.sh"]), files)).toBe("start.sh");
    expect(entryFile(zip(["python", "-m", "triager"]), files)).toBeNull();
  });

  it("opens the entry point, else the instructions, else the spec", () => {
    const listed = { files: ["main.py"] };
    const hosted = zip(["python", "main.py"]);
    expect(defaultFile(hosted, agentFiles({ spec: hosted, remote: false, source: listed, skills: [] }))).toBe(
      "source/main.py",
    );
    const prompt: AgentSpec = { instructions: "Answer." };
    expect(defaultFile(prompt, agentFiles({ spec: prompt, remote: false, skills: [] }))).toBe("instructions.md");
    expect(defaultFile({}, agentFiles({ spec: {}, remote: false, skills: [] }))).toBe("agent.yaml");
  });

  it("names a skill's image by its size, never its base64", () => {
    const files = agentFiles({
      spec: {},
      remote: false,
      skills: [{ slug: "brand", files: { "logo.png": "aGVsbG8=", "SKILL.md": "Use the logo." } }],
    });
    expect(files).toContainEqual(expect.objectContaining({ path: "skills/brand/logo.png", kind: "binary", label: "binary, 5 bytes" }));
    expect(files).toContainEqual({ path: "skills/brand/SKILL.md", kind: "text", text: "Use the logo." });
  });

  it("knows a file's language by its extension, a Dockerfile by its name", () => {
    expect(languageOf("source/pkg/agent.py")).toBe("python");
    expect(languageOf("agent.yaml")).toBe("yaml");
    expect(languageOf("instructions.md")).toBe("markdown");
    expect(languageOf("card.json")).toBe("json");
    expect(languageOf("src/index.tsx")).toBe("typescript");
    expect(languageOf("server.mjs")).toBe("javascript");
    expect(languageOf("pyproject.toml")).toBe("toml");
    expect(languageOf("run.sh")).toBe("shell");
    expect(languageOf("source/Dockerfile")).toBe("dockerfile");
    expect(languageOf("requirements.txt")).toBe("text");
    expect(languageOf(".env")).toBe("text");
  });

  it("matches a quick-open query as a subsequence, the file's own name first", () => {
    const paths = ["source/triager/rules.py", "source/requirements.txt", "skills/madr-4/SKILL.md", "agent.yaml"];
    expect(fuzzyFilter(paths, "rul")[0]).toBe("source/triager/rules.py");
    expect(fuzzyFilter(paths, "req")).toEqual(["source/requirements.txt"]);
    expect(fuzzyFilter(paths, "zzz")).toEqual([]);
    expect(fuzzyFilter(paths, "")).toEqual(paths);
  });

  it("reads a Python file's imports, absolute and relative, and who imports a module", () => {
    const main = "import os, json as j\nfrom triager.rules import route\nfrom . import helpers\n";
    const inner = "from .rules import route  # local\nfrom ..main import run\n";
    expect(pythonImports("main.py", main)).toEqual(new Set(["os", "json", "triager.rules", "triager.rules.route", "helpers"]));
    expect(pythonImports("triager/worker.py", inner)).toEqual(
      new Set(["triager.rules", "triager.rules.route", "main", "main.run"]),
    );
    const texts = new Map([
      ["main.py", main],
      ["triager/worker.py", inner],
    ]);
    expect(importedBy("triager/rules.py", texts)).toEqual(["main.py", "triager/worker.py"]);
    expect(importedBy("helpers.py", texts)).toEqual(["main.py"]);
    expect(importedBy("requirements.txt", texts)).toEqual([]);
  });

  it("lists a requirements file's lines, and which are pinned", () => {
    expect(requirementLines("# deps\nhttpx==0.28.1\nrich>=13  # any\n-r base.txt\n\npkg @ https://x/y.whl\n")).toEqual([
      { line: "httpx==0.28.1", pinned: true },
      { line: "rich>=13", pinned: false },
      { line: "pkg @ https://x/y.whl", pinned: true },
    ]);
  });
});
