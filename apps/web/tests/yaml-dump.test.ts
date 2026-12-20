import { describe, expect, it } from "vitest";
import { toYaml } from "@/lib/yaml-dump";

/** The YAML writer of the agent's Contents tab (S90-23): block style, quoting what a reader would misread. */
describe("toYaml", () => {
  it("writes nested maps and lists in block style, keys in their order", () => {
    expect(toYaml({ model: "profile:standard", limits: { max_turns: 3 }, skills: [{ slug: "madr-4", version: 1 }], tags: [] })).toBe(
      "model: profile:standard\nlimits:\n  max_turns: 3\nskills:\n  - slug: madr-4\n    version: 1\ntags: []\n",
    );
  });

  it("writes a multi-line string as a literal block, keeping or dropping its last newline", () => {
    expect(toYaml({ a: "one\n\ntwo" })).toBe("a: |-\n  one\n\n  two\n");
    expect(toYaml({ a: "one\ntwo\n" })).toBe("a: |\n  one\n  two\n");
    expect(toYaml(["x\ny"])).toBe("- |-\n  x\n  y\n");
  });

  it("quotes every string a YAML reader would take for something else", () => {
    for (const text of ["true", "No", "null", "~", "1.0", "2026-12-20", "a: b", "-x", "x #y", "", " lead", "trail ", "@me", "{a}", "*ref"])
      expect(toYaml({ k: text })).toBe(`k: ${JSON.stringify(text)}\n`);
  });

  it("quotes a multi-line string a literal block would change", () => {
    expect(toYaml({ k: "  indented\nfirst" })).toBe('k: "  indented\\nfirst"\n');
    expect(toYaml({ k: "a\r\nb" })).toBe('k: "a\\r\\nb"\n');
    expect(toYaml({ k: "a\n\n" })).toBe('k: "a\\n\\n"\n');
  });

  it("writes scalars, empty values and nested lists, and leaves out undefined keys", () => {
    expect(toYaml({ x: 1.5, b: false, z: null, u: undefined, o: {}, l: [[1], []] })).toBe(
      "x: 1.5\nb: false\nz: null\no: {}\nl:\n  - - 1\n  - []\n",
    );
  });
});
