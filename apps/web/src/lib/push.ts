// SPDX-License-Identifier: Apache-2.0
// Web Push from this browser (S89-45, ADR 0194 §1, §7): what the browser can do, and the gestures that register it.

import { api } from "@/lib/api";

/** What this browser can do for notifications. iOS delivers Web Push only to a web app on the Home Screen. */
export type PushSupport = "supported" | "needs-home-screen" | "unsupported";

export const SERVICE_WORKER = "/sw.js";

export function pushSupport(): PushSupport {
  if (typeof window === "undefined" || !("serviceWorker" in navigator) || !("Notification" in window)) {
    return "unsupported";
  }
  if ("PushManager" in window) return "supported";
  return /iPad|iPhone|iPod/.test(navigator.userAgent) ? "needs-home-screen" : "unsupported";
}

/** The `applicationServerKey` a subscription takes: the key route's base64url, as octets. */
export function keyBytes(key: string): Uint8Array<ArrayBuffer> {
  const padded = key + "=".repeat((4 - (key.length % 4)) % 4);
  const raw = atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

async function registration(): Promise<ServiceWorkerRegistration> {
  await navigator.serviceWorker.register(SERVICE_WORKER, { scope: "/" });
  return navigator.serviceWorker.ready;
}

/** Posts this browser's subscription: creates the device, or confirms it (the console posts again at every load). */
async function post(subscription: PushSubscription, deviceName: string) {
  const json = subscription.toJSON();
  const keys = json.keys;
  if (!json.endpoint || !keys?.p256dh || !keys.auth) throw new Error("the browser gave no usable subscription");
  return api.registerPushSubscription({
    endpoint: json.endpoint,
    keys: { p256dh: keys.p256dh, auth: keys.auth },
    device_name: deviceName,
  });
}

/**
 * The person asked for notifications: the permission is requested here, on their gesture, never on load. Then the
 * worker is registered (scope `/`), the browser subscribes with the installation's key, and the device is posted.
 */
export async function enableNotifications(deviceName: string) {
  if ((await Notification.requestPermission()) !== "granted") throw new Error("permission-denied");
  const worker = await registration();
  const { key } = await api.vapidPublicKey();
  const existing = await worker.pushManager.getSubscription();
  const subscription =
    existing ?? (await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) }));
  return post(subscription, deviceName);
}

/** At every load, when the person already allowed it and this browser holds a subscription: confirm it. */
export async function confirmThisDevice(deviceName: string): Promise<void> {
  if (pushSupport() !== "supported" || Notification.permission !== "granted") return;
  const found = await navigator.serviceWorker.getRegistration(SERVICE_WORKER);
  const subscription = await found?.pushManager.getSubscription();
  if (subscription) await post(subscription, deviceName);
}

/** Ends this browser's subscription with the push service, then the device on the installation. */
export async function disableNotifications(id: string): Promise<void> {
  const found = await navigator.serviceWorker.getRegistration(SERVICE_WORKER);
  await (await found?.pushManager.getSubscription())?.unsubscribe();
  await api.deletePushSubscription(id);
}
