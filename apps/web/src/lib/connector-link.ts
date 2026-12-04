// SPDX-License-Identifier: Apache-2.0

/**
 * Where a person reads one connector (owner review of 2026-10-28: "every source that uses a connector
 * says which, with a link"). An organisation connector has its own page under Connectors → Installed
 * (OR-1204-22); a project connector is a card of the project's Connections settings.
 */
export function orgConnectorHref(name: string): string {
  return `/connectors/installed/${encodeURIComponent(name)}`;
}

export function projectConnectionsHref(slug: string): string {
  return `/p/${encodeURIComponent(slug)}/settings/connections`;
}
