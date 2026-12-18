// SPDX-License-Identifier: Apache-2.0
/**
 * A recipe's parameters are a form, a table included (S102-05, ADR 0334 §5): the artifact's page of its owner
 * draws the form of a recipe that declares parameters, a table as an editable grid (rows added and removed, at
 * most 200), a column whose `options_from` names a read as a choice among the values that read gives, and saves
 * the values alone. A recipe without parameters draws nothing.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MAX_ROWS, maxRows, RecipeParams } from "@/components/person-artifacts/recipe-params";

const mocks = vi.hoisted(() => ({
  artifactRecipeParams: vi.fn(),
  setArtifactRecipeParams: vi.fn(),
  artifactRecipeOptions: vi.fn(),
}));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const PARAMETERS = {
  type: "object",
  properties: {
    since: { type: "string", format: "date", title: "From" },
    dry_run: { type: "boolean", title: "Dry run" },
    mapping: {
      type: "array",
      title: "Category to kind",
      maxItems: 2,
      items: {
        type: "object",
        properties: {
          category: { type: "string", title: "Category" },
          kind: { type: "string", title: "Kind", options_from: { connector: "target", operation: "list_kinds" } },
          rate: { type: "number", title: "Rate" },
        },
        required: ["category", "kind"],
      },
    },
  },
  required: ["since"],
};
const FORM = {
  artifact_id: "a9",
  parameters: PARAMETERS,
  params: { since: "2026-12-01", mapping: [{ category: "fuel", kind: "travel" }] },
  script_digest: "sha256:0",
  version: 1,
};

function draw() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RecipeParams artifact="a9" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.artifactRecipeParams.mockResolvedValue(FORM);
  mocks.setArtifactRecipeParams.mockImplementation(async (_id: string, body: { params: unknown }) => ({ ...FORM, params: body.params }));
  mocks.artifactRecipeOptions.mockResolvedValue({
    parameter: "mapping",
    column: "kind",
    connector: "target",
    operation: "list_kinds",
    options: [
      { value: "travel", label: "Travel" },
      { value: "food", label: "Food" },
    ],
    truncated: false,
  });
});

describe("the form of a recipe's parameters", () => {
  it("draws each parameter with its value, and a column with options_from as a choice the server's read fills", async () => {
    draw();
    const form = await screen.findByRole("region", { name: "Parameters" });
    expect(within(form).getByLabelText(/From/)).toHaveValue("2026-12-01");
    expect(within(form).getByLabelText("Dry run")).not.toBeChecked();
    const kind = await within(form).findByRole("combobox", { name: "Kind 1" });
    expect(kind).toHaveValue("travel");
    expect(within(kind).getAllByRole("option").map((option) => option.textContent)).toEqual(["Choose a value", "Travel", "Food"]);
    // The read is named by the recipe: the console names only the parameter and the column.
    expect(mocks.artifactRecipeOptions).toHaveBeenCalledWith("a9", "mapping", "kind");
    expect(within(form).getByRole("textbox", { name: "Category 1" })).toHaveValue("fuel");
  });

  it("adds and removes rows of the grid, never past its most, and saves the values alone", async () => {
    draw();
    const grid = await screen.findByTestId("param-mapping");
    const add = within(grid).getByRole("button", { name: "Add a row" });
    expect(within(grid).getByText("1 of 2 rows")).toBeInTheDocument();
    fireEvent.click(add);
    expect(within(grid).getByText("2 of 2 rows")).toBeInTheDocument();
    expect(add).toBeDisabled();
    fireEvent.change(within(grid).getByRole("textbox", { name: "Category 2" }), { target: { value: "meals" } });
    fireEvent.change(await within(grid).findByRole("combobox", { name: "Kind 2" }), { target: { value: "food" } });
    fireEvent.change(within(grid).getByRole("spinbutton", { name: "Rate 2" }), { target: { value: "10" } });
    fireEvent.click(within(grid).getByRole("button", { name: "Remove row 1" }));
    expect(within(grid).getByText("1 of 2 rows")).toBeInTheDocument();
    expect(add).not.toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Save the values" }));
    await waitFor(() => expect(mocks.setArtifactRecipeParams).toHaveBeenCalledTimes(1));
    expect(mocks.setArtifactRecipeParams).toHaveBeenCalledWith("a9", {
      params: { since: "2026-12-01", mapping: [{ category: "meals", kind: "food", rate: 10 }] },
    });
    expect(await screen.findByText("Saved: the next run takes these values. The script is unchanged.")).toBeInTheDocument();
  });

  it("says why the server refused the values", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.setArtifactRecipeParams.mockRejectedValue(new ApiError(422, { title: "Unprocessable", detail: "the recipe's parameters: `since` is required" } as never));
    draw();
    fireEvent.click(await screen.findByRole("button", { name: "Save the values" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("`since` is required");
  });

  it("lets the person type a value when the read cannot be made, and says why", async () => {
    const { ApiError } = await import("@/lib/api");
    mocks.artifactRecipeOptions.mockRejectedValue(new ApiError(422, { title: "Unprocessable", detail: "`list_kinds` of `target` writes" } as never));
    draw();
    const typed = await screen.findByRole("textbox", { name: "Kind 1" });
    expect(typed).toHaveValue("travel");
    expect(screen.getByText(/Its values could not be read: `list_kinds` of `target` writes/)).toBeInTheDocument();
  });

  it("holds 200 rows at most, whatever the recipe declares", () => {
    expect(MAX_ROWS).toBe(200);
    expect(maxRows({ type: "array" })).toBe(200);
    expect(maxRows({ type: "array", maxItems: 5000 })).toBe(200);
    expect(maxRows({ type: "array", maxItems: 3 })).toBe(3);
  });

  it("draws nothing for a recipe without parameters, or an artifact without a recipe", async () => {
    mocks.artifactRecipeParams.mockResolvedValue({ ...FORM, parameters: null, params: {} });
    const { container, unmount } = draw();
    await waitFor(() => expect(mocks.artifactRecipeParams).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    unmount();
    mocks.artifactRecipeParams.mockRejectedValue(new Error("409 no_recipe"));
    const again = draw();
    await waitFor(() => expect(mocks.artifactRecipeParams).toHaveBeenCalledTimes(2));
    expect(again.container).toBeEmptyDOMElement();
  });
});
