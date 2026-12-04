// SPDX-License-Identifier: Apache-2.0
/**
 * What an outpost's page tells its operator to install and run (OR-1204-19), as pure functions: the
 * release's two artefacts (the daemon's image and its chart), the starting policy file, the chart's
 * values, and the commands, with the outpost's slug, the door's origin and keys, the release and the
 * token filled in.
 *
 * Every path, name and command comes from `outpost-install.json`, which
 * `tests/web/test_outpost_install_matches_the_daemon.py` holds to the daemon, its Dockerfile, its chart
 * and the publishing identity; `tests/outpost-install.test.ts` holds what is built here to the fixtures
 * that test renders the chart with and loads with the daemon's own policy loader.
 */
import install from "./outpost-install.json";
import { controlPlaneLine, doorKeysLine } from "./outposts";
import { chartReference, imageName, SOURCE_REPOSITORY } from "./publishing";

export const OUTPOST_INSTALL = install;

/** The daemon's image and its chart, named from the publishing identity (ADR 0156), never spelt out. */
export const OUTPOST_IMAGE = imageName("outpost");
export const OUTPOST_CHART = chartReference("-outpost");

/** What a build that is not a release puts where a version goes: a placeholder, never a guess. */
export const VERSION_PLACEHOLDER = "<version>";

/**
 * The release a version names (`0.30.4`), as the registry tags the image and the chart; `null` for a
 * build that is not a release (`0.31.0.dev0`, empty), whose artefacts were never published.
 */
export function releaseOf(version: string | null | undefined): string | null {
  const bare = (version ?? "").trim().replace(/^v/, "");
  return /^\d+\.\d+\.\d+$/.test(bare) ? bare : null;
}

/** The daemon's image at a release. */
export function outpostImage(release: string | null): string {
  return `${OUTPOST_IMAGE}:${release ?? VERSION_PLACEHOLDER}`;
}

/** The secret the chart's enrolment container reads the token from: named in the values, not guessed. */
export function enrolmentSecret(slug: string): string {
  return `${slug}-enrolment`;
}

/** The operator's guide, at the release the platform runs (`main` for a build that is not one). */
export function operatorGuideUrl(release: string | null): string {
  return `${SOURCE_REPOSITORY}/blob/${release ? `v${release}` : "main"}/${install.guide}`;
}

/** The policy's body: the door to dial, the keys to obey, no endpoint yet, and the local audit log. */
function policyBody(origin: string | null | undefined, keys: readonly string[]): string[] {
  return [
    controlPlaneLine(origin),
    doorKeysLine(keys),
    "# The MCP servers of your network this outpost may call, each under an alias:",
    "# see the guide's section \"The policy file\". None yet: the outpost serves nothing.",
    "endpoints: {}",
    "audit:",
    `  file: ${install.audit_file}`,
  ];
}

/** The whole policy file to start from, for a daemon run outside Kubernetes. */
export function starterPolicy(origin: string | null | undefined, keys: readonly string[]): string {
  return [`# ${install.policy_file}`, ...policyBody(origin, keys)].join("\n") + "\n";
}

/** The chart's values: the same policy under `policy`, and the secret that will hold the token. */
export function helmValues(slug: string, origin: string | null | undefined, keys: readonly string[]): string {
  return (
    [
      `# ${slug}.yaml`,
      "policy:",
      ...policyBody(origin, keys).map((line) => `  ${line}`),
      "enrolment:",
      `  existingSecret: ${enrolmentSecret(slug)}`,
    ].join("\n") + "\n"
  );
}

/** Installs the chart; its enrolment container then waits for the token's secret. */
export function helmInstall(slug: string, release: string | null): string {
  return [
    `helm install ${slug} ${OUTPOST_CHART} --version ${release ?? VERSION_PLACEHOLDER} \\`,
    `  --namespace ${install.namespace} --create-namespace --values ${slug}.yaml`,
  ].join("\n");
}

/** The token, where the chart's enrolment container reads it, then the fingerprint it prints. */
export function helmEnrol(slug: string, token: string): string {
  return [
    `kubectl -n ${install.namespace} create secret generic ${enrolmentSecret(slug)} --from-literal=token=${token}`,
    `kubectl -n ${install.namespace} logs -l app.kubernetes.io/instance=${slug} -c enrol --tail=20`,
  ].join("\n");
}

/** The volumes and the policy file a container of the daemon runs with. */
function dockerMounts(slug: string): string {
  return [
    `-v "$PWD/policy.yaml:${install.policy_file}:ro"`,
    `-v ${slug}-state:${install.state_dir}`,
    `-v ${slug}-audit:${dirname(install.audit_file)}`,
  ].join(" ");
}

function dirname(path: string): string {
  return path.slice(0, path.lastIndexOf("/"));
}

/** Enrols one instance in a container, with the token: it prints the fingerprint to approve. */
export function dockerEnrol(slug: string, release: string | null, token: string): string {
  return `docker run --rm ${dockerMounts(slug)} ${outpostImage(release)} enrol --token ${token}`;
}

/** Runs the enrolled instance, on the same volumes, restarted with the machine. */
export function dockerRun(slug: string, release: string | null): string {
  return [
    `docker run -d --name tranibor-outpost-${slug} --restart unless-stopped \\`,
    `  ${dockerMounts(slug)} \\`,
    `  ${outpostImage(release)} run`,
  ].join("\n");
}
