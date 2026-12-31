// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import { bytes, cpuCores, formatBytes, formatCores, formatQuota, formatQuotaUse, quotaKind, quotaNumber } from "@/lib/quantity";

describe("Kubernetes quantities said as a person reads them", () => {
  it("reads CPU in cores, whatever the suffix", () => {
    expect(cpuCores("2514m")).toBeCloseTo(2.514);
    expect(cpuCores("32")).toBe(32);
    expect(cpuCores("1234567n")).toBeCloseTo(0.001234567);
    expect(cpuCores("250u")).toBeCloseTo(0.00025);
    expect(cpuCores("a lot")).toBeNull();
    expect(cpuCores(undefined)).toBeNull();
  });

  it("reads memory and storage in bytes, binary and decimal", () => {
    expect(bytes("2600652Ki")).toBe(2600652 * 1024);
    expect(bytes("40Gi")).toBe(40 * 2 ** 30);
    expect(bytes("1G")).toBe(1e9);
    expect(bytes("512")).toBe(512);
    expect(bytes("lots")).toBeNull();
  });

  it("says cores with one decimal above one, two below", () => {
    expect(formatCores(2.514)).toBe("2.5 cores");
    expect(formatCores(0.1)).toBe("0.1 core");
    expect(formatCores(1)).toBe("1 core");
    expect(formatCores(null)).toBe("—");
  });

  it("says bytes in the largest binary unit", () => {
    expect(formatBytes(2600652 * 1024)).toBe("2.5 Gi");
    expect(formatBytes(1280 * 2 ** 20)).toBe("1.3 Gi");
    expect(formatBytes(256 * 2 ** 20)).toBe("256 Mi");
    expect(formatBytes(350 * 2 ** 30)).toBe("350 Gi");
    expect(formatBytes(0)).toBe("0 B");
  });

  it("knows what a quota's resource measures", () => {
    expect(quotaKind("limits.cpu")).toBe("cpu");
    expect(quotaKind("requests.memory")).toBe("bytes");
    expect(quotaKind("csi-rbd-sc.storageclass.storage.k8s.io/requests.storage")).toBe("bytes");
    expect(quotaKind("csi-rbd-sc.storageclass.storage.k8s.io/persistentvolumeclaims")).toBe("count");
    expect(quotaNumber("limits.cpu", "26900m")).toBeCloseTo(26.9);
    expect(quotaNumber("persistentvolumeclaims", "6")).toBe(6);
    expect(formatQuota("requests.memory", quotaNumber("requests.memory", "12352Mi"))).toBe("12 Gi");
    expect(formatQuota("persistentvolumeclaims", 6)).toBe("6");
  });

  it("says the unit of cores once, and both units of bytes", () => {
    expect(formatQuotaUse("requests.cpu", 7.7, 40)).toEqual({ used: "7.7", hard: "40 cores" });
    expect(formatQuotaUse("requests.memory", 512 * 2 ** 20, 56 * 2 ** 30)).toEqual({ used: "512 Mi", hard: "56 Gi" });
  });
});
