import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import NewConnectorPage from "@/app/connectors/installed/new/page";
import { InstalledConnectorView } from "@/components/connectors/installed-connector";
import { ApiError } from "@/lib/api";
import type { OrgConnector } from "@/lib/types";

/**
 * The installed connectors are a table whose rows open each connector's own page (OR-1204-22): what the
 * former page of cards showed of one connector (its settings, secrets, tools and their policies) is on
 * that page, and declaring one has a page of its own. These helpers render them as a test needs.
 */

/** `api.orgConnector` answered from the rows a test's `orgConnectors` mock lists. */
export function oneFrom(
  list: (org: string) => Promise<{ items: OrgConnector[] }> | { items: OrgConnector[] } | undefined,
) {
  return async (org: string, name: string): Promise<OrgConnector> => {
    const page = await list(org);
    const found = page?.items.find((connector) => connector.name === name);
    if (!found) throw new ApiError(404, { title: "Not found", detail: `no connector ${name}` });
    return found;
  };
}

function wrap(ui: ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {ui}
    </QueryClientProvider>,
  );
}

/** One installed connector's page. */
export function showConnector(
  name: string,
  props: { org?: string; discovery?: string | null; openSettings?: boolean } = {},
) {
  return wrap(<InstalledConnectorView org={props.org ?? "acme"} name={name} {...props} />);
}

/** The page that declares a connector. */
export function showNewConnector() {
  return wrap(<NewConnectorPage />);
}
