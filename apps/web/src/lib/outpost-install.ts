// SPDX-License-Identifier: Apache-2.0
/**
 * What an outpost's page tells its operator to install and run (OR-1204-19), as pure functions: the
 * release's two artefacts (the daemon's image and its chart), the starting policy file, the chart's
 * values, and the commands, with the outpost's slug, the door's origin and keys, the release and the
 * token filled in. Without Kubernetes, the supported way is Docker Compose under systemd (ADR 0280):
 * the shipped `deploy/outpost/compose.yaml` and `tranibor-outpost.service`, shown whole.
 *
 * Every path, name and command comes from `outpost-install.json`, which
 * `tests/web/test_outpost_install_matches_the_daemon.py` holds to the daemon, its Dockerfile, its chart,
 * the Docker bundle and the publishing identity; the bundle's two files come from `outpost-bundle.json`,
 * which `tools/outpost_bundle.py` writes from them; `tests/outpost-install.test.ts` holds what is built
 * here to the fixtures that test renders the chart with and loads with the daemon's own policy loader.
 */
import bundle from "./outpost-bundle.json";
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
function policyBody(
  origin: string | null | undefined,
  keys: readonly string[],
  auditFile: string = install.audit_file,
): string[] {
  return [
    controlPlaneLine(origin),
    doorKeysLine(keys),
    "# The MCP servers of your network this outpost may call, each under an alias:",
    "# see the guide's section \"The policy file\". None yet: the outpost serves nothing.",
    "endpoints: {}",
    "audit:",
    `  file: ${auditFile}`,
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

/** Where the Docker bundle lives on the outpost's machine, and the paths inside its container. */
export const COMPOSE = install.compose;

/** What `outpost.env` says until the operator pastes the digest `cosign verify` printed. */
export const DIGEST_PLACEHOLDER = "<the digest cosign verify printed>";

/** A file of `outpost-bundle.json` as the operator copies it: the publishing identity filled in. */
function filled(text: string): string {
  return text
    .replaceAll("{{outpost_image}}", OUTPOST_IMAGE)
    .replaceAll("{{source_repository}}", SOURCE_REPOSITORY);
}

/** `deploy/outpost/compose.yaml`, byte for byte: it reads the release from `outpost.env`. */
export function composeFile(): string {
  return filled(bundle.compose);
}

/** `deploy/outpost/tranibor-outpost.service`, byte for byte. */
export function systemdUnit(): string {
  return filled(bundle.unit);
}

/** The policy file of the Docker bundle: the same body, its audit log on the state volume. */
export function composePolicy(origin: string | null | undefined, keys: readonly string[]): string {
  return [`# ${COMPOSE.policy_file}`, ...policyBody(origin, keys, COMPOSE.audit_file)].join("\n") + "\n";
}

/** The directory of the bundle, the credentials' own (readable by the container's user), the unit enabled. */
export function composeInstall(): string {
  const { directory, uid, unit, unit_dir: unitDir } = COMPOSE;
  return [
    `sudo install -d -m 0755 ${directory}`,
    `sudo install -d -o ${uid} -g ${uid} -m 0700 ${directory}/credentials`,
    `# compose.yaml, policy.yaml and outpost.env in ${directory}, ${unit}.service in ${unitDir}; then:`,
    "sudo systemctl daemon-reload",
    `sudo systemctl enable ${unit}`,
  ].join("\n");
}

/** Verifies the release's image (keyless, by the release workflow) and prints the digest to pin. */
export function cosignDigest(release: string | null): string {
  const version = release ?? VERSION_PLACEHOLDER;
  return [
    `cosign verify ${outpostImage(release)} \\`,
    `  --certificate-identity ${SOURCE_REPOSITORY}/.github/workflows/release.yml@refs/tags/v${version} \\`,
    "  --certificate-oidc-issuer https://token.actions.githubusercontent.com \\",
    `  | jq -r '.[0].critical.image."docker-manifest-digest"'`,
  ].join("\n");
}

/** `outpost.env`: the release the platform runs and the digest of its image. No secret. */
export function outpostEnv(release: string | null): string {
  return (
    [
      `# ${COMPOSE.directory}/outpost.env`,
      `TRANIBOR_VERSION=${release ?? VERSION_PLACEHOLDER}`,
      `TRANIBOR_OUTPOST_DIGEST=${DIGEST_PLACEHOLDER}`,
    ].join("\n") + "\n"
  );
}

/** The token in a file only root reads, the unit started, the fingerprint read from the journal. */
export function systemdEnrol(token: string): string {
  const { directory, unit } = COMPOSE;
  return [
    `printf 'TRANIBOR_OUTPOST_ENROLMENT_TOKEN=%s\\n' '${token}' | sudo install -m 0600 /dev/stdin ${directory}/enrolment.env`,
    `sudo systemctl restart ${unit}`,
    `sudo journalctl -n 30 --no-pager -u ${unit}`,
    "# once the instance is approved, its token is spent:",
    `sudo rm ${directory}/enrolment.env`,
  ].join("\n");
}
