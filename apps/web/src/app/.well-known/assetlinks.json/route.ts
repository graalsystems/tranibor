// SPDX-License-Identifier: Apache-2.0
/**
 * Digital Asset Links (S112-54): tells Android that links of this host may open the phone application of
 * the people of apps, if it was signed with the certificate named here (`TRANIBOR_PHONE_CERT_SHA256`, its
 * SHA-256, several separated by commas). Without it there is no such file, and links open in the browser.
 */
export const dynamic = "force-dynamic";

const APPLICATION = "systems.graal.tranibor.phone";

/** As `assetlinks.json` wants it, from what `keytool` (colons) or `apksigner` (none) print. */
function fingerprint(said: string): string | null {
  const hex = said.replaceAll(":", "").trim().toUpperCase();
  return /^[0-9A-F]{64}$/.test(hex) ? hex.match(/../g)!.join(":") : null;
}

export function GET(): Response {
  const prints = (process.env.TRANIBOR_PHONE_CERT_SHA256 ?? "")
    .split(",")
    .map(fingerprint)
    .filter((print) => print !== null);
  if (prints.length === 0) return new Response(null, { status: 404 });
  return Response.json([
    {
      relation: ["delegate_permission/common.handle_all_urls"],
      target: { namespace: "android_app", package_name: APPLICATION, sha256_cert_fingerprints: prints },
    },
  ]);
}
