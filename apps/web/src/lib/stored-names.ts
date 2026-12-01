// SPDX-License-Identifier: Apache-2.0
/**
 * The names the console keeps in the browser's storage (ADR 0226, round R9c): `tranibor.<name>`. From 0.30.0
 * to 0.31.x the head script moved the keys a browser kept under the former prefix to these names; since 0.32.0
 * nothing reads the former prefix: a browser that has not opened the console since before 0.30.0 starts from
 * the defaults (the theme, the sidebar, the organisation), and its former keys are left untouched.
 */

export const STORAGE_PREFIX = "tranibor.";

/** `tranibor.<name>`: the key the console writes and reads. */
export function storedName(name: string): string {
  return STORAGE_PREFIX + name;
}
