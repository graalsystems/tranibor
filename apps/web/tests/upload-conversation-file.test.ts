// SPDX-License-Identifier: Apache-2.0
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { assistantsApi } from "@/lib/assistants-api";

/** A browser upload as the chip sees it: the bytes are sent (`upload.onload`), then the server answers. */
class FakeXhr {
  static last: FakeXhr;
  upload: { onload: (() => void) | null } = { onload: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  status = 201;
  statusText = "";
  responseText = "";
  withCredentials = false;
  opened: [string, string] | null = null;
  body: FormData | null = null;
  constructor() {
    FakeXhr.last = this;
  }
  open(method: string, url: string) {
    this.opened = [method, url];
  }
  setRequestHeader() {}
  send(body: FormData) {
    this.body = body;
  }
}

afterEach(() => vi.unstubAllGlobals());

describe("uploadConversationFile", () => {
  it("says when the bytes are sent, before the server has answered, and posts the field `file`", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    const sent = vi.fn();
    const done = assistantsApi.uploadConversationFile("c 1", new File(["x"], "cv.pdf"), sent);
    const xhr = FakeXhr.last;
    expect(xhr.opened?.[0]).toBe("POST");
    expect(xhr.opened?.[1]).toMatch(/\/me\/conversations\/c%201\/files$/);
    expect(xhr.withCredentials).toBe(true);
    expect((xhr.body?.get("file") as File).name).toBe("cv.pdf");
    expect(sent).not.toHaveBeenCalled();
    xhr.upload.onload?.();
    expect(sent).toHaveBeenCalledTimes(1);
    xhr.responseText = JSON.stringify({ items: [{ id: "f1", filename: "cv.pdf", size: 1, state: "ready" }] });
    xhr.onload?.();
    await expect(done).resolves.toMatchObject({ id: "f1", state: "ready" });
  });

  it("turns a refusal into an ApiError with the status and the API's words", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    const done = assistantsApi.uploadConversationFile("c1", new File(["x"], "cv.pdf"));
    const xhr = FakeXhr.last;
    xhr.status = 413;
    xhr.responseText = JSON.stringify({ title: "File too large", detail: "a file of a discussion is at most 10 MiB" });
    xhr.onload?.();
    const error = await done.catch((cause: unknown) => cause);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(413);
  });
});
