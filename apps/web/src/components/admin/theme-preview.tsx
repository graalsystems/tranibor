// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import type { CSSProperties } from "react";
import { Badge, Card, Empty, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { AdminPreview } from "@/lib/types";

/**
 * The `preview` block of a section (S91-31b): a small mock of the console's shell, drawn in light and in
 * dark from the token set and the radii an extension sends, so an administrator sees what a theme looks
 * like before switching to it. The mock is drawn from DATA with inline styles: no class of the page is
 * involved, so it never takes the look of the theme the console currently wears. Colours must be
 * `#rrggbb` or `oklch(L C H)` (the design system's two forms) and radii whole numbers in range, as for
 * the served theme (`served-theme.ts`); anything else is ignored, so a preview can put nothing but a colour, a number or a name into the page.
 */
type Radii = { control?: number; surface?: number; pill?: number };
type Item = {
  key: string;
  label: string;
  active?: boolean;
  product_name?: string;
  radius?: Radii;
  tokens?: { light?: Record<string, string>; dark?: Record<string, string> };
};

/** The schema's two colour forms: `#rrggbb` and `oklch(L C H)`, no alpha, no `var()`. */
const COLOUR = /^(?:#[0-9a-fA-F]{6}|oklch\((0(\.\d{1,4})?|1(\.0{1,4})?) (0(\.\d{1,4})?) ((360|3[0-5]\d|[12]?\d?\d)(\.\d{1,3})?)\))$/;

function px(value: unknown, fallback: number, max: number): number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= max
    ? value
    : fallback;
}

/** A role's colour, or the page's own when the item does not carry it. */
function colour(tokens: Record<string, string> | undefined, role: string): string {
  const value = tokens?.[role];
  return typeof value === "string" && COLOUR.test(value) ? value : `var(--g-${role})`;
}

function Mock({
  item,
  mode,
  sample,
}: {
  item: Item;
  mode: "light" | "dark";
  sample: { cards: string; run: string; rows: string[] };
}) {
  const tokens = item.tokens?.[mode];
  const c = (role: string) => colour(tokens, role);
  const surface = px(item.radius?.surface, 8, 12);
  // The shell's own derivation (the compat layer's): today's look, 14, 9 and 7 px, is the ceiling.
  const panel = Math.min(14, (surface * 7) / 3);
  const row = Math.min(9, (surface * 3) / 2);
  const tile = Math.min(7, (surface * 7) / 6);
  const control = px(item.radius?.control, 6, 8);
  const name = (item.product_name ?? "").slice(0, 40);
  const box: CSSProperties = { background: c("background"), color: c("foreground"), borderColor: c("border") };
  return (
    <div
      aria-hidden="true"
      data-testid={`theme-preview-${item.key}-${mode}`}
      className="grid grid-cols-[5.5rem_1fr] gap-2 border p-2 text-[11px] leading-4"
      style={{ ...box, borderRadius: surface }}
    >
      <div
        data-sidebar-preview
        className="min-w-0 space-y-1 border p-1.5"
        style={{ background: c("sidebar"), borderColor: c("border"), borderRadius: panel }}
      >
        <div className="truncate font-semibold" title={name}>
          {name}
        </div>
        {sample.rows.map((text, index) => (
          <div
            key={text}
            className="flex min-w-0 items-center gap-1 px-1 py-0.5"
            style={{
              borderRadius: row,
              background: index === 0 ? c("surface-1") : "transparent",
              color: index === 0 ? c("foreground") : c("muted-foreground"),
            }}
          >
            <span
              className="inline-block h-3 w-3 shrink-0"
              style={{ borderRadius: tile, background: index === 0 ? c("primary") : c("primary-subtle") }}
            />
            <span className="truncate">{text}</span>
          </div>
        ))}
      </div>
      <div
        className="min-w-0 space-y-1.5 border p-2"
        style={{ background: c("surface-1"), borderColor: c("border"), borderRadius: surface }}
      >
        <div className="font-semibold">{sample.cards}</div>
        <div style={{ color: c("muted-foreground") }}>{sample.rows[1]}</div>
        <span
          className="inline-block px-2 py-0.5 font-medium"
          style={{ background: c("primary"), color: c("primary-foreground"), borderRadius: control }}
        >
          {sample.run}
        </span>
      </div>
    </div>
  );
}

export function BlocApercu({ bloc, org }: { bloc: AdminPreview; org: string }) {
  const { t } = useMessages();
  const path = bloc.list.replaceAll("{org}", encodeURIComponent(org));
  const items = useQuery({
    queryKey: ["admin-preview", org, bloc.list],
    queryFn: async () => {
      const response = await api.sectionCall<unknown>("GET", path);
      return (
        Array.isArray(response) ? response : ((response as { items?: unknown[] })?.items ?? [])
      ) as Item[];
    },
  });
  const sample = {
    cards: t("admin.themePreview.card"),
    run: t("admin.themePreview.button"),
    rows: [t("admin.themePreview.rowOne"), t("admin.themePreview.rowTwo"), t("admin.themePreview.rowThree")],
  };
  return (
    <Card title={bloc.title}>
      {bloc.description && <p className="mb-3 text-sm text-ink-muted">{bloc.description}</p>}
      {items.error && <ErrorNote>{String(items.error)}</ErrorNote>}
      {items.data && items.data.length === 0 && <Empty>{t("admin.sectionBlocks.nothingYet")}</Empty>}
      <ul className="grid gap-4 lg:grid-cols-2">
        {(items.data ?? []).map((item) => (
          <li key={item.key} data-testid={`theme-preview-${item.key}`} className="min-w-0 space-y-2">
            <h3 className="flex items-center gap-2 text-sm font-medium">
              {String(item.label).slice(0, 60)}
              <Badge tone={item.active ? "ok" : "neutral"}>
                {item.active ? t("admin.themePreview.inUse") : t("admin.themePreview.notInUse")}
              </Badge>
            </h3>
            <div className="grid gap-2 sm:grid-cols-2">
              {(["light", "dark"] as const).map((mode) => (
                <figure key={mode} className="min-w-0 space-y-1">
                  <Mock item={item} mode={mode} sample={sample} />
                  <figcaption className="text-xs text-ink-muted">
                    {mode === "light" ? t("admin.themePreview.light") : t("admin.themePreview.dark")}
                  </figcaption>
                </figure>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
