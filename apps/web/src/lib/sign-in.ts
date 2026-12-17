// SPDX-License-Identifier: Apache-2.0
import { api } from "./api";
import { validOrgSlug } from "./remembered-org";

/**
 * Where the sign-in page's "Continue" goes, from what its organisation field holds, as the publisher's data
 * console's sign-in does (pick the organisation, then its identity provider):
 *
 * - an organisation's identifier: that organisation's own identity provider (`org=`); `remember` names it, so
 *   the console opens on it once signed in when the person is one of its members (`pickOrg`);
 * - a value with an "@" (an address, as the page used to ask): sent as the login hint, its domain picks the
 *   organisation's provider (ADR 0108), with the organisation the link or the host implies, if any;
 * - nothing: the instance's identity provider, with the implied organisation, as the secondary button.
 *
 * `implied` is the organisation of the host (ADR 0175) or of the sign-in link (`/login?org=`).
 */
export function organisationSignIn(
  next: string,
  typed: string,
  implied?: string,
): { url: string; remember: string | null } {
  const value = typed.trim();
  if (value.includes("@"))
    return {
      url: api.loginUrl(next, undefined, false, { org: implied, loginHint: value }),
      remember: null,
    };
  const org = value.toLowerCase();
  if (!org)
    return { url: api.loginUrl(next, undefined, false, { org: implied }), remember: null };
  return {
    url: api.loginUrl(next, undefined, false, { org }),
    remember: validOrgSlug(org),
  };
}
