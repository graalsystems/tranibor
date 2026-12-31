// SPDX-License-Identifier: Apache-2.0
/**
 * Kubernetes quantities ("2514m", "2600652Ki", "40Gi", "6") read as numbers and said as a person reads
 * them: cores, bytes in Gi or Mi, counts. The console shows what the cluster reported, rounded; a value
 * it cannot read is shown as it came.
 */
import { intlLocale } from "./format";

const CPU_SUFFIXES: Record<string, number> = { n: 1e-9, u: 1e-6, m: 1e-3 };
const BYTE_SUFFIXES: Record<string, number> = {
  Ki: 2 ** 10,
  Mi: 2 ** 20,
  Gi: 2 ** 30,
  Ti: 2 ** 40,
  Pi: 2 ** 50,
  k: 1e3,
  K: 1e3,
  M: 1e6,
  G: 1e9,
  T: 1e12,
  P: 1e15,
};

/** A number of cores from a CPU quantity; null when it is not one. */
export function cpuCores(value: string | null | undefined): number | null {
  if (!value) return null;
  const match = /^([0-9.]+(?:e[0-9]+)?)([num]?)$/.exec(value.trim());
  if (!match) return null;
  return Number(match[1]) * (match[2] ? (CPU_SUFFIXES[match[2]] ?? 1) : 1);
}

/** A number of bytes from a memory or storage quantity; null when it is not one. */
export function bytes(value: string | null | undefined): number | null {
  if (!value) return null;
  const match = /^([0-9.]+(?:e[0-9]+)?)(Ki|Mi|Gi|Ti|Pi|k|K|M|G|T|P)?$/.exec(value.trim());
  if (!match) return null;
  return Number(match[1]) * (match[2] ? (BYTE_SUFFIXES[match[2]] ?? 1) : 1);
}

function decimal(value: number, digits: number): string {
  return new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: digits }).format(value);
}

/** "2.5 cores", "0.1 core": two decimals under one core, one above. */
export function formatCores(cores: number | null): string {
  if (cores === null) return "—";
  const text = decimal(cores, cores < 1 ? 2 : 1);
  const plural = cores > 1 || cores === 0;
  if (intlLocale() === "fr-FR") return `${text} ${plural ? "cœurs" : "cœur"}`; // lang: fr-ok
  return `${text} ${plural ? "cores" : "core"}`;
}

/** "2.5 Gi", "256 Mi", "512 Ki": the largest binary unit that keeps a figure of at least one. */
export function formatBytes(value: number | null): string {
  if (value === null) return "—";
  for (const [unit, size] of [
    ["Ti", 2 ** 40],
    ["Gi", 2 ** 30],
    ["Mi", 2 ** 20],
    ["Ki", 2 ** 10],
  ] as const) {
    if (value >= size) return `${decimal(value / size, value / size < 10 ? 1 : 0)} ${unit}`;
  }
  return `${decimal(value, 0)} B`;
}

/** What a quota's resource measures: cores, bytes, or a count of objects. */
export type QuotaKind = "cpu" | "bytes" | "count";

export function quotaKind(resource: string): QuotaKind {
  if (resource.endsWith("cpu")) return "cpu";
  if (/(memory|storage|ephemeral-storage)$/.test(resource)) return "bytes";
  return "count";
}

/** A quota quantity as a number in its kind's unit (cores, bytes, objects); null when unreadable. */
export function quotaNumber(resource: string, value: string | null | undefined): number | null {
  const kind = quotaKind(resource);
  if (kind === "cpu") return cpuCores(value);
  if (kind === "bytes") return bytes(value);
  if (!value) return null;
  const count = Number(value);
  return Number.isFinite(count) ? count : null;
}

/** A quota quantity said in its kind's unit. */
export function formatQuota(resource: string, value: number | null): string {
  const kind = quotaKind(resource);
  if (kind === "cpu") return formatCores(value);
  if (kind === "bytes") return formatBytes(value);
  return value === null ? "—" : decimal(value, 0);
}

/** What is used of what is allowed, the unit said once for cores: "7.7" of "40 cores", "17 Gi" of "56 Gi". */
export function formatQuotaUse(resource: string, used: number, hard: number): { used: string; hard: string } {
  const said = formatQuota(resource, hard);
  if (quotaKind(resource) === "cpu") return { used: decimal(used, used < 1 ? 2 : 1), hard: said };
  return { used: formatQuota(resource, used), hard: said };
}
