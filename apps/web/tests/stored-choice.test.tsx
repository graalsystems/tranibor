import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useStoredChoice } from "@/lib/stored-choice";

beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("useStoredChoice", () => {
  it("answers the fallback until a choice is made, and follows it when it changes", () => {
    const { result, rerender } = renderHook(({ fallback }) => useStoredChoice("test.a", fallback), {
      initialProps: { fallback: false },
    });
    expect(result.current[0]).toBe(false);
    rerender({ fallback: true });
    expect(result.current[0]).toBe(true);
  });

  it("keeps a choice under tranibor.<name>, and the choice wins over the fallback", () => {
    const { result, rerender } = renderHook(({ fallback }) => useStoredChoice("test.b", fallback), {
      initialProps: { fallback: true },
    });
    act(() => result.current[1](false));
    expect(window.localStorage.getItem("tranibor.test.b")).toBe("0");
    expect(result.current[0]).toBe(false);
    rerender({ fallback: true });
    expect(result.current[0]).toBe(false);
  });

  it("tells every reader of the same name on the page, and no reader of another", () => {
    const one = renderHook(() => useStoredChoice("test.c", false));
    const two = renderHook(() => useStoredChoice("test.c", false));
    const other = renderHook(() => useStoredChoice("test.d", false));
    act(() => one.result.current[1](true));
    expect(two.result.current[0]).toBe(true);
    expect(other.result.current[0]).toBe(false);
  });

  it("follows a choice made in another tab", () => {
    const { result } = renderHook(() => useStoredChoice("test.e", false));
    act(() => {
      window.localStorage.setItem("tranibor.test.e", "1");
      window.dispatchEvent(new StorageEvent("storage", { key: "tranibor.test.e" }));
    });
    expect(result.current[0]).toBe(true);
  });

  it("holds a choice for the page when the browser refuses storage", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });
    const { result } = renderHook(() => useStoredChoice("test.f", false));
    expect(result.current[0]).toBe(false);
    act(() => result.current[1](true));
    expect(result.current[0]).toBe(true);
  });
});
