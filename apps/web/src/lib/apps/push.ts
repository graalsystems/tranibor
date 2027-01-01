// SPDX-License-Identifier: Apache-2.0
/**
 * Notifications of one app (S112-30): a worker of its own, registered with the app's scope, hence a
 * subscription of its own. Turning it off leaves the console's, and another app's, as they were.
 */
import { keyBytes, pushSupport } from "@/lib/push";
import { browserLabel } from "@/lib/user-agent";
import { appApi } from "./api";

export const APP_WORKER = "/app-sw.js";
export const appScope = (org: string, app: string) =>
  `/a/${encodeURIComponent(org)}/${encodeURIComponent(app)}/`;

/** The app's own registration: `getRegistration` may answer the console's, whose scope holds this one. */
async function registrationOf(org: string, app: string) {
  const found = await navigator.serviceWorker.getRegistration(appScope(org, app));
  return found && new URL(found.scope).pathname === appScope(org, app) ? found : null;
}

export type NotifyState =
  | { kind: "none" } // not offered here
  | { kind: "home-screen" }
  | { kind: "denied" }
  | { kind: "off"; key: string }
  | { kind: "on"; key: string; id: string | null };

export async function notifyState(org: string, app: string): Promise<NotifyState> {
  const support = pushSupport();
  if (support === "needs-home-screen") return { kind: "home-screen" };
  if (support !== "supported") return { kind: "none" };
  const { public_key: key, items } = await appApi.pushSubscriptions(org, app);
  if (!key) return { kind: "none" };
  if (Notification.permission === "denied") return { kind: "denied" };
  const worker = await registrationOf(org, app);
  const subscription = await worker?.pushManager.getSubscription();
  if (!subscription || Notification.permission !== "granted") return { kind: "off", key };
  // Posting again confirms the device, and says which of the list it is.
  const device = await post(org, app, subscription);
  return { kind: "on", key, id: device?.id ?? items.find((item) => item.current)?.id ?? null };
}

async function post(org: string, app: string, subscription: PushSubscription) {
  const { endpoint, keys } = subscription.toJSON();
  if (!endpoint || !keys?.p256dh || !keys.auth) throw new Error("the browser gave no usable subscription");
  return appApi.registerPushSubscription(org, app, {
    endpoint,
    keys: { p256dh: keys.p256dh, auth: keys.auth },
    device_name: browserLabel(navigator.userAgent),
  });
}

function active(registration: ServiceWorkerRegistration): Promise<void> {
  const worker = registration.installing ?? registration.waiting;
  if (registration.active || !worker) return Promise.resolve();
  return new Promise((done) =>
    worker.addEventListener("statechange", () => worker.state === "activated" && done()),
  );
}

/** On the person's press: the permission, the worker, the subscription with the app's key, the device. */
export async function turnOn(org: string, app: string, key: string): Promise<void> {
  if ((await Notification.requestPermission()) !== "granted") return;
  const registration = await navigator.serviceWorker.register(APP_WORKER, { scope: appScope(org, app) });
  await active(registration);
  const subscription =
    (await registration.pushManager.getSubscription()) ??
    (await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: keyBytes(key),
    }));
  await post(org, app, subscription);
}

/** Ends this browser's subscription of this app; `id`, when known, also removes the device. */
export async function turnOff(org: string, app: string, id: string | null): Promise<void> {
  const registration = "serviceWorker" in navigator ? await registrationOf(org, app) : null;
  await (await registration?.pushManager.getSubscription())?.unsubscribe();
  if (id) await appApi.deletePushSubscription(org, app, id);
}
