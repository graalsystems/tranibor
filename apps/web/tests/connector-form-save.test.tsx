import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConnectorForm } from "@/components/project-settings/connector-form";
import type { ConnectorType } from "@/lib/types";

vi.mock("@/components/procedures/procedure-panel", () => ({
  ProcedurePanel: () => null,
  useProcedure: () => ({ data: undefined }),
}));

const SCM = {
  kind: "scm",
  type: "forge",
  display: "Forge",
  available: true,
  config_schema: {
    type: "object",
    properties: {
      merge_queue: { type: "boolean", default: true },
      merge_method: {
        type: "string",
        enum: ["MERGE", "SQUASH"],
        default: "SQUASH",
      },
    },
  },
  capabilities: ["scm"],
  secret_fields: [],
  pooled_fields: [],
} as unknown as ConnectorType;

const form = (onSave: (body: unknown) => Promise<void>) =>
  render(
    <ConnectorForm
      types={[SCM]}
      onSave={onSave}
      onSecret={async () => undefined}
      onClearSecret={async () => undefined}
    />,
  );

describe("saving a connector", () => {
  it("sends one save for a double click, and can save again once it is answered", async () => {
    let answer = () => {};
    const onSave = vi.fn(
      () => new Promise<void>((resolve) => (answer = resolve)),
    );
    form(onSave);
    const save = screen.getByRole("button", { name: "Save" });
    fireEvent.click(save);
    fireEvent.click(save);
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(save).toBeDisabled();
    answer();
    await waitFor(() => expect(save).toBeEnabled());
  });

  it("shows the defaults that apply to what nobody set, without writing them down", () => {
    const onSave = vi.fn(async () => undefined);
    form(onSave);
    expect(screen.getByLabelText("merge queue")).toBeChecked();
    expect(screen.getByLabelText("merge method")).toHaveDisplayValue(
      "Default: SQUASH",
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ config: {} }),
    );
  });

  it("an unticked default is sent as off", () => {
    const onSave = vi.fn(async () => undefined);
    form(onSave);
    fireEvent.click(screen.getByLabelText("merge queue"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ config: { merge_queue: false } }),
    );
  });
});
