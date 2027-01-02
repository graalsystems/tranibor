// SPDX-License-Identifier: Apache-2.0
/**
 * WCAG contrast, ported from `apps/api/src/tranibor_api/theme_color.py` (S112-30): which of white and black
 * is written on a partner's colour. The installation refuses a colour that fails; here the text is chosen.
 */
export type Rgb = readonly [number, number, number];

export function hexToRgb(value: string): Rgb {
  const at = (start: number) => Number.parseInt(value.slice(start, start + 2), 16) / 255;
  return [at(1), at(3), at(5)];
}

const linear = (value: number) => {
  const channel = Math.min(1, Math.max(0, value));
  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
};

export function relativeLuminance([red, green, blue]: Rgb): number {
  return 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);
}

export function contrastRatio(first: Rgb, second: Rgb): number {
  const a = relativeLuminance(first);
  const b = relativeLuminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

/** White or black, whichever reads better on `colour`: one of the two always reaches 4.5. */
export function textOn(colour: string): "#ffffff" | "#000000" {
  const rgb = hexToRgb(colour);
  return contrastRatio(rgb, [1, 1, 1]) >= contrastRatio(rgb, [0, 0, 0]) ? "#ffffff" : "#000000";
}
