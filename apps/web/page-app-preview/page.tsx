// SPDX-License-Identifier: Apache-2.0
/**
 * A screen that has its own page (ADR 0391 point 5), in the preview: its blocks, and a line that says so.
 * It stands for `components/apps/app-page.tsx`; showing the page itself is S112-48's.
 */
import { BlockView, type AppPageProps } from "@/components/apps/registry";

/** Screen id → the page's file, as the server says. */
export const pages: Record<string, string> = {};

export function AppPage({ org, app, screen }: AppPageProps) {
  return (
    <>
      <p role="note" className="rounded-md border border-line bg-surface-sunken p-3 text-sm [overflow-wrap:anywhere]">
        Preview: this screen has its own page ({pages[screen.id] ?? "page"}), which is not shown here. These are its
        blocks.
      </p>
      {screen.blocks.map((block) => (
        <BlockView key={block.id} org={org} app={app} screen={screen.id} block={block} />
      ))}
    </>
  );
}
