import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { NotificationsCard } from "@/components/account/notifications";
import { api } from "@/lib/api";
import * as push from "@/lib/push";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    IS_MOCK: false,
    api: {
      ...real.api,
      myPushSubscriptions: vi.fn(),
      testPushSubscription: vi.fn().mockResolvedValue(undefined),
      deletePushSubscription: vi.fn().mockResolvedValue(undefined),
    },
  };
});
vi.mock("@/lib/push", () => ({
  pushSupport: vi.fn(() => "supported"),
  enableNotifications: vi.fn().mockResolvedValue({}),
  disableNotifications: vi.fn().mockResolvedValue(undefined),
  confirmThisDevice: vi.fn(),
}));

const device = {
  id: "d1",
  device_name: "Chrome on Android",
  host: "fcm.googleapis.com",
  kinds: [],
  created_at: "2026-12-01T00:00:00Z",
  confirmed_at: "2026-12-05T00:00:00Z",
  last_success_at: null,
  last_failure_at: null,
  last_failure: null,
  current: false,
};

function wrap() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NotificationsCard />
    </QueryClientProvider>,
  );
}

describe("the Notifications card (ADR 0194 §7)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(push.pushSupport).mockReturnValue("supported");
    vi.mocked(api.myPushSubscriptions).mockResolvedValue({ items: [] });
  });

  it("asks nothing on load: the permission and the worker wait for the button", async () => {
    wrap();
    await screen.findByRole("button", { name: "Turn on notifications on this device" });
    expect(push.enableNotifications).not.toHaveBeenCalled();
  });

  it("turns notifications on when the person presses the button", async () => {
    wrap();
    fireEvent.click(await screen.findByRole("button", { name: "Turn on notifications on this device" }));
    await waitFor(() => expect(push.enableNotifications).toHaveBeenCalledTimes(1));
  });

  it("says what a refused permission means", async () => {
    vi.mocked(push.enableNotifications).mockRejectedValueOnce(new Error("permission-denied"));
    wrap();
    fireEvent.click(await screen.findByRole("button", { name: "Turn on notifications on this device" }));
    expect(await screen.findByText(/refused the permission/)).toBeTruthy();
  });

  it("lists the devices by name and push service, with no endpoint, and sends a test", async () => {
    vi.mocked(api.myPushSubscriptions).mockResolvedValue({ items: [device] });
    wrap();
    expect(await screen.findByText("Chrome on Android")).toBeTruthy();
    expect(screen.getByText(/fcm\.googleapis\.com/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Send a test" }));
    await waitFor(() => expect(api.testPushSubscription).toHaveBeenCalledWith("d1"));
  });

  it("on an iPhone in Safari, says to add the page to the Home Screen first and offers no button", async () => {
    vi.mocked(push.pushSupport).mockReturnValue("needs-home-screen");
    wrap();
    expect(await screen.findByText(/Home Screen/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Turn on notifications on this device" })).toBeNull();
  });
});
