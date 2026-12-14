// SPDX-License-Identifier: Apache-2.0
/**
 * The frame a page or a diagram runs in (S95-15, ADR 0296 points 4 to 9): what it is given, when it is created,
 * when it goes, and what is said where it does not open. What the walls stop in a real browser is
 * `e2e-pages/hostile-page.spec.ts`; a DOM of the test holds no wall.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PageFrame } from "@/components/page-frame";
import { api, ApiError } from "@/lib/api";
import { ALLOW, DENIED_FEATURES, knownRefusal, type PageRefusal } from "@/lib/pages";

const session = vi.hoisted(() => ({ orgs: [] as { slug: string; artifacts_pages?: "on" | "off" }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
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
  session.orgs = [{ slug: "northwind", artifacts_pages: "on" }];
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

describe("a page that does not run", () => {
  const SENTENCES: Record<PageRefusal, string> = {
    not_a_page: "Only a page or a diagram runs here.",
    no_content_origin: "This deployment has no host to run pages from",
    pages_off: "Your organisation does not run pages",
    restricted: "It was written after restricted content was read",
    tainted: "It was written after a file was read",
    provenance_unknown: "What it was made from is not fully recorded",
    handed_file: "It was handed to the ticket",
    too_large: "A page over 2 MiB does not run",
    no_browser_session: "Your session can no longer open pages",
    altered: "Its stored content is not what was written",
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
    const known = (revision: unknown) => knownRefusal({ available: true, setting: "on", revision: revision as never });
    expect(known({ provenance: PROVENANCE })).toBeNull();
    expect(known({ restricted: true, provenance: PROVENANCE })).toBe("restricted");
    expect(known({ provenance: { sources: [{ ...PROVENANCE.sources[0], restricted: true }] } })).toBe("restricted");
    expect(known({ provenance: { ...PROVENANCE, tainted: true } })).toBe("tainted");
    expect(known({ provenance: { sources: [{ kind: "file", ref: {}, label: "a.csv", restricted: false }] } })).toBe("tainted");
    expect(known({ provenance: { ...PROVENANCE, truncated: true } })).toBe("provenance_unknown");
    expect(known({ provenance: null })).toBe("provenance_unknown");
    // A ticket's output records nothing of the kind: the server alone decides.
    expect(known(undefined)).toBeNull();
  });
});

describe("what the console hears from a page", () => {
  /**
   * The embedded assistant speaks with the site that embeds it, whose origin it checks; the other two read the
   * platform's own event streams, not a window's messages.
   */
  const LISTENS = ["components/embed/embedded-assistant.tsx", "lib/live.ts", "lib/sse.ts"];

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
