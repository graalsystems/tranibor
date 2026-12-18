import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ModelsEditor } from "@/components/project-settings/agents-models-section";

const catalogue = [
  { value: "platform/standard", label: "platform/standard" },
  { value: "platform/strong", label: "platform/strong", detail: "Claude Opus" },
  { value: "platform/cheap", label: "platform/cheap" },
];

describe("the model profiles of a project", () => {
  it("offers every model of the catalogue even when a profile already names one", () => {
    render(
      <ModelsEditor
        models={{ profiles: { standard: { litellm_model: "platform/standard" } }, inherited: {} }}
        disponibles={catalogue}
        onSave={vi.fn()}
      />,
    );
    const field = screen.getByRole("combobox", { name: "profile:standard" });
    expect(field).toHaveValue("platform/standard");
    fireEvent.click(field);
    const offered = within(screen.getByRole("listbox")).getAllByRole("option").map((o) => o.dataset.value);
    expect(offered).toEqual(["platform/standard", "platform/strong", "platform/cheap"]);
  });

  it("keeps a model the catalogue no longer lists, and saves the one chosen", async () => {
    const onSave = vi.fn(async () => {});
    render(
      <ModelsEditor
        models={{ profiles: { cheap: { litellm_model: "legacy/mini" } }, inherited: { strong: "platform/strong" } }}
        disponibles={catalogue}
        onSave={onSave}
      />,
    );
    expect(screen.getByRole("combobox", { name: "profile:strong" })).toHaveAttribute(
      "placeholder",
      "Inherited: platform/strong",
    );
    const standard = screen.getByRole("combobox", { name: "profile:standard" });
    fireEvent.click(standard);
    const rows = within(screen.getByRole("listbox")).getAllByRole("option");
    expect(rows.map((o) => o.dataset.value)).toContain("legacy/mini");
    fireEvent.click(rows.find((o) => o.dataset.value === "platform/strong")!);
    fireEvent.click(screen.getByRole("button", { name: "Save the profiles" }));
    expect(onSave).toHaveBeenCalledWith({
      profiles: {
        cheap: { litellm_model: "legacy/mini", params: {}, max_turns_factor: 1 },
        standard: { litellm_model: "platform/strong", params: {}, max_turns_factor: 1 },
      },
      allow_unvalidated: false,
      inherited: {},
    });
  });
});
