import { render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { FormFacts } from "@/components/admin/form-facts";
import { Cellule } from "@/components/admin/section";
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

  it("draws a fact that declares a tone as a badge of that tone, whatever its format", () => {
    render(
      <FormFacts
        facts={[
          { key: "w", label: "Close to the limit", tone: "warn" },
          { key: "d", label: "Past the limit", tone: "danger", format: "code" },
          { key: "p", label: "Plain" },
        ]}
        values={{ w: "45 of 50", d: "61 of 50", p: "12" }}
      />,
    );
    expect(screen.getByText("45 of 50").className).toMatch(/waiting|warn/);
    expect(screen.getByText("61 of 50").className).toMatch(/failed/);
    expect(screen.getByText("12").className).not.toMatch(/rounded-pill/);
  });

  it("opens a link in a new tab, without the opener, and still offers to copy it", () => {
    render(
      <FormFacts
        facts={[{ key: "l", label: "Last report", format: "link" }]}
        values={{ l: "https://x.example.test/reports/7" }}
      />,
    );
    const link = screen.getByRole("link", { name: /reports\/7/ });
    expect(link).toHaveAttribute("href", "https://x.example.test/reports/7");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.getByRole("button", { name: "Copy Last report" })).toBeInTheDocument();
  });

  it("keeps as text an address that is neither http(s) nor a path of this instance", () => {
    for (const bad of ["javascript:alert(1)", "//evil.example.test/x", "data:text/html,x", "/\\evil.example.test"]) {
      const { unmount } = render(
        <FormFacts facts={[{ key: "l", label: "Report", format: "link" }]} values={{ l: bad }} />,
      );
      expect(screen.queryByRole("link"), bad).toBeNull();
      expect(screen.getByText(bad)).toBeInTheDocument();
      unmount();
    }
    render(<Cellule valeur="/api/v1/reports/7" format="link" />);
    expect(screen.getByRole("link")).toHaveAttribute("href", "/api/v1/reports/7");
  });

  it("draws nothing when no fact has a value", () => {
    const { container } = render(<FormFacts facts={[{ key: "u", label: "ACS URL" }]} values={{ u: "" }} />);
    expect(container).toBeEmptyDOMElement();
  });
});
