// SPDX-License-Identifier: Apache-2.0
/**
 * Starting a piece of work from an app (S112-32): the form, the voice note and the photos, on a network that
 * drops and a phone that reloads. jsdom has no canvas, no decoder and no microphone: they are stood in for,
 * so these prove what the code asks of them and what it sends, not what a browser draws or records.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { AppBlock, AppScreen, MyApp } from "@tranibor/contracts/api";
import { StartBlock } from "@/components/apps/start/start-block";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { AppMessagesProvider, loadAppMessages } from "@/lib/apps/i18n";
import { preparePhoto } from "@/lib/apps/photos";
import { appStoredName } from "@/lib/stored-names";
import { mockAppApi } from "@/mocks/apps";

vi.mock("@/lib/apps/api", () => ({
  appApi: { start: vi.fn(), upload: vi.fn(), transcribe: vi.fn() },
}));
const api = vi.mocked(appApi);

let app: MyApp;
let quote: AppBlock;

beforeAll(async () => {
  await loadAppMessages("en");
  app = await mockAppApi<MyApp>("GET", "/me/apps/acme/north-workshop", undefined);
  const read = await mockAppApi<AppScreen>(
    "GET",
    "/me/apps/acme/north-workshop/screens/new-quote",
    undefined,
  );
  quote = read.blocks[0]!;
});

// ── the phone ──

const drawn: { width: number; height: number; fill: unknown }[] = [];
/** How many bytes the canvas' JPEG has at a width; small unless a test says otherwise. */
let jpegSize: (width: number) => number;
const decode = vi.fn();
const recorders: FakeRecorder[] = [];
const microphone = vi.fn();
const released = vi.fn();

class FakeRecorder {
  static isTypeSupported = (type: string) => type === "audio/webm;codecs=opus";
  state = "inactive";
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  constructor(
    readonly stream: unknown,
    readonly options: { mimeType: string },
  ) {
    recorders.push(this);
  }
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["voice"]) });
    this.onstop?.();
  }
}

beforeEach(() => {
  drawn.length = 0;
  recorders.length = 0;
  jpegSize = () => 2000;
  vi.resetAllMocks();
  decode.mockImplementation(async (file: File) => {
    if (/heic|broken|huge/.test(file.name)) throw new Error("cannot decode");
    return { width: 4000, height: 3000, close: vi.fn() };
  });
  vi.stubGlobal("createImageBitmap", decode);
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  microphone.mockResolvedValue({ getTracks: () => [{ stop: released }] });
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: { getUserMedia: microphone },
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (
    this: HTMLCanvasElement,
  ) {
    const size = () => ({ width: this.width, height: this.height });
    const context = {
      fillStyle: "",
      fillRect: () => {},
      drawImage: () => {
        drawn.push({ ...size(), fill: context.fillStyle });
      },
    };
    return context as never;
  });
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(function (
    this: HTMLCanvasElement,
    done,
    type,
  ) {
    const bytes = new Uint8Array(jpegSize(this.width));
    bytes.set([0xff, 0xd8, 0xff, 0xdb]);
    done(new Blob([bytes], { type }));
  });
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:image/jpeg;base64,xx");
  let uploads = 0;
  api.upload.mockImplementation(async (_org, _app, file, name) => ({
    id: `upload-${++uploads}`,
    name,
    media_type: file.type,
    bytes: file.size,
    expires_at: "2999-01-01T00:00:00Z",
  }));
  api.start.mockResolvedValue({ item: "w-1", done: "The quote is being prepared", screen: null });
  api.transcribe.mockResolvedValue({ text: "Two rooms to paint." });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function show(slug = "north-workshop", block: AppBlock = quote, features = app.features) {
  return render(
    <AppMessagesProvider language="en">
      <StartBlock
        org="acme"
        app={{ ...app, slug, features }}
        screen="new-quote"
        block={block}
      />
    </AppMessagesProvider>,
  );
}

const client = () => screen.getByLabelText("Client");
const notes = () => screen.getByLabelText("Notes") as HTMLTextAreaElement;
const sendButton = () =>
  screen.getByRole("button", { name: /^(Prepare the quote|Sending…)$/ });
const type = (field: HTMLElement, value: string) =>
  fireEvent.change(field, { target: { value } });
const choose = (...files: File[]) =>
  fireEvent.change(screen.getByTestId("photos"), { target: { files } });
const photo = (name: string, type = "image/png", content: BlobPart = "pixels") =>
  new File([content], name, { type });
const ready = () => waitFor(() => expect(sendButton()).toBeEnabled());
const dictate = async () => {
  fireEvent.click(screen.getByRole("button", { name: "Dictate" }));
  fireEvent.click(await screen.findByRole("button", { name: /^Stop/ }));
};
const bytesOf = async (blob: Blob) =>
  new Uint8Array(
    await new Promise<ArrayBuffer>((done) => {
      const reader = new FileReader();
      reader.onload = () => done(reader.result as ArrayBuffer);
      reader.readAsArrayBuffer(blob);
    }),
  );
const textOf = async (blob: Blob) => String.fromCharCode(...(await bytesOf(blob)));
const offline = () => new TypeError("Failed to fetch");

describe("from a new quote to the quote being prepared", () => {
  it("takes a voice note and three photos, and sends one start", async () => {
    api.start.mockResolvedValue({
      item: "w-1",
      done: "The quote is being prepared",
      screen: "today",
    });
    show();
    type(client(), "Camille Martin");
    await dictate();
    await waitFor(() => expect(notes().value).toBe("Two rooms to paint."));
    choose(photo("one.png"), photo("two.png"), photo("three.png"));
    await waitFor(() => expect(screen.getAllByText("Ready")).toHaveLength(3));
    await ready();
    fireEvent.click(sendButton());

    expect(await screen.findByText("The quote is being prepared")).toBeInTheDocument();
    expect(api.start).toHaveBeenCalledTimes(1);
    expect(api.start.mock.calls[0]?.slice(0, 3)).toEqual([
      "acme",
      "north-workshop",
      {
        screen: "new-quote",
        block: "dictate",
        values: { client: "Camille Martin", notes: "Two rooms to paint." },
        uploads: ["upload-1", "upload-2", "upload-3"],
      },
    ]);
    expect(api.start.mock.calls[0]?.[3]).toMatch(/^[0-9a-f]{32}$/);
    expect(client()).toHaveValue("");
    expect(notes()).toHaveValue("");
    expect(screen.queryByText("Ready")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See it in Today" })).toHaveAttribute(
      "href",
      "/a/acme/north-workshop/s/today",
    );
    expect(window.sessionStorage.length).toBe(0);
  });

  it("can be sent with only a dictated field, added to what was typed", async () => {
    const only: AppBlock = {
      id: "note",
      type: "start",
      start: {
        label: "Prepare the quote",
        photos: 0,
        dictate: "notes",
        form: {
          type: "object",
          required: ["notes"],
          properties: { notes: { type: "string", title: "Notes" } },
        },
      },
    };
    show("north-workshop", only);
    fireEvent.click(sendButton());
    expect(notes()).toHaveAttribute("aria-invalid", "true");
    expect(api.start).not.toHaveBeenCalled();

    await dictate();
    await waitFor(() => expect(notes().value).toBe("Two rooms to paint."));
    type(notes(), "Two rooms to paint. Blue.");
    await dictate();
    await waitFor(() =>
      expect(notes().value).toBe("Two rooms to paint. Blue.\nTwo rooms to paint."),
    );
    fireEvent.click(sendButton());
    await waitFor(() => expect(api.start).toHaveBeenCalledTimes(1));
    expect(api.start.mock.calls[0]?.[2]).toEqual({
      screen: "new-quote",
      block: "note",
      values: { notes: "Two rooms to paint. Blue.\nTwo rooms to paint." },
    });
    expect(screen.queryByTestId("photos")).not.toBeInTheDocument();
  });

  it("draws nothing for a block the server says it cannot run", () => {
    const { container } = show("north-workshop", { ...quote, unavailable: "workflow_missing" });
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the voice note", () => {
  it("keeps the recording when the words did not come, and a second press sends it again", async () => {
    api.transcribe.mockRejectedValueOnce(offline());
    show();
    await dictate();
    expect(await screen.findByRole("alert")).toHaveTextContent("Your recording is kept");
    expect(sendButton()).toBeDisabled();
    expect(screen.getByText("Finish the voice note first.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(notes().value).toBe("Two rooms to paint."));
    expect(api.transcribe).toHaveBeenCalledTimes(2);
    expect(api.transcribe.mock.calls[1]?.[2]).toBe(api.transcribe.mock.calls[0]?.[2]);
    expect(api.transcribe.mock.calls[1]?.[3]).toBe("note.webm");
    expect(recorders).toHaveLength(1);
    expect(released).toHaveBeenCalled();
    expect(recorders[0]?.options.mimeType).toBe("audio/webm;codecs=opus");
  });

  it("stops at five minutes, and when the phone locks", async () => {
    show();
    vi.useFakeTimers();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Dictate" }));
    });
    await act(async () => {
      vi.advanceTimersByTime(299_000);
    });
    expect(screen.getByRole("button", { name: "Stop (4:59)" })).toBeInTheDocument();
    await act(async () => {
      vi.advanceTimersByTime(1_000);
    });
    expect(recorders[0]?.state).toBe("inactive");
    expect(api.transcribe).toHaveBeenCalledTimes(1);

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Dictate" }));
    });
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(recorders[1]?.state).toBe("inactive");
    expect(api.transcribe).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)", /Safari, Microphone/],
    ["Mozilla/5.0 (Linux; Android 15)", /Permissions, allow the microphone/],
    ["Mozilla/5.0 (X11; Linux x86_64)", /icon beside the address/],
  ])("says what to do when the microphone was refused (%s)", async (agent, said) => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue(agent);
    microphone.mockRejectedValue(Object.assign(new Error(), { name: "NotAllowedError" }));
    show();
    fireEvent.click(screen.getByRole("button", { name: "Dictate" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(said);
  });

  it("is not offered where nothing can write it down, or nothing can record", () => {
    show("north-workshop", quote, []);
    expect(screen.queryByRole("button", { name: "Dictate" })).not.toBeInTheDocument();
    cleanup();
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: undefined });
    show();
    expect(screen.queryByRole("button", { name: "Dictate" })).not.toBeInTheDocument();
  });
});

describe("the photos", () => {
  it("leaves a large PNG as an upright JPEG of 2,000 pixels, without what it carried", async () => {
    show();
    choose(photo("site.png", "image/png", "\x89PNG GPS-48.85N-secret"));
    await waitFor(() => expect(api.upload).toHaveBeenCalled());
    const [, , sent, name] = api.upload.mock.calls[0]!;
    expect(name).toBe("site.jpg");
    expect(sent.type).toBe("image/jpeg");
    expect([...(await bytesOf(sent))].slice(0, 2)).toEqual([0xff, 0xd8]);
    expect(await textOf(sent)).not.toContain("secret");
    expect(drawn[0]).toEqual({ width: 2000, height: 1500, fill: "#fff" });
    expect(decode).toHaveBeenCalledWith(expect.any(File), { imageOrientation: "from-image" });
  });

  it("makes it smaller again until a model can see it", async () => {
    jpegSize = (width) => (width > 1500 ? 4_000_000 : 1000);
    const made = await preparePhoto(photo("noise.png"));
    expect(made.blob.size).toBe(1000);
  });

  it("refuses alone a HEIC the browser cannot decode", async () => {
    show();
    type(client(), "Camille");
    choose(photo("IMG_1.heic", "image/heic"), photo("fine.png"));
    expect(await screen.findByText(/cannot be read here/)).toBeInTheDocument();
    await screen.findByText("Ready");
    expect(api.upload).toHaveBeenCalledTimes(1);
    await ready();
    fireEvent.click(sendButton());
    await waitFor(() => expect(api.start).toHaveBeenCalled());
    expect(api.start.mock.calls[0]?.[2].uploads).toEqual(["upload-1"]);
  });

  it("keeps a JPEG it cannot draw, cut of its place, and still upright", async () => {
    const segment = (marker: number, body: number[]) => [
      0xff, marker, (body.length + 2) >> 8, (body.length + 2) & 255, ...body,
    ];
    const ascii = (text: string) => [...text].map((c) => c.charCodeAt(0));
    // Exif with one entry: little-endian, orientation 6.
    const exif = [
      ...ascii("Exif"), 0, 0, ...ascii("II"), 42, 0, 8, 0, 0, 0,
      1, 0, 0x12, 0x01, 3, 0, 1, 0, 0, 0, 6, 0, 0, 0, 0, 0, 0, 0, ...ascii("GPS-secret"),
    ];
    const jpeg = new Uint8Array([
      0xff, 0xd8,
      ...segment(0xe1, exif),
      ...segment(0xe1, ascii("http://ns.adobe.com/xap/ secret-xmp")),
      ...segment(0xfe, ascii("secret-comment")),
      ...segment(0xdb, [1, 2, 3]),
      ...segment(0xda, [1, 2]),
      7, 0xff, 0x00, 8, 0xff, 0xd0, 9,
      0xff, 0xd9,
      ...ascii("secret-film-after-the-end"),
    ]);
    const made = await preparePhoto(photo("broken.jpg", "image/jpeg", jpeg));
    const out = [...(await bytesOf(made.blob))];
    expect(await textOf(made.blob)).not.toMatch(/secret/);
    expect(made.blob.type).toBe("image/jpeg");
    // The orientation alone was written again; the picture's own data is as it was.
    expect(out.slice(2, 6)).toEqual([0xff, 0xe1, 0, 34]);
    expect(out[31]).toBe(6);
    expect(out.slice(38)).toEqual([
      ...segment(0xdb, [1, 2, 3]),
      ...segment(0xda, [1, 2]),
      7, 0xff, 0x00, 8, 0xff, 0xd0, 9,
      0xff, 0xd9,
    ]);
  });

  it("cuts a PNG it cannot draw of its EXIF and texts", async () => {
    const chunk = (name: string, body: string) =>
      `\0\0\0${String.fromCharCode(body.length)}${name}${body}crc_`;
    const png = `\x89PNG\r\n\x1a\n${chunk("IHDR", "h")}${chunk("eXIf", "secret")}${chunk("tEXt", "secret")}${chunk("IEND", "")}`;
    const bytes = Uint8Array.from(png, (c) => c.charCodeAt(0));
    const made = await preparePhoto(photo("broken.png", "image/png", bytes));
    const out = await textOf(made.blob);
    expect(out).toContain("IHDR");
    expect(out).toContain("IEND");
    expect(out).not.toContain("secret");
  });

  it("refuses what it cannot draw and the platform would not take, or cannot clean", async () => {
    await expect(preparePhoto(photo("x.heic", "image/heic"))).rejects.toMatchObject({
      reason: "type",
    });
    await expect(preparePhoto(photo("broken.jpg", "image/jpeg", "junk"))).rejects.toMatchObject({
      reason: "type",
    });
    const huge = photo("huge.jpg", "image/jpeg", new Uint8Array(10 * 1024 * 1024 + 1));
    await expect(preparePhoto(huge)).rejects.toMatchObject({ reason: "size" });
  });

  it("does not send before every photo has arrived", async () => {
    let arrive!: () => void;
    api.upload.mockImplementation(
      () =>
        new Promise((done) => {
          arrive = () =>
            done({
              id: "late",
              name: "one.jpg",
              media_type: "image/jpeg",
              bytes: 1,
              expires_at: "2999-01-01T00:00:00Z",
            });
        }),
    );
    show();
    type(client(), "Camille");
    choose(photo("one.png"));
    await waitFor(() => expect(api.upload).toHaveBeenCalled());
    expect(sendButton()).toBeDisabled();
    fireEvent.submit(sendButton().closest("form")!);
    expect(api.start).not.toHaveBeenCalled();
    await act(async () => arrive());
    fireEvent.click(sendButton());
    await waitFor(() => expect(api.start).toHaveBeenCalled());
    expect(api.start.mock.calls[0]?.[2].uploads).toEqual(["late"]);
  });

  it("holds Send while a photo travels, and sends again the one that did not arrive", async () => {
    api.upload.mockRejectedValueOnce(offline());
    show();
    choose(photo("one.png"));
    expect(await screen.findByText("Not sent")).toBeInTheDocument();
    expect(sendButton()).toBeDisabled();
    expect(screen.getByText(/A photo did not arrive/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Ready");
    expect(api.upload.mock.calls[1]?.[2]).toBe(api.upload.mock.calls[0]?.[2]);
    await ready();
  });

  it("takes no more than the block says, and drops the one removed", async () => {
    show();
    choose(...[1, 2, 3, 4, 5, 6].map((n) => photo(`${n}.png`)));
    await waitFor(() => expect(screen.getAllByText("Ready")).toHaveLength(5));
    expect(screen.getByRole("alert")).toHaveTextContent("Only 5 photos fit");
    expect(screen.getByRole("button", { name: "Add photos" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Remove 1.jpg" }));
    expect(screen.getAllByText("Ready")).toHaveLength(4);
    expect(screen.getByRole("button", { name: "Add photos" })).toBeEnabled();
  });
});

describe("a network that drops", () => {
  it("starts one piece of work for two taps", async () => {
    let arrive!: (value: { item: string }) => void;
    api.start.mockImplementation(() => new Promise((done) => (arrive = done)));
    show();
    type(client(), "Camille");
    const form = sendButton().closest("form")!;
    act(() => {
      fireEvent.submit(form);
      fireEvent.submit(form);
    });
    expect(api.start).toHaveBeenCalledTimes(1);
    expect(sendButton()).toBeDisabled();
    await act(async () => arrive({ item: "w-1" }));
    // An answer without words of its own: the block's.
    expect(screen.getByRole("status")).toHaveTextContent("The quote is being prepared");
  });

  it("keeps what was typed and the key, through a retry and a reload; the next work has another", async () => {
    api.start.mockRejectedValueOnce(offline()).mockRejectedValueOnce(offline());
    const first = show();
    type(client(), "Camille");
    fireEvent.click(sendButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("No answer came back");
    expect(client()).toHaveValue("Camille");
    fireEvent.click(sendButton());
    await waitFor(() => expect(api.start).toHaveBeenCalledTimes(2));
    await ready();
    first.unmount();

    show();
    expect(client()).toHaveValue("Camille");
    fireEvent.click(sendButton());
    await screen.findByText("The quote is being prepared");
    const keys = api.start.mock.calls.map((call) => call[3]);
    expect(new Set(keys).size).toBe(1);

    type(client(), "Sacha");
    fireEvent.click(sendButton());
    await waitFor(() => expect(api.start).toHaveBeenCalledTimes(4));
    expect(api.start.mock.calls[3]?.[3]).not.toBe(keys[0]);
  });

  it("gives up on a request that never ends, and keeps the key", async () => {
    api.start.mockImplementationOnce(() => new Promise(() => {}));
    show();
    type(client(), "Camille");
    vi.useFakeTimers();
    await act(async () => {
      fireEvent.click(sendButton());
    });
    await act(async () => {
      vi.advanceTimersByTime(60_000);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("No answer came back");
    await act(async () => {
      fireEvent.click(sendButton());
    });
    expect(api.start.mock.calls[1]?.[3]).toBe(api.start.mock.calls[0]?.[3]);
  });

  it("says the first send had arrived, and starts another only when asked", async () => {
    api.start.mockRejectedValueOnce(
      new ApiError(409, { title: "Key reused", code: "key_reused" }),
    );
    show();
    type(client(), "Camille");
    fireEvent.click(sendButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("first send had arrived");
    expect(api.start).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Send this as a new one" }));
    await waitFor(() => expect(api.start).toHaveBeenCalledTimes(2));
    expect(api.start.mock.calls[1]?.[3]).not.toBe(api.start.mock.calls[0]?.[3]);
  });

  it("asks to sign in again, and says why the platform refused", async () => {
    api.start.mockRejectedValueOnce(new ApiError(401, { title: "Sign in again" }));
    show();
    type(client(), "Camille");
    fireEvent.click(sendButton());
    expect(await screen.findByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/a/acme/north-workshop/sign-in",
    );
    api.start.mockRejectedValueOnce(new ApiError(422, { title: "Bad", detail: "client is unknown" }));
    fireEvent.click(sendButton());
    expect(await screen.findByText("client is unknown")).toBeInTheDocument();
    expect(client()).toHaveValue("Camille");
  });
});

describe("the draft", () => {
  const name = () => appStoredName("acme", "north-workshop", "start.new-quote.dictate");

  it("comes back after a reload without the photos that expired, and says which to take again", async () => {
    let n = 0;
    api.upload.mockImplementation(async (_o, _a, file, fileName) => {
      n += 1;
      if (n === 3) return new Promise(() => {});
      return {
        id: `upload-${n}`,
        name: fileName,
        media_type: file.type,
        bytes: file.size,
        expires_at: n === 1 ? "2999-01-01T00:00:00Z" : "2000-01-01T00:00:00Z",
      };
    });
    const first = show();
    type(client(), "Camille");
    choose(photo("kept.png"), photo("old.png"), photo("slow.png"));
    await waitFor(() => expect(screen.getAllByText("Ready")).toHaveLength(2));
    await waitFor(() => expect(window.sessionStorage.getItem(name())).toContain("slow.jpg"));
    first.unmount();

    show();
    expect(client()).toHaveValue("Camille");
    expect(screen.getAllByText("Ready")).toHaveLength(1);
    expect(screen.getByText("kept.jpg")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Take them again: old.jpg, slow.jpg");
    fireEvent.click(sendButton());
    await waitFor(() => expect(api.start).toHaveBeenCalled());
    expect(api.start.mock.calls[0]?.[2].uploads).toEqual(["upload-1"]);
  });

  it("does not send a photo whose hour ended while the page stayed open", async () => {
    api.upload.mockResolvedValue({
      id: "u",
      name: "one.jpg",
      media_type: "image/jpeg",
      bytes: 1,
      expires_at: new Date(Date.now() + 3_600_000).toISOString(),
    });
    show();
    type(client(), "Camille");
    choose(photo("one.png"));
    await screen.findByText("Ready");
    vi.spyOn(Date, "now").mockReturnValue(Date.parse("2999-01-01T00:00:00Z"));
    fireEvent.click(sendButton());
    expect(await screen.findByRole("alert")).toHaveTextContent("one.jpg");
    expect(api.start).not.toHaveBeenCalled();
  });

  it("is not another customer's", () => {
    const first = show();
    type(client(), "Camille");
    first.unmount();
    show("south-workshop");
    expect(client()).toHaveValue("");
    expect(Object.keys(window.sessionStorage)).toEqual([name()]);
  });

  it("is nothing while nothing was typed, and survives a storage that refuses", () => {
    const first = show();
    expect(window.sessionStorage.length).toBe(0);
    first.unmount();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    show();
    type(client(), "Camille");
    expect(client()).toHaveValue("Camille");
  });
});
