// SPDX-License-Identifier: Apache-2.0
/**
 * The frame a page or a diagram runs in (S95-15, ADR 0301 points 4 to 9): what it is given, when it is created,
 * when it goes, and what is said where it does not open. What the walls stop in a real browser is
 * `e2e-pages/hostile-page.spec.ts`; a DOM of the test holds no wall.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PageFrame } from "@/components/page-frame";
import { api, ApiError } from "@/lib/api";
import { ALLOW, DENIED_FEATURES, knownRefusal, type PageRefusal } from "@/lib/pages";

const session = vi.hoisted(() => ({
  orgs: [] as { slug: string; artifacts_pages?: "all" | "not_sourced" | "off" }[],
  me: null as { memberships: { org: string; project_slug: string | null; role: string }[] } | null,
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs, me: session.me }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, edition: vi.fn() } };
});

const PROVENANCE = { sources: [{ kind: "connector", ref: { connector: "crm" }, label: "crm · list", restricted: false }] };
const ask = vi.fn();
/** Each address is another token, as the server mints them. */
const addresses = () => {
  let n = 0;
  ask.mockImplementation(async () => ({ url: `https://pages.example.net/s/token-${(n += 1)}`, expires_at: "2026-12-14T09:05:00Z" }));
};
const refuses = (code: string | undefined, detail = "the server's sentence") =>
  ask.mockRejectedValue(new ApiError(409, { title: "The page does not run", detail, code } as never));

function view(over: Partial<Parameters<typeof PageFrame>[0]> = {}) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <PageFrame
        type="html"
        name="Sales dashboard"
        by="An assistant wrote this page."
        from={<p>Made from crm</p>}
        org="northwind"
        revision={{ restricted: false, provenance: PROVENANCE as never }}
        pageKey={["a1", 1]}
        ask={ask}
        source={<pre>the source</pre>}
        {...over}
      />
    </QueryClientProvider>,
  );
}
const run = () => fireEvent.click(screen.getByRole("button", { name: "Run the page" }));
const frame = () => screen.findByTitle("Sales dashboard, generated content") as Promise<HTMLIFrameElement>;
/** What the frame ended up holding, as the console can read it across origins: how many frames it has. */
const loaded = (element: HTMLIFrameElement, frames: number) => {
  Object.defineProperty(element, "contentWindow", { configurable: true, value: { length: frames } });
  fireEvent.load(element);
};

beforeEach(() => {
  vi.clearAllMocks();
  addresses();
  session.orgs = [{ slug: "northwind", artifacts_pages: "all" }];
  session.me = null;
  vi.mocked(api.edition).mockResolvedValue({ pages: { available: true } } as never);
});

describe("the frame of a page", () => {
  it("says what the page is and loads nothing before the person runs it", async () => {
    view();
    const before = screen.getByTestId("page-before");
    expect(before).toHaveTextContent("Sales dashboard");
    expect(before).toHaveTextContent("An assistant wrote this page.");
    expect(before).toHaveTextContent("Made from crm");
    expect(before).toHaveTextContent("Its content was generated");
    expect(before).toHaveTextContent("Never type a password in it.");
    await waitFor(() => expect(api.edition).toHaveBeenCalled());
    expect(ask).not.toHaveBeenCalled();
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("gives the frame exactly what the platform's shell needs, and denies it every feature", async () => {
    view();
    run();
    const element = await frame();
    expect(ask).toHaveBeenCalledTimes(1);
    expect(element).toHaveAttribute("src", "https://pages.example.net/s/token-1");
    expect(element.getAttribute("sandbox")).toBe("allow-scripts allow-same-origin");
    expect(element.getAttribute("allow")).toBe(ALLOW);
    expect(element.getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(element.hasAttribute("allowfullscreen")).toBe(false);
  });

  it("frames an inert page without scripts and says above it that they do not run here (ADR 0338 §5)", async () => {
    session.orgs = [{ slug: "northwind", artifacts_pages: "not_sourced" }];
    ask.mockResolvedValueOnce({ url: "https://pages.example.net/s/t1", expires_at: "2026-12-14T09:05:00Z", inert: true });
    const first = view();
    // Made from a source under the default: no refusal is known before Run, the server decides.
    expect(screen.queryByTestId("page-refused")).not.toBeInTheDocument();
    run();
    const element = await frame();
    expect(element.getAttribute("sandbox")).toBe("allow-same-origin");
    expect(screen.getByTestId("page-inert")).toHaveTextContent("Its scripts do not run here");
    expect(screen.getByTestId("page-inert")).toHaveTextContent("An administrator of your organisation can change this.");
    first.unmount();
    // Where the organisation runs it, the same page runs: its frame allows scripts and nothing is said.
    session.orgs = [{ slug: "northwind", artifacts_pages: "all" }];
    view();
    run();
    expect((await frame()).getAttribute("sandbox")).toBe("allow-scripts allow-same-origin");
    expect(screen.queryByTestId("page-inert")).not.toBeInTheDocument();
  });

  it("says a reader's page waits for the owner to open its version, and nothing when it does not", async () => {
    const records = (state: string) => ({ state, collections: [], role: "viewer", writes_shared: false });
    ask.mockResolvedValueOnce({ url: "https://pages.example.net/s/t1", expires_at: "2026-12-14T09:05:00Z", records: records("owner_not_opened") });
    const first = view();
    run();
    await frame();
    expect(screen.getByTestId("page-records-waiting")).toHaveTextContent("The owner has not opened this version yet");
    first.unmount();
    for (const state of ["open", "off", "none"]) {
      ask.mockResolvedValueOnce({ url: `https://pages.example.net/s/${state}`, expires_at: "2026-12-14T09:05:00Z", records: records(state) });
      const other = view();
      run();
      await frame();
      expect(screen.queryByTestId("page-records-waiting")).toBeNull();
      other.unmount();
    }
  });

  it("opens the page in the console's mode, and does not reload it when the mode changes", async () => {
    const root = document.documentElement;
    try {
      root.dataset.mode = "light";
      const { rerender } = view();
      run();
      const element = await frame();
      expect(element).toHaveAttribute("src", "https://pages.example.net/s/token-1?mode=light");
      root.dataset.mode = "dark";
      rerender(<div />);
      view();
      run();
      expect(await frame()).toHaveAttribute("src", "https://pages.example.net/s/token-2?mode=dark");
      root.dataset.mode = "light";
      fireEvent.change(screen.getByRole("slider"), { target: { value: "600" } });
      expect(await frame()).toHaveAttribute("src", "https://pages.example.net/s/token-2?mode=dark");
    } finally {
      delete root.dataset.mode;
    }
  });

  it("denies the features the content host denies, and no fewer", () => {
    const served = readFileSync(join(__dirname, "../../api/src/tranibor_api/content/headers.py"), "utf8");
    const listed = /DENIED_FEATURES = \(([^)]*)\)/.exec(served)?.[1] ?? "";
    expect([...listed.matchAll(/"([a-z-]+)"/g)].map((match) => match[1])).toEqual([...DENIED_FEATURES]);
    expect(ALLOW.split("; ").every((each) => each.endsWith(" 'none'"))).toBe(true);
  });

  it("draws a diagram at once", async () => {
    view({ type: "mermaid", name: "Order flow" });
    expect(await screen.findByTitle("Order flow, generated content")).toBeInTheDocument();
    expect(screen.queryByTestId("page-before")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove the diagram" })).toBeInTheDocument();
  });

  it("draws a report at once, whatever the organisation's setting and what the version was made from (ADR 0309 §3)", async () => {
    session.orgs = [{ slug: "northwind", artifacts_pages: "off" }];
    view({ type: "report", name: "Margins", revision: { restricted: true, provenance: { sources: [], tainted: true } as never } });
    expect(await screen.findByTitle("Margins, generated content")).toBeInTheDocument();
    expect(screen.queryByTestId("page-before")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove the report" })).toBeInTheDocument();
    expect(ask).toHaveBeenCalledTimes(1);
    expect(knownRefusal({ available: false, type: "report" })).toBe("no_content_origin");
  });

  it("removes the frame when it is stopped, and opens the next one with an address and an element of its own", async () => {
    const { unmount } = view();
    run();
    const first = await frame();
    loaded(first, 1);
    expect(first).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Stop the page" }));
    expect(first).not.toBeInTheDocument();
    expect(document.querySelector("iframe")).toBeNull();
    run();
    const second = await frame();
    expect(second).not.toBe(first);
    expect(second).toHaveAttribute("src", "https://pages.example.net/s/token-2");
    unmount();
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("replaces an empty frame by a sentence and the source, and asks for another address to try again", async () => {
    view();
    run();
    loaded(await frame(), 0);
    expect(screen.getByRole("status")).toHaveTextContent("The page did not open, or was closed");
    expect(screen.getByText("the source")).toBeInTheDocument();
    expect(document.querySelector("iframe")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await frame()).toHaveAttribute("src", "https://pages.example.net/s/token-2");
  });

  it("keeps the height the person gives it, and a way past it for the keyboard", async () => {
    view();
    run();
    const element = await frame();
    expect(element.style.height).toBe("520px");
    fireEvent.change(screen.getByLabelText("Height"), { target: { value: "800" } });
    expect(element.style.height).toBe("800px");
    const skip = screen.getByRole("link", { name: "Skip past the page" });
    const past = document.getElementById(skip.getAttribute("href")!.slice(1))!;
    expect(skip.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(element.compareDocumentPosition(past) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(past).toHaveAttribute("tabindex", "-1");
  });
});

/** A page that takes the focus, and the moment the console needs to see it: well under the time of a key. */
const takes = (element: HTMLElement) =>
  act(async () => {
    element.focus();
    await new Promise((done) => setTimeout(done, 5));
  });

describe("where the keyboard is while a page runs", () => {
  const opened = async () => {
    const all = render(
      <QueryClientProvider client={new QueryClient()}>
        <textarea aria-label="Ask" />
        <PageFrame type="html" name="Sales dashboard" by="" org="northwind" revision={{ provenance: PROVENANCE as never }} pageKey={["a1", 1]} ask={ask} source={<pre>the source</pre>} />
      </QueryClientProvider>,
    );
    run();
    return { ...all, element: await frame(), box: screen.getByLabelText("Ask"), cover: screen.getByRole("button", { name: "Use the page" }) };
  };
  const PAUSE = 250;
  const aMoment = () => act(() => new Promise((done) => setTimeout(done, PAUSE)));

  it("gives it back to the box the person types in when the page takes it, and stops the page the third time", async () => {
    const { element, box } = await opened();
    act(() => box.focus());
    for (let time = 1; time < 3; time += 1) {
      await takes(element);
      expect(document.activeElement, `time ${time}`).toBe(box);
      expect(element).toBeInTheDocument();
    }
    await takes(element);
    expect(screen.getByRole("status")).toHaveTextContent("The page kept taking the keyboard from the console, so it was stopped");
    expect(element).not.toBeInTheDocument();
    expect(document.activeElement).toBe(box);
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("gives it back even where no event says that it moved", async () => {
    const { element, box } = await opened();
    act(() => box.focus());
    const hidden = (event: Event) => event.stopImmediatePropagation();
    for (const name of ["blur", "focusout", "focusin"]) window.addEventListener(name, hidden, true);
    await takes(element);
    expect(document.activeElement).toBe(element);
    await aMoment();
    for (const name of ["blur", "focusout", "focusin"]) window.removeEventListener(name, hidden, true);
    expect(document.activeElement).toBe(box);
  });

  it("leaves it nowhere rather than in the page when the person was nowhere", async () => {
    const { element, box } = await opened();
    act(() => box.focus());
    fireEvent.pointerDown(document.body);
    act(() => box.blur());
    await takes(element);
    await aMoment(); // the focus was nowhere: no event says that it moved
    expect(document.activeElement).toBe(document.body);
  });

  it("leaves the page alone when the person only went to another window and came back", async () => {
    const { element, box } = await opened();
    act(() => box.focus());
    const here = vi.spyOn(document, "hasFocus").mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("blur")));
    await aMoment();
    here.mockReturnValue(true);
    act(() => void window.dispatchEvent(new Event("focus")));
    await aMoment();
    await aMoment();
    here.mockRestore();
    expect(element).toBeInTheDocument();
  });

  it("lets the person in by a press on the page, until they are back in the console", async () => {
    const { element, box, cover } = await opened();
    fireEvent.pointerDown(cover);
    fireEvent.click(cover);
    expect(document.activeElement).toBe(element);
    expect(cover.className).toContain("pointer-events-none");
    await aMoment();
    expect(document.activeElement, "as long as they stay").toBe(element);
    act(() => box.focus());
    expect(cover.className).not.toContain("pointer-events-none");
    await takes(element);
    expect(document.activeElement).toBe(box);
  });

  it("lets the person in with the Tab key from what stands just before and just after the page, and from nowhere else", async () => {
    const { element, box, cover } = await opened();
    const stop = screen.getByRole("button", { name: "Stop the page" });
    for (const [from, shiftKey, enters] of [
      [cover, false, true],
      [stop, true, true],
      [cover, true, false],
      [stop, false, false],
    ] as const) {
      act(() => from.focus());
      fireEvent.keyDown(from, { key: "Tab", shiftKey });
      await takes(element);
      expect(document.activeElement === element, `${from.textContent || "cover"} ${shiftKey}`).toBe(enters);
      act(() => box.focus());
    }
    // Two of the four were a page that took it: a third stops it, whatever the other key, there or elsewhere.
    act(() => cover.focus());
    fireEvent.keyDown(cover, { key: "a" });
    await takes(element);
    expect(element).not.toBeInTheDocument();
  });
});

describe("a page that does not run", () => {
  const SENTENCES: Record<PageRefusal, string> = {
    not_a_page: "Only a page, a diagram or a report runs here.",
    no_content_origin: "This deployment has no host to run pages from",
    pages_off: "Your organisation does not run pages",
    restricted: "It was written after restricted content was read",
    tainted: "It was written after a file was read",
    provenance_unknown: "What it was made from is not fully recorded",
    handed_file: "A file was handed to this ticket and may be in any of its outputs",
    sourced: "It was made from sources outside the discussion",
    too_large: "A page over 2 MiB does not run",
    no_browser_session: "Your session can no longer open pages",
    altered: "Its stored content is not what was written",
    too_many: "You opened many pages in a minute",
    invalid_report: "This report cannot be drawn: the server's sentence",
  };

  it.each(Object.entries(SENTENCES))("says why when the server answers %s, with the source and no frame", async (code, sentence) => {
    refuses(code);
    view();
    run();
    expect(await screen.findByRole("status")).toHaveTextContent(sentence);
    expect(screen.getByText("the source")).toBeInTheDocument();
    expect(document.querySelector("iframe")).toBeNull();
  });

  it("words every code of the contract", () => {
    const contract = readFileSync(join(__dirname, "../../../packages/contracts/openapi.yaml"), "utf8");
    const schema = contract.slice(contract.indexOf("\n    ArtifactPageRefused:"));
    const codes = /enum:\s*\[([^\]]*)\]|enum:\n((?:\s+- \w+\n)+)/.exec(schema);
    const listed = [...(codes?.[1] ?? codes?.[2] ?? "").matchAll(/[a-z_]+/g)].map((match) => match[0]);
    expect(listed.sort()).toEqual(Object.keys(SENTENCES).sort());
  });

  it("repeats the server's own sentence for a code it does not know", async () => {
    refuses("something_new", "the page is asleep");
    view();
    run();
    expect(await screen.findByRole("status")).toHaveTextContent("the page is asleep");
  });

  it("says so before anybody presses Run when the console already knows, and asks for no address", async () => {
    session.orgs = [{ slug: "northwind", artifacts_pages: "off" }];
    view({ type: "mermaid" });
    expect(screen.getByRole("status")).toHaveTextContent("Your organisation does not run pages");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    await waitFor(() => expect(api.edition).toHaveBeenCalled());
    expect(ask).not.toHaveBeenCalled();
  });

  it("says that the deployment has no host once the edition answered", async () => {
    vi.mocked(api.edition).mockResolvedValue({ pages: { available: false, reason: "no_content_origin" } } as never);
    view();
    expect(await screen.findByRole("status")).toHaveTextContent("This deployment has no host to run pages from");
  });

  it("reads in the version what the server's rule reads in it", () => {
    const known = (revision: unknown, setting: "all" | "not_sourced" = "all") => knownRefusal({ available: true, setting, revision: revision as never });
    expect(known({ provenance: PROVENANCE })).toBeNull();
    expect(known({ restricted: true, provenance: PROVENANCE })).toBe("restricted");
    expect(known({ provenance: { sources: [{ ...PROVENANCE.sources[0], restricted: true }] } })).toBe("restricted");
    expect(known({ provenance: { ...PROVENANCE, tainted: true } })).toBe("tainted");
    expect(known({ provenance: { sources: [{ kind: "file", ref: {}, label: "a.csv", restricted: false }] } })).toBe("tainted");
    expect(known({ provenance: { ...PROVENANCE, truncated: true } })).toBe("provenance_unknown");
    expect(known({ provenance: null })).toBe("provenance_unknown");
    // A ticket's output records nothing of the kind: the server alone decides.
    expect(known(undefined)).toBeNull();
    // By default only what names no source runs, and a ticket's output counts as made from one.
    expect(known({ provenance: { sources: [] } }, "not_sourced")).toBeNull();
    expect(known({ provenance: PROVENANCE }, "not_sourced")).toBe("sourced");
    expect(known(undefined, "not_sourced")).toBe("sourced");
    // A page refused only for its sources opens inert (ADR 0338 §5): the server says so; a diagram stays its source.
    const page = (revision: unknown, type: "html" | "mermaid") =>
      knownRefusal({ available: true, setting: "not_sourced", revision: revision as never, type });
    expect(page({ provenance: PROVENANCE }, "html")).toBeNull();
    expect(page(undefined, "html")).toBeNull();
    expect(page({ provenance: PROVENANCE }, "mermaid")).toBe("sourced");
    expect(page({ restricted: true, provenance: PROVENANCE }, "html")).toBe("restricted");
    expect(page({ provenance: { ...PROVENANCE, tainted: true } }, "html")).toBe("tainted");
    // Its owner's own file, nothing restricted: the server opens it without its scripts (ADR 0374).
    expect(page({ provenance: { ...PROVENANCE, tainted: true }, own: true }, "html")).toBeNull();
    expect(page({ provenance: { ...PROVENANCE, tainted: true }, own: true, restricted: true }, "html")).toBe("restricted");
    expect(page({ provenance: null }, "html")).toBe("provenance_unknown");
    expect(known({ restricted: true, provenance: PROVENANCE }, "not_sourced")).toBe("restricted");
    expect(known({ provenance: null }, "not_sourced")).toBe("provenance_unknown");
  });

  it("tells an administrator where to change it when their organisation's setting is why, and anybody else who can", () => {
    session.orgs = [{ slug: "northwind", artifacts_pages: "not_sourced" }];
    // A diagram: a page made from sources opens inert instead (ADR 0338 §5).
    const { unmount } = view({ type: "mermaid" });
    expect(screen.getByRole("status")).toHaveTextContent("It was made from sources outside the discussion");
    expect(screen.getByRole("status")).toHaveTextContent("An administrator of your organisation can change this.");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    unmount();
    session.me = { memberships: [{ org: "northwind", project_slug: null, role: "org_admin" }] };
    const administrator = view({ type: "mermaid" });
    expect(screen.getByRole("link", { name: "Choose which pages run" })).toHaveAttribute("href", "/admin/artifacts#running-pages");
    administrator.unmount();
    // Not the setting's doing: no setting is named.
    view({ revision: { restricted: true, provenance: PROVENANCE as never } });
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});

describe("what the console hears from a page", () => {
  /**
   * The embedded assistant speaks with the site that embeds it, whose origin it checks; `live.ts` and `sse.ts` read
   * the platform's own event streams, not a window's messages. The records relay answers one request for a channel,
   * from the page of the frame the console made, then reads only its port (S97-09d, ADR 0314 §4). A service's own
   * card talks through one bridge, from the window of its frame and the content host's origin (ADR 0353). A partner's
   * page of an app has the same single door, under `/a/` (S112-41, `lib/apps/page-relay.ts`). `lib/apps/native.ts`
   * hears no window: it reads the object the phone application puts in the page (S112-54).
   */
  const LISTENS = ["components/ask/interface-card.tsx", "components/embed/embedded-assistant.tsx", "lib/apps/native.ts", "lib/apps/page-relay.ts", "lib/live.ts", "lib/records-relay.ts", "lib/sse.ts"];

  it("is nothing: no other file of the console listens to a message", () => {
    const root = join(__dirname, "../src");
    const listeners = readdirSync(root, { recursive: true, withFileTypes: true })
      .filter((entry) => entry.isFile() && /\.(ts|tsx|js|mjs)$/.test(entry.name))
      .map((entry) => join(entry.parentPath, entry.name))
      .filter((path) => /addEventListener\(\s*["'`]message(error)?["'`]|\bonmessage\b|\bonMessage=/.test(readFileSync(path, "utf8")))
      .map((path) => relative(root, path));
    expect(listeners.sort()).toEqual(LISTENS);
  });
});
