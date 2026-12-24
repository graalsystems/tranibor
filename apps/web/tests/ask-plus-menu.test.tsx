// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ComposerAssist } from "@/components/ask/assist/composer-assist";
import { Composer } from "@/components/ask/composer";

// One + menu for files, an object, the sources and research (S63-173, ADR 0361).

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind" }) }));
const mocks = vi.hoisted(() => ({ conversationSources: vi.fn() }));
vi.mock("@/lib/assistants-api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/assistants-api")>();
  return { ...real, assistantsApi: { ...real.assistantsApi, ...mocks } };
});

const jira = { connector: "jira", title: "Jira", identity: "user_consent", state: "reconnect", connect_url: "/x", tools: 9 };

function show(props: Partial<Parameters<typeof Composer>[0]> = {}) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Composer onSend={vi.fn()} files={{ conversation: "c1", ticket: null }} {...props} />
    </QueryClientProvider>,
  );
}

const plus = () => screen.getByTestId("plus-menu");
const entries = () => Array.from(screen.getByRole("menu").querySelectorAll("button"));
const names = () => entries().map((e) => document.getElementById(e.getAttribute("aria-labelledby")!)!.textContent);

beforeEach(() => mocks.conversationSources.mockResolvedValue({ items: [jira] }));

describe("the + menu", () => {
  it("is the one button of the box's row, and lists files, an object, sources and research", async () => {
    show({ sources: { conversation: "c1" }, assist: ComposerAssist, research: { on: false, onChange: vi.fn() } });
    expect(screen.queryByRole("switch")).toBeNull();
    await waitFor(() => expect(plus()).toHaveAccessibleName("Add, 1 to connect"));
    expect(screen.getByTestId("sources-warning")).toBeInTheDocument();
    const buttons = Array.from(screen.getByTestId("composer-tools").querySelectorAll("button"));
    expect(buttons).toEqual([plus()]);
    fireEvent.click(plus());
    expect(names()).toEqual(["Add files", "Mention an object", "Sources 1, usable by Ask, 1 to connect", "Research"]);
    expect(screen.getByRole("menuitemcheckbox", { name: "Research" })).toHaveAttribute("aria-checked", "false");
  });

  it("is walked with the arrows, and Escape gives the focus back to the button", async () => {
    show({ assist: ComposerAssist, research: { on: false, onChange: vi.fn() } });
    fireEvent.click(plus());
    await waitFor(() => expect(entries()[0]).toHaveFocus());
    fireEvent.keyDown(entries()[0]!, { key: "ArrowDown" });
    expect(entries()[1]).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(entries()[2]).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
    expect(entries()[0]).toHaveFocus();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(plus()).toHaveFocus();
  });

  it("asks to name an object only when the page can, after the menu closed", async () => {
    const { unmount } = show();
    fireEvent.click(plus());
    expect(screen.queryByRole("menuitem", { name: "Mention an object" })).toBeNull();
    unmount();

    show({ assist: ComposerAssist });
    fireEvent.click(plus());
    fireEvent.click(screen.getByRole("menuitem", { name: "Mention an object" }));
    expect(screen.queryByRole("menu")).toBeNull();
    await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue("@"));
    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it("says in the box that Research is on, and takes it off there", () => {
    const onChange = vi.fn();
    const { unmount } = show({ research: { on: false, onChange } });
    expect(screen.queryByRole("button", { name: "Remove Research" })).toBeNull();
    fireEvent.click(plus());
    fireEvent.click(screen.getByRole("menuitemcheckbox", { name: "Research" }));
    expect(onChange).toHaveBeenCalledExactlyOnceWith(true);
    unmount();

    show({ research: { on: true, onChange } });
    const chip = screen.getByRole("button", { name: "Remove Research" });
    expect(chip).toHaveTextContent("Research");
    fireEvent.click(chip);
    expect(onChange).toHaveBeenLastCalledWith(false);
    expect(screen.getByLabelText("Message")).toHaveFocus();
  });

  it("keeps the sources closed while an answer is written, and is absent with nothing to add", async () => {
    const { unmount } = show({ sources: { conversation: "c1", disabled: true } });
    await waitFor(() => expect(screen.getByTestId("sources-warning")).toBeInTheDocument());
    fireEvent.click(plus());
    const sources = screen.getByRole("menuitem", { name: /^Sources/ });
    expect(sources).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(sources);
    expect(screen.queryByTestId("sources-list")).toBeNull();
    unmount();

    show({ files: undefined });
    expect(screen.queryByTestId("plus-menu")).toBeNull();
  });
});
