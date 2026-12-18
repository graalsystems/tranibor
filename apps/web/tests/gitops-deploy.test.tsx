import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ReadTransition } from "@/components/workflows/document";
import { GitopsDeploy, deployOperations } from "@/components/workflows/gitops-deploy";
import { leaveTrainOperations } from "@/components/workflows/transition-fields";

/** "Deploy with Argo CD" on a transition (ADR 0302): one form writes the action, its approval and its guarantee. */
const bare: ReadTransition = { id: "t-deploy", from: "merged", to: "live", by: "platform" };

describe("deploying with Argo CD from the map", () => {
  it("writes the approved action, the guarantee, how long it waits and a failure path", () => {
    const apply = vi.fn();
    render(<GitopsDeploy id="t-deploy" read={bare} states={["merged", "needs_human"]} apply={apply} />);
    fireEvent.click(screen.getByText("Deploy with Argo CD"));
    fireEvent.change(screen.getByPlaceholderText("billing-api"), { target: { value: "api, web, api" } });
    const save = screen.getByRole("button", { name: "Save the deployment" });
    expect(save).toBeDisabled(); // an action without a failure path would be proposed again forever
    fireEvent.change(screen.getByTestId("deploy-fails-to"), { target: { value: "needs_human" } });
    fireEvent.click(save);

    const written = apply.mock.calls[0]!;
    expect(written.map((op) => op.op)).toEqual(["set_transition", "add_gate", "set_transition", "set_transition"]);
    expect(written[0].value.effects).toEqual([{ effect: "gitops.sync", with: { applications: ["api", "web"] } }]);
    expect(written[0].value.approval).toEqual({ approvers: [{ role: "approver" }] });
    expect(written[1]).toMatchObject({ transition: "t-deploy", gate: "applications_healthy" });
    expect(written[2]).toMatchObject({ field: "timeout_hours", value: 4 });
    expect(written[3]).toMatchObject({ field: "on_fail", value: { to: "merged", max_attempts: 1, escalate_to: "needs_human" } });
  });

  it("without names, the project's own applications; what the transition already has is kept", () => {
    const written = deployOperations(
      "t-deploy",
      { ...bare, gates: [{ name: "applications_healthy" }], on_fail: { to: "merged", max_attempts: 3, escalate_to: "needs_human" } },
      [],
      "project_owner",
      2,
      "",
    ) as { op: string; field?: string; value?: { effects?: unknown } }[];
    expect(written.map((op) => op.field)).toEqual(["action", "timeout_hours"]);
    expect(written[0]!.value!.effects).toEqual([{ effect: "gitops.sync" }]);
  });

  it("opens on a transition that already deploys, with what it deploys", () => {
    const read = { ...bare, action: { kind: "delivery.deploy", effects: [{ effect: "gitops.sync", with: { applications: ["api"] } }] } };
    render(<GitopsDeploy id="t-deploy" read={read} states={[]} apply={vi.fn()} />);
    expect(screen.getByTestId("gitops-deploy")).toHaveAttribute("open");
    expect(screen.getByDisplayValue("api")).toBeInTheDocument();
  });
});

/** The train is retired (S58-30b): a stored workflow that takes one leaves it from the map. */
describe("leaving a release train from the map", () => {
  const carried = { id: "t-live", from: "merged", to: "live", via: "release_train", train: { env: "prod" } } as ReadTransition;

  it("gives the transition to the workflow's system actor: without an actor the document is refused", () => {
    const actors = { owner: { type: "human", group: "owners", sla_hours: 8 }, ci: { type: "system" } } as never;
    expect(leaveTrainOperations("t-live", carried, actors)).toEqual([
      { op: "set_transition", id: "t-live", field: "via", unset: true },
      { op: "set_transition", id: "t-live", field: "train", unset: true },
      { op: "set_transition", id: "t-live", field: "by", value: "ci", style: "flow" },
    ]);
  });

  it("adds a system actor to a workflow that has none", () => {
    const [added, ...rest] = leaveTrainOperations("t-live", carried, {});
    expect(added).toEqual({ op: "add_actor", name: "platform", spec: { type: "system" } });
    expect(rest.at(-1)).toMatchObject({ field: "by", value: "platform" });
  });
});
