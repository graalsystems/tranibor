// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  dockerEnrol,
  dockerRun,
  helmEnrol,
  helmInstall,
  helmValues,
  OUTPOST_INSTALL,
  operatorGuideUrl,
  outpostImage,
  releaseOf,
  starterPolicy,
} from "@/lib/outpost-install";
import { POLICY_FILE } from "@/lib/outposts";

/**
 * What the outpost's page tells its operator to install (OR-1204-19). The two files of
 * `fixtures/outpost-install/` are what these functions build for one outpost; the Python test
 * `tests/web/test_outpost_install_matches_the_daemon.py` renders the chart with the values file and
 * loads both policies with the daemon's own loader. A change here that the daemon or the chart would
 * not take fails one side or the other.
 */
const FIXTURES = path.join(__dirname, "fixtures", "outpost-install");
const read = (name: string) => readFileSync(path.join(FIXTURES, name), "utf-8");
// The public example key of the platform's contracts (`outpost-policy.example.yaml`), not a door's.
const KEY = "3k9fZti-P3Z9Du9RmNmJm-pNxgUQSHfGN_bx7DmXwNw";
const ORIGIN = "https://outposts.example.com";

describe("installing an outpost's daemon (OR-1204-19)", () => {
  it("builds the chart's values the chart renders and the daemon loads", () => {
    expect(helmValues("perso", ORIGIN, [KEY])).toBe(read("values.yaml"));
  });

  it("builds the policy file the daemon loads", () => {
    expect(starterPolicy(ORIGIN, [KEY])).toBe(read("policy.yaml"));
  });

  it("points at the daemon's own policy path, not a name it never reads", () => {
    // The JSON's path is held to the daemon's default by the Python test; the page reads no other.
    expect(POLICY_FILE).toBe(OUTPOST_INSTALL.policy_file);
    expect(POLICY_FILE).not.toBe("/etc/tranibor-outpost/policy.yaml");
    expect(starterPolicy(ORIGIN, [KEY]).startsWith(`# ${POLICY_FILE}\n`)).toBe(true);
  });

  it("names a release only when the platform runs one", () => {
    expect(releaseOf("0.30.4")).toBe("0.30.4");
    expect(releaseOf("v0.30.4")).toBe("0.30.4");
    expect(releaseOf("0.31.0.dev0")).toBeNull();
    expect(releaseOf(undefined)).toBeNull();
    expect(outpostImage("0.30.4")).toBe("ghcr.io/graalsystems/tranibor-outpost:0.30.4");
    expect(outpostImage(null)).toBe("ghcr.io/graalsystems/tranibor-outpost:<version>");
    expect(operatorGuideUrl("0.30.4")).toBe(
      "https://github.com/graalsystems/tranibor/blob/v0.30.4/docs/outpost-operator.md",
    );
    expect(operatorGuideUrl(null)).toBe(
      "https://github.com/graalsystems/tranibor/blob/main/docs/outpost-operator.md",
    );
  });

  it("fills the slug, the release and the token into the commands", () => {
    expect(helmInstall("perso", "0.30.4")).toBe(
      "helm install perso oci://ghcr.io/graalsystems/charts/tranibor-outpost --version 0.30.4 \\\n" +
        "  --namespace outposts --create-namespace --values perso.yaml",
    );
    expect(helmEnrol("perso", "tok-1")).toBe(
      "kubectl -n outposts create secret generic perso-enrolment --from-literal=token=tok-1\n" +
        "kubectl -n outposts logs -l app.kubernetes.io/instance=perso -c enrol --tail=20",
    );
    const { policy_file: policy, state_dir: state, audit_file: audit } = OUTPOST_INSTALL;
    const mounts =
      `-v "$PWD/policy.yaml:${policy}:ro" -v perso-state:${state} ` +
      `-v perso-audit:${audit.slice(0, audit.lastIndexOf("/"))}`;
    expect(dockerEnrol("perso", "0.30.4", "tok-1")).toBe(
      `docker run --rm ${mounts} ghcr.io/graalsystems/tranibor-outpost:0.30.4 enrol --token tok-1`,
    );
    expect(dockerRun("perso", "0.30.4")).toContain(`${mounts} \\\n  ghcr.io/graalsystems/tranibor-outpost:0.30.4 run`);
  });

  it("writes a comment, never a value, where the deployment declares no door", () => {
    expect(helmValues("perso", null, [KEY])).toContain("  # control_plane: this deployment declares no origin");
  });
});
