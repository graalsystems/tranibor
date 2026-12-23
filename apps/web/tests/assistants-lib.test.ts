import { afterEach, describe, expect, it, vi } from "vitest";
import { citationsOf, connectLinksOf, isProposed } from "@/lib/assistants";
import { assistantsApi, parseEvents, streamTurn } from "@/lib/assistants-api";

function sse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

describe("reading an assistant's answer", () => {
  it("finds the citations, once each", () => {
    const text = "Rates rose [Investment policy, 3] and again [Investment policy, v3]; see [Glossary, version 2].";
    expect(citationsOf(text)).toEqual([
      { title: "Investment policy", version: "3" },
      { title: "Glossary", version: "2" },
    ]);
    expect(citationsOf("no citation [a link](x)")).toEqual([]);
  });

  it("turns the connect URL of account_not_connected into a console link", () => {
    const text = "you have not connected your `bank` account: open https://console.example/me/connected-accounts/bank/connect?org=northwind, then ask again.";
    expect(connectLinksOf(text)).toEqual([
      { connector: "bank", org: "northwind", href: "/me/connected-accounts/bank/connect?org=northwind" },
    ]);
    const extra = connectLinksOf("", [{ connect_url: "https://x/me/connected-accounts/broker/connect?org=northwind" }, {}]);
    expect(extra.map((l) => l.connector)).toEqual(["broker"]);
    expect(connectLinksOf("", [{ connect_url: "https://x/elsewhere" }])).toEqual([]);
  });

  it("knows a proposal", () => {
    expect(isProposed("proposed")).toBe(true);
    expect(isProposed("confirmed")).toBe(false);
  });
});

describe("the streamed turn", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("splits server-sent events and keeps the unfinished one", () => {
    const parsed = parseEvents('event: a\ndata: {"x":1}\n\nevent: b\ndata: {"y"');
    expect(parsed.events).toEqual([{ event: "a", data: '{"x":1}' }]);
    expect(parsed.rest).toBe('event: b\ndata: {"y"');
  });

  it("hands over the deltas in order, then the end", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sse([
          'event: response.created\ndata: {"id":"r"}\n\nevent: response.output_text.delta\ndata: {"delta":"Hel"}\n\n',
          'event: response.output_text.delta\ndata: {"delta":"lo"}\n\nevent: response.completed\ndata: {"status":"completed","output_text":"Hello"}\n\n',
          "event: response.output_text.delta\ndata: not json\n\n",
        ]),
      ),
    );
    const deltas: string[] = [];
    const done = vi.fn();
    await streamTurn("c1", "hi", { onDelta: (t) => deltas.push(t), onDone: done, onError: vi.fn() });
    expect(deltas).toEqual(["Hel", "lo"]);
    expect(done).toHaveBeenCalledWith({ status: "completed", output_text: "Hello" });
    const [url, init] = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]!;
    expect(url).toBe("/api/v1/me/conversations/c1/messages");
    expect(JSON.parse(init.body)).toEqual({ input: "hi", stream: true });
  });

  it("reports an error event and a refusal before the stream", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(sse(['event: error\ndata: {"status":409,"detail":"closed"}\n\n'])));
    const onError = vi.fn();
    await streamTurn("c1", "hi", { onDelta: vi.fn(), onDone: vi.fn(), onError });
    expect(onError).toHaveBeenCalledWith("closed", undefined, undefined);
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "not yours" }), { status: 403, headers: { "Content-Type": "application/json" } })),
    );
    await expect(streamTurn("c1", "hi", { onDelta: vi.fn(), onDone: vi.fn(), onError })).rejects.toThrow();
  });

  it("never reads an event it does not know as the end of the turn", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sse([
          'event: step\ndata: {"id":"s1","kind":"knowledge","label":"Searching","state":"started"}\n\n',
          'event: something.new\ndata: {"status":"x"}\n\n',
          'event: response.output_text.delta\ndata: {"delta":"Hi"}\n\n',
          'event: source\ndata: {"n":1,"kind":"document","title":"T","url":"/u","read_at":"now"}\n\n',
          'event: proposal\ndata: {"action_id":"a1","summary":"Order"}\n\n',
          'event: response.completed\ndata: {"status":"completed","output_text":"Hi"}\n\n',
        ]),
      ),
    );
    const done = vi.fn();
    const onStep = vi.fn();
    const onSource = vi.fn();
    const onProposal = vi.fn();
    const deltas: string[] = [];
    await streamTurn("c1", "hi", {
      onDelta: (t) => deltas.push(t),
      onDone: done,
      onError: vi.fn(),
      onStep,
      onSource,
      onProposal,
    });
    expect(done).toHaveBeenCalledTimes(1);
    expect(deltas).toEqual(["Hi"]);
    expect(onStep).toHaveBeenCalledWith({ id: "s1", kind: "knowledge", label: "Searching", state: "started" });
    expect(onSource).toHaveBeenCalledWith(expect.objectContaining({ n: 1 }));
    expect(onProposal).toHaveBeenCalledWith({ action_id: "a1", summary: "Order" });
    const [, init] = (fetch as unknown as ReturnType<typeof vi.fn>).mock.calls[0]!;
    expect(JSON.parse(init.body).events).toEqual(["steps", "sources", "proposals"]);
  });
});

describe("the files of a discussion", () => {
  afterEach(() => vi.unstubAllGlobals());

  const json = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  it("uploads as multipart, lists and deletes", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json({ items: [{ id: "f1", filename: "plan.md", size: 3, state: "ready" }] }, 201))
      .mockResolvedValueOnce(json({ items: [] }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const sent = await assistantsApi.uploadConversationFiles("c1", [new File(["abc"], "plan.md")]);
    expect(sent.items[0]?.id).toBe("f1");
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/v1/me/conversations/c1/files");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).getAll("file")).toHaveLength(1);
    await assistantsApi.conversationFiles("c1");
    expect(fetchMock.mock.calls[1]![0]).toBe("/api/v1/me/conversations/c1/files");
    await assistantsApi.deleteConversationFile("c1", "f1");
    expect(fetchMock.mock.calls[2]![0]).toBe("/api/v1/me/conversations/c1/files/f1");
    expect(fetchMock.mock.calls[2]![1].method).toBe("DELETE");
  });
});

describe("the jobs of a discussion", () => {
  afterEach(() => vi.unstubAllGlobals());

  const json = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  it("starts the research run and lists the jobs", async () => {
    const job = { id: "w1", key: "K-1", task: "research", state: "brief", status: "running", step: "Gathering" };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(job, 201))
      .mockResolvedValueOnce(json({ items: [job] }));
    vi.stubGlobal("fetch", fetchMock);
    const started = await assistantsApi.startConversationJob("c1", { task: "research", question: "Why?" });
    expect(started.id).toBe("w1");
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/v1/me/conversations/c1/jobs");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ task: "research", question: "Why?" });
    const listed = await assistantsApi.conversationJobs("c1");
    expect(listed.items[0]?.step).toBe("Gathering");
    expect(fetchMock.mock.calls[1]![0]).toBe("/api/v1/me/conversations/c1/jobs");
  });
});

describe("the files of a discussion", () => {
  afterEach(() => vi.unstubAllGlobals());

  const json = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

  it("uploads as multipart, lists and deletes", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json({ items: [{ id: "f1", filename: "plan.md", size: 3, state: "ready" }] }, 201))
      .mockResolvedValueOnce(json({ items: [] }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const sent = await assistantsApi.uploadConversationFiles("c1", [new File(["abc"], "plan.md")]);
    expect(sent.items[0]?.id).toBe("f1");
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("/api/v1/me/conversations/c1/files");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).getAll("file")).toHaveLength(1);
    await assistantsApi.conversationFiles("c1");
    expect(fetchMock.mock.calls[1]![0]).toBe("/api/v1/me/conversations/c1/files");
    await assistantsApi.deleteConversationFile("c1", "f1");
    expect(fetchMock.mock.calls[2]![0]).toBe("/api/v1/me/conversations/c1/files/f1");
    expect(fetchMock.mock.calls[2]![1].method).toBe("DELETE");
  });
});
