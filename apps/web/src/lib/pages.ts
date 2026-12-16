// SPDX-License-Identifier: Apache-2.0
import type { ArtifactPageRefused } from "@tranibor/contracts/api";
import type { ArtifactProvenance } from "@tranibor/contracts/schemas";

/** Why the server does not run a page (S95-15, ADR 0301 points 1 to 3). */
export type PageRefusal = NonNullable<ArtifactPageRefused["code"]>;

/** Every refusal the console words; a code it does not know is said with the server's own sentence. */
const REFUSALS: Record<PageRefusal, true> = {
  not_a_page: true,
  no_content_origin: true,
  pages_off: true,
  restricted: true,
  tainted: true,
  provenance_unknown: true,
  handed_file: true,
  sourced: true,
  too_large: true,
  no_browser_session: true,
  altered: true,
  too_many: true,
};
/** The refusals its administrator can change, in the organisation's "Web pages and diagrams" card. */
export const CHOSEN_BY_THE_ORGANISATION: ReadonlySet<PageRefusal> = new Set(["pages_off", "sourced"]);
export const isRefusal = (code: unknown): code is PageRefusal => typeof code === "string" && Object.hasOwn(REFUSALS, code);

/** The two types the frame shows: a page a model wrote, and a diagram the platform's own page draws. */
export type PageType = "html" | "mermaid";
export const isPage = (type: string | null | undefined): type is PageType => type === "html" || type === "mermaid";
/** The file each is downloaded as (`artifact_exports`' source export). */
export const PAGE_EXTENSION: Record<PageType, string> = { html: "html", mermaid: "mmd" };

/**
 * What the frame is denied, feature by feature: the list the content host answers with
 * (`apps/api/src/tranibor_api/content/headers.py`, held equal by `tests/page-frame.test.tsx`).
 */
export const DENIED_FEATURES = [
  "accelerometer", "ambient-light-sensor", "autoplay", "bluetooth", "browsing-topics", "camera", "clipboard-read",
  "clipboard-write", "compute-pressure", "display-capture", "encrypted-media", "fullscreen", "gamepad", "geolocation",
  "gyroscope", "hid", "identity-credentials-get", "idle-detection", "keyboard-map", "local-fonts", "magnetometer",
  "microphone", "midi", "otp-credentials", "payment", "picture-in-picture", "publickey-credentials-create",
  "publickey-credentials-get", "screen-wake-lock", "serial", "storage-access", "usb", "web-share", "window-management",
  "xr-spatial-tracking",
] as const; // prettier-ignore
export const ALLOW = DENIED_FEATURES.map((feature) => `${feature} 'none'`).join("; ");

/**
 * The refusal the console can already read in what it shows, so that nobody presses Run to be told no: the
 * deployment, the organisation's setting, and what the version records (the server's own rule,
 * `services/artifact_pages.py`, decides again whatever is said here). `null` when nothing known refuses it.
 */
export function knownRefusal({
  available,
  setting,
  revision,
}: {
  /** `GET /edition`'s `pages.available`; undefined until it is read. */
  available?: boolean;
  /** The organisation's `artifacts.pages`; undefined where the caller does not know it. */
  setting?: "all" | "not_sourced" | "off";
  /** A person's version; absent for a ticket's output, which counts as made from sources. */
  revision?: { restricted?: boolean | null; provenance?: ArtifactProvenance | null };
}): PageRefusal | null {
  if (available === false) return "no_content_origin";
  if (setting === "off") return "pages_off";
  const unlessAll = setting === "not_sourced" ? "sourced" : null;
  if (!revision) return unlessAll;
  const from = revision.provenance;
  const sources = from?.sources ?? [];
  if (revision.restricted || sources.some((source) => source.restricted)) return "restricted";
  if (from?.tainted || sources.some((source) => source.kind === "file")) return "tainted";
  if (!from || from.truncated) return "provenance_unknown";
  return sources.length > 0 ? unlessAll : null;
}
