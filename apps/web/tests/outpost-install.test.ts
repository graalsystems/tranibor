// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import {
  COMPOSE,
  DIGEST_PLACEHOLDER,
  OUTPOST_CHART,
  OUTPOST_IMAGE,
  composeFile,
  composeInstall,
  composePolicy,
  cosignDigest,
  helmEnrol,
  helmInstall,
  helmValues,
  OUTPOST_INSTALL,
  operatorGuideUrl,
  outpostEnv,
  outpostImage,
  releaseOf,
  starterPolicy,
  systemdEnrol,
  systemdUnit,
} from "@/lib/outpost-install";
import { POLICY_FILE } from "@/lib/outposts";
import { SOURCE_REPOSITORY } from "@/lib/publishing";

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
    expect(outpostImage("0.30.4")).toBe(`${OUTPOST_IMAGE}:0.30.4`);
    expect(outpostImage(null)).toBe(`${OUTPOST_IMAGE}:<version>`);
    expect(operatorGuideUrl("0.30.4")).toBe(
      `${SOURCE_REPOSITORY}/blob/v0.30.4/docs/outpost-operator.md`,
    );
    expect(operatorGuideUrl(null)).toBe(
      `${SOURCE_REPOSITORY}/blob/main/docs/outpost-operator.md`,
    );
  });

  it("fills the slug, the release and the token into the commands", () => {
    expect(helmInstall("perso", "0.30.4")).toBe(
      `helm install perso ${OUTPOST_CHART} --version 0.30.4 \\\n` +
        "  --namespace outposts --create-namespace --values perso.yaml",
    );
    expect(helmEnrol("perso", "tok-1")).toBe(
      "kubectl -n outposts create secret generic perso-enrolment --from-literal=token=tok-1\n" +
        "kubectl -n outposts logs -l app.kubernetes.io/instance=perso -c enrol --tail=20",
    );
    expect(systemdEnrol("tok-1")).toBe(
      "printf 'TRANIBOR_OUTPOST_ENROLMENT_TOKEN=%s\\n' 'tok-1' | sudo install -m 0600 /dev/stdin " +
        "/etc/tranibor-outpost/enrolment.env\n" +
        "sudo systemctl restart tranibor-outpost\n" +
        "sudo journalctl -n 30 --no-pager -u tranibor-outpost\n" +
        "# once the instance is approved, its token is spent:\n" +
        "sudo rm /etc/tranibor-outpost/enrolment.env",
    );
  });

  it("builds the Docker bundle's policy file the daemon loads, its audit log on the state volume", () => {
    expect(composePolicy(ORIGIN, [KEY])).toBe(read("compose-policy.yaml"));
    expect(COMPOSE.audit_file.startsWith(`${COMPOSE.state_dir}/`)).toBe(true);
  });

  it("shows the shipped compose file and unit whole, the publishing identity filled in", () => {
    const root = path.join(__dirname, "..", "..", "..", "deploy", "outpost");
    expect(composeFile()).toBe(readFileSync(path.join(root, "compose.yaml"), "utf-8"));
    expect(systemdUnit()).toBe(readFileSync(path.join(root, "tranibor-outpost.service"), "utf-8"));
    expect(composeFile()).toContain(`image: ${OUTPOST_IMAGE}:`);
    expect(systemdUnit()).toContain(`Documentation=${SOURCE_REPOSITORY}/blob/main/docs/outpost-operator.md`);
    expect(composeFile() + systemdUnit()).not.toContain("{{");
  });

  it("names the release, and the digest to verify, where the bundle reads them", () => {
    expect(outpostEnv("0.30.4")).toBe(
      `# /etc/tranibor-outpost/outpost.env\nTRANIBOR_VERSION=0.30.4\nTRANIBOR_OUTPOST_DIGEST=${DIGEST_PLACEHOLDER}\n`,
    );
    expect(outpostEnv(null)).toContain("TRANIBOR_VERSION=<version>\n");
    expect(cosignDigest("0.30.4")).toBe(
      `cosign verify ${OUTPOST_IMAGE}:0.30.4 \\\n` +
        `  --certificate-identity ${SOURCE_REPOSITORY}/.github/workflows/release.yml@refs/tags/v0.30.4 \\\n` +
        "  --certificate-oidc-issuer https://token.actions.githubusercontent.com \\\n" +
        `  | jq -r '.[0].critical.image."docker-manifest-digest"'`,
    );
    expect(composeInstall()).toContain("sudo install -d -o 1000 -g 1000 -m 0700 /etc/tranibor-outpost/credentials");
  });

  it("writes a comment, never a value, where the deployment declares no door", () => {
    expect(helmValues("perso", null, [KEY])).toContain("  # control_plane: this deployment declares no origin");
  });
});
