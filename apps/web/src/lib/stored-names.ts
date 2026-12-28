// SPDX-License-Identifier: Apache-2.0
/**
 * The names the console keeps in the browser's storage (ADR 0226, round R9c): `tranibor.<name>`. From 0.30.0
 * to 0.33.x the head script moved the keys a browser kept under the former prefix to these names; since 0.34.0
 * nothing reads the former prefix: a browser that has not opened the console since before 0.30.0 starts from
 * the defaults (the theme, the sidebar, the organisation), and its former keys are left untouched.
 */

export const STORAGE_PREFIX = "tranibor.";

/** `tranibor.<name>`: the key the console writes and reads. */
export function storedName(name: string): string {
  return STORAGE_PREFIX + name;
}

/**
 * The prefix of everything one app keeps in this browser: what a sign out of the app clears, without knowing
 * who wrote it (S112-12). The two slugs are encoded, so that no app's prefix starts another's.
 */
export function appStoredPrefix(org: string, app: string): string {
  return storedName(`app:${encodeURIComponent(org)}/${encodeURIComponent(app)}/`);
}

/** `tranibor.app:<org>/<app>/<name>`: what an app keeps in the browser, such as a draft. */
export function appStoredName(org: string, app: string, name: string): string {
  return appStoredPrefix(org, app) + name;
}
