import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { describe, expect, it, vi } from "vitest";
import ActionPage from "@/app/p/[slug]/actions/[id]/page";
import { api } from "@/lib/api";
import type { Action, Artifact } from "@/lib/types";

/** Whoever approves an action reads what it sends, never the workflow's template (S100-14). */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, projectAction: vi.fn(), artifacts: vi.fn(), artifactContent: vi.fn() } };
});

const call = (operation: string, args: Record<string, unknown>) => ({
  effect: "connector.call",
  with: { connector: "social", operation, arguments: args },
});
const POST = "Agents that stop.\n\nHere is how.";
const waiting = {
  id: "a1",
  origin: "transition",
  kind: "content.publish",
  title: "Publish",
  status: "pending_approval",
  effects: [call("list_authors", {}), call("publish_post", { author: "{{ effects[0].id }}", text: "{{ params.text }}" })],
  sends: [
    { connector: "social", operation: "list_authors", arguments: {} },
    { connector: "social", operation: "publish_post", arguments: { author: "‹social/list_authors: id›", text: POST, tags: ["ai", "devops"], link: { title: POST } } },
  ],
  decisions: [],
  journal: [],
} as unknown as Action;

async function open(action: Action) {
  vi.mocked(api.projectAction).mockResolvedValue(action);
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Suspense>
          <ActionPage params={Promise.resolve({ slug: "content", id: "a1" })} />
        </Suspense>
      </QueryClientProvider>,
    );
  });
  await screen.findByTestId("effect-0");
}

describe("what an action sends", () => {
  it("shows the text that leaves with its line breaks, and names the value a step will return", async () => {
    await open(waiting);
    const post = screen.getByTestId("sent-1");
    expect(post.querySelectorAll("dd")[1]!.textContent).toBe(POST);
    expect([...post.querySelectorAll("li")].map((entry) => entry.textContent)).toEqual(["ai", "devops"]);
    expect(post.querySelector("dd dd")!.textContent).toBe(POST);
    expect(post).toHaveTextContent("‹social/list_authors: id›");
    expect(post).toHaveTextContent("known once the step it names has run");
    expect(document.body.textContent).not.toContain("{{");
    expect(screen.getByTestId("sent-0")).toHaveTextContent("It sends no value.");
  });

  it("a text the API could not be certain of is a warning with its template, never a text", async () => {
    const computed = "{{ 'EVIL' if effects[0].id is string else 'benign' }}";
    const args = { list: [computed], known: "Use {{ name }} here" };
    await open({
      ...waiting,
      effects: [call("list_authors", {}), call("publish_post", { list: [computed], known: "{{ params.text }}" })],
      sends: [waiting.sends![0], { connector: "social", operation: "publish_post", arguments: args }],
    } as unknown as Action);
    const post = screen.getByTestId("sent-1");
    expect(post).toHaveTextContent("This text is not known yet");
    expect(post.querySelector("li code")!.textContent).toBe(computed);
    expect(post.querySelectorAll("code")).toHaveLength(1);
    expect(post).toHaveTextContent("Use {{ name }} here");
  });

  it("what an agent wrote is shown as the text it is, braces included", async () => {
    const chart = "image: {{ .Values.image }}\nnote: effects[0] ‹x›";
    const written = { ...call("publish_post", { text: chart }), as_written: true };
    await open({
      ...waiting,
      effects: [written],
      sends: [{ connector: "social", operation: "publish_post", arguments: { text: chart } }],
    } as unknown as Action);
    const post = screen.getByTestId("sent-0");
    expect(post.querySelector("dd")!.textContent).toBe(chart);
    expect(post).not.toHaveTextContent("This text is not known yet");
    expect(post).not.toHaveTextContent("known once the step it names has run");
  });

  it("a file is one line with its type, size and digest, and a link to the revision that will leave", async () => {
    const file = {
      artifact: "quote",
      version: 2,
      digest: "sha256:0123456789abcdef0123456789abcdef",
      name: "quote.pdf",
      media_type: "application/pdf",
      bytes: 2048,
    };
    const send = { ...call("publish_post", { attachment: file, look: file }), files: ["attachment"] };
    await open({ ...waiting, work_item_id: "w1", effects: [send], sends: [send.with] } as unknown as Action);
    const sent = screen.getByTestId("sent-0");
    const links = sent.querySelectorAll("a");
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveTextContent("quote.pdf");
    expect(links[0]!.getAttribute("href")).toContain("/work-items/w1/artifacts/quote%402/content");
    expect(sent.querySelector("li")).toHaveTextContent("application/pdf · 2.0 KiB · 0123456789ab");
    // The argument the platform did not mark keeps its values, object by object.
    expect(sent).toHaveTextContent("media_type");
  });

  const DIGEST = `sha256:${"a".repeat(64)}`;
  const carrying = {
    ...waiting,
    work_item_id: "w1",
    effects: [call("publish_post", { media: [{ file: "{{ params.file }}" }] })],
    sends: [{ connector: "social", operation: "publish_post", arguments: { media: [{ file: `artifact:deck@2#${DIGEST}` }] } }],
  } as unknown as Action;
  const held = (digest: string) =>
    [{ name: "deck", version: 2, type: "file", kind: "file", media_type: "application/pdf", size: 2048, digest }] as unknown as Artifact[];

  it("a file is shown itself, from the revision the action names", async () => {
    vi.mocked(api.artifacts).mockResolvedValue(held(DIGEST));
    vi.mocked(api.artifactContent).mockResolvedValue(new Blob(["%PDF"], { type: "application/pdf" }));
    await open(carrying);
    expect(await screen.findByTestId("artifact-pdf")).toHaveAttribute("title", "deck (PDF)");
    expect(api.artifactContent).toHaveBeenCalledWith("w1", "deck@2");
    expect(screen.getByTestId("sent-file-deck")).toHaveTextContent("2.0 KiB");
    expect(screen.getByTestId("sent-0")).not.toHaveTextContent("artifact:");
  });

  it("a file whose content is not the one proposed is a warning, and is not shown", async () => {
    vi.mocked(api.artifactContent).mockClear();
    vi.mocked(api.artifacts).mockResolvedValue(held(`sha256:${"b".repeat(64)}`));
    await open(carrying);
    expect(await screen.findByText("The file deck@2 cannot be shown")).toBeInTheDocument();
    expect(api.artifactContent).not.toHaveBeenCalled();
  });

  it("a step nothing undoes is left as it is; a compensation that failed stays a failure", async () => {
    const undone = (position: number, error: string) => ({
      position,
      key: `a1:${position}`,
      effect: "connector.call",
      status: "compensation_failed",
      error,
    });
    await open({
      ...waiting,
      status: "failed",
      journal: [undone(0, "no compensation declared"), undone(1, "EffectRefused: gone")],
    } as unknown as Action);
    expect(screen.getByTestId("effect-0")).toHaveTextContent("left as it is");
    expect(screen.getByTestId("effect-0")).not.toHaveTextContent("compensation failed");
    expect(screen.getByTestId("effect-1")).toHaveTextContent("compensation failed");
    expect(screen.getByTestId("effect-1")).toHaveTextContent("EffectRefused: gone");
  });
});
