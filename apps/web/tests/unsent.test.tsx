// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createRef } from "react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Composer, type ComposerHandle } from "@/components/ask/composer";
import { SessionProvider, useSession } from "@/lib/session";
import { keepUnsent, unsent } from "@/lib/unsent";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/ask/c1" }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const me = { user: { id: "u1", email: "ana@northwind.test", display_name: "Ana" }, memberships: [], platform_admin: false };
  const orgs = { items: [], meta: { has_more: false, next_cursor: null } };
  return { ...real, api: { ...real.api, me: vi.fn().mockResolvedValue(me), orgs: vi.fn().mockResolvedValue(orgs), logout: vi.fn().mockResolvedValue(undefined) } };
});

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const within = (ui: React.ReactNode) => <QueryClientProvider client={client()}>{ui}</QueryClientProvider>;
const box = () => screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message" });

beforeEach(() => window.sessionStorage.clear());

describe("what was typed and not sent (S95-15)", () => {
  it("comes back in its own discussion when the console went elsewhere, and leaves once sent", () => {
    const onSend = vi.fn();
    const first = render(within(<Composer kept="c1" onSend={onSend} />));
    fireEvent.change(box(), { target: { value: "not sent yet" } });
    first.unmount();
    render(within(<Composer kept="c2" onSend={onSend} />)).unmount();
    const other = render(within(<Composer kept="c2" onSend={onSend} />));
    expect(box().value).toBe("");
    other.unmount();

    const back = render(within(<Composer kept="c1" onSend={onSend} />));
    expect(box().value).toBe("not sent yet");
    fireEvent.keyDown(box(), { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("not sent yet");
    back.unmount();
    render(within(<Composer kept="c1" onSend={onSend} />));
    expect(box().value).toBe("");
  });

  it("stays cleared when the person cleared it, and is not replaced by a message given back", () => {
    keepUnsent("c1", "kept");
    const ref = createRef<ComposerHandle>();
    render(within(<Composer ref={ref} kept="c1" onSend={vi.fn()} />));
    act(() => ref.current!.giveBack("refused"));
    expect(box().value).toBe("kept");
    fireEvent.change(box(), { target: { value: "" } });
    expect(box().value).toBe("");
    expect(window.sessionStorage).toHaveLength(0);
  });

  it("hydrates over the server's empty box: the text is there and can be sent", async () => {
    const place = document.body.appendChild(document.createElement("div"));
    const said = vi.spyOn(console, "error").mockImplementation(() => {});
    const ui = within(<Composer kept="c1" onSend={vi.fn()} />);
    place.innerHTML = renderToString(ui); // the server has no storage
    keepUnsent("c1", "kept");
    const root = await act(async () => hydrateRoot(place, ui));
    expect(box().value).toBe("kept");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
    expect(said.mock.calls.flat().join(" ")).not.toMatch(/hydrat/i);
    said.mockRestore();
    act(() => root.unmount());
    place.remove();
  });

  it("keeps what was typed in the server's box before the console ran (S63-181)", async () => {
    const place = document.body.appendChild(document.createElement("div"));
    const ui = within(<Composer kept="c1" onSend={vi.fn()} />);
    place.innerHTML = renderToString(ui);
    keepUnsent("c1", "an older draft");
    place.querySelector("textarea")!.value = "typed early";
    const root = await act(async () => hydrateRoot(place, ui));
    expect(box().value).toBe("typed early");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
    expect(unsent("c1")).toBe("typed early");
    act(() => root.unmount());
    place.remove();
  });

  it("is forgotten at sign-out", async () => {
    keepUnsent("c1", "kept");
    window.sessionStorage.setItem("another", "thing");
    const SignOut = () => {
      const { deconnecter } = useSession();
      return <button onClick={() => void deconnecter()}>out</button>;
    };
    render(within(<SessionProvider><SignOut /></SessionProvider>));
    fireEvent.click(await screen.findByText("out"));
    await waitFor(() => expect(unsent("c1")).toBe(""));
    expect(window.sessionStorage.getItem("another")).toBe("thing");
  });
});
