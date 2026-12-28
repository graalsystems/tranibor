// SPDX-License-Identifier: Apache-2.0
"use client";

/** A customer's colour and logo, with an example drawn as they are typed. The server checks the contrast. */
import { useState } from "react";
import type { AppInstall } from "@tranibor/contracts/api";
import { Button, ErrorNote, Input } from "@/components/ui";
import { useMessages } from "@/lib/i18n";

export type Look = NonNullable<AppInstall["look"]>;
const LOGO_BYTES = 64 * 1024;
const START = "#1d4ed8";

/** Black or white, whichever reads better on the colour (WCAG relative luminance). */
export function inkOn(colour: string): "#000000" | "#ffffff" {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const c = parseInt(colour.slice(at, at + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? "#000000" : "#ffffff";
}

export function LookFields({ customer, value, onChange }: { customer: string; value: Look; onChange: (value: Look) => void }) {
  const { t } = useMessages();
  const [refused, setRefused] = useState(false);

  function read(file: File | undefined) {
    if (!file) return;
    const ok = ["image/png", "image/svg+xml"].includes(file.type) && file.size <= LOGO_BYTES;
    setRefused(!ok);
    if (!ok) return;
    const reader = new FileReader();
    reader.onload = () => onChange({ ...value, logo: String(reader.result) });
    reader.readAsDataURL(file);
  }

  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{t("appsAdmin.look.title")}</legend>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={Boolean(value.colour)}
          onChange={(event) => onChange({ ...value, colour: event.target.checked ? START : null })}
        />
        {t("appsAdmin.look.useColour")}
      </label>
      {value.colour && (
        <label className="flex items-center gap-2">
          {t("appsAdmin.look.colour")}
          <input type="color" value={value.colour} onChange={(event) => onChange({ ...value, colour: event.target.value })} />
        </label>
      )}
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">{t("appsAdmin.look.logo")}</span>
        <Input type="file" accept="image/png,image/svg+xml" onChange={(event) => read(event.target.files?.[0])} />
      </label>
      {value.logo && (
        <Button size="sm" onClick={() => onChange({ ...value, logo: null })}>
          {t("appsAdmin.look.noLogo")}
        </Button>
      )}
      {refused && <ErrorNote>{t("appsAdmin.look.logoRefused")}</ErrorNote>}
      <div className="max-w-xs space-y-2 rounded-md border border-line p-3" data-testid="apps-look-example">
        <span className="text-xs text-ink-muted">{t("appsAdmin.look.example")}</span>
        <div className="flex items-center gap-2">
          {/* Only a data address is drawn: a logo never makes the console fetch from elsewhere. */}
          {value.logo?.startsWith("data:image/") && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={value.logo} alt="" className="size-8 object-contain" />
          )}
          <strong className="min-w-0 [overflow-wrap:anywhere]" data-verbatim>
            {customer}
          </strong>
        </div>
        <span
          className="inline-block rounded-md border border-line px-4 py-2 text-sm font-medium"
          style={value.colour ? { background: value.colour, color: inkOn(value.colour) } : undefined}
        >
          {t("appsAdmin.look.button")}
        </span>
      </div>
    </fieldset>
  );
}
