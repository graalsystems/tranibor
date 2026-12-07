import { defineConfig } from "@playwright/test";

/**
 * A phone through the relay (S89-47): the console is not served by this config, the relay is. The Python test
 * `tests/relay/test_scenario_one.py` starts the relay, the test CA and the installation, then runs this config
 * with where to reach them:
 *
 *   SCENARIO_HOST         the installation's name at the relay, `<id>.<relay-domain>` (the page's origin)
 *   SCENARIO_RELAY_PORT   the port on this machine where the relay's SNI listener is published
 *   SCENARIO_SPKI         base64 SHA-256 of the public key of the certificate the edge obtained from the CA
 *
 * The name resolves to the relay's port (a resolver rule, no DNS), and the browser accepts exactly the one
 * certificate whose key is the pinned one: the test has already verified, in Python, that this certificate
 * chains to the test CA's root. A browser's own trust store is not changed (it needs NSS tools a CI runner
 * may not have); the pin is the narrowest door that keeps the TLS handshake the phone really makes.
 */
function need(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set: this config is run by tests/relay/test_scenario_one.py`);
  return value;
}

export default defineConfig({
  testDir: "./e2e-relay",
  timeout: 15 * 60_000,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: `https://${need("SCENARIO_HOST")}`,
    trace: "retain-on-failure",
    launchOptions: {
      args: [
        `--host-resolver-rules=MAP ${need("SCENARIO_HOST")} 127.0.0.1:${need("SCENARIO_RELAY_PORT")}`,
        `--ignore-certificate-errors-spki-list=${need("SCENARIO_SPKI")}`,
      ],
    },
  },
  projects: [{ name: "phone", use: { browserName: "chromium" } }],
});
