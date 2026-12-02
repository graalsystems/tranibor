// SPDX-License-Identifier: Apache-2.0
/**
 * What a connector's tool discovery changed, in one sentence, in the rendered locale (ADR 0241).
 */
import { counted } from "./counted";
import type { ConnectorDiscovery } from "./types";

/** What the discovery changed, in one sentence. */
export function discoverySummary(diff: ConnectorDiscovery): string {
  const parts = [
    diff.added?.length
      ? counted(
          diff.added.length,
          "lib.discovery.added.one",
          "lib.discovery.added.many",
        )
      : "",
    diff.changed?.length
      ? counted(
          diff.changed.length,
          "lib.discovery.changed.one",
          "lib.discovery.changed.many",
        )
      : "",
    diff.removed?.length
      ? counted(
          diff.removed.length,
          "lib.discovery.removed.one",
          "lib.discovery.removed.many",
        )
      : "",
  ].filter(Boolean);
  return parts.length
    ? parts.join(", ")
    : counted(
        diff.unchanged ?? 0,
        "lib.discovery.unchanged.one",
        "lib.discovery.unchanged.many",
      );
}
