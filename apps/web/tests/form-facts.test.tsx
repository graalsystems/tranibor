import { render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { FormFacts } from "@/components/admin/form-facts";
import type { AdminFact } from "@/lib/types";

// Read at run time, not imported: the web image's build context holds only `packages/contracts/ts`.
const schema = JSON.parse(
  readFileSync(path.resolve(__dirname, "../../../packages/contracts/schemas/ui-manifest.schema.json"), "utf8"),
) as { $defs: { fact: { properties: { format: { enum: string[] } } } } };

describe("a form block's facts (#2955)", () => {
  it("draws every format the schema allows", () => {
    for (const format of schema.$defs.fact.properties.format.enum) {
      const fact = { key: "k", label: `Fact ${format}`, format } as AdminFact;
      const { unmount } = render(<FormFacts facts={[fact]} values={{ k: "set" }} />);
      expect(screen.getByText(`Fact ${format}`), format).toBeInTheDocument();
      unmount();
    }
  });

  it("draws a secret that is missing as a failed-tone badge, and one that is set as ok", () => {
    const facts: AdminFact[] = [{ key: "s", label: "Client secret", format: "state" }];
    const { rerender } = render(<FormFacts facts={facts} values={{ s: "missing" }} />);
    expect(screen.getByText("missing").className).toMatch(/failed/);
    rerender(<FormFacts facts={facts} values={{ s: "set" }} />);
    expect(screen.getByText("set").className).not.toMatch(/failed/);
  });

  it("gives a URL a copy button named after it, and shows the description under the label", () => {
    render(
      <FormFacts
        facts={[{ key: "u", label: "ACS URL", description: "Register it at the IdP", format: "url" }]}
        values={{ u: "https://x.example.test/acs" }}
      />,
    );
    const facts = screen.getByLabelText("Values set by the platform");
    expect(within(facts).getByText("Register it at the IdP")).toBeInTheDocument();
    expect(within(facts).getByRole("button", { name: "Copy ACS URL" })).toBeInTheDocument();
  });

  it("draws nothing when no fact has a value", () => {
    const { container } = render(<FormFacts facts={[{ key: "u", label: "ACS URL" }]} values={{ u: "" }} />);
    expect(container).toBeEmptyDOMElement();
  });
});
