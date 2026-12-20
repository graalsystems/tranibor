import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  SchemaForm,
  assetPath,
  fallbackFileName,
  sizeLabel,
  uploadPath,
  fileRefusal,
  type JsonSchema,
} from "@/components/schema-form";
import type { SectionAssetDetails } from "@/lib/api";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";

type Upload = (path: string, file: File) => Promise<{ ref: string }>;
let upload: Upload = async () => ({ ref: "" });
const calls: [string, File][] = [];
let details: (path: string) => Promise<SectionAssetDetails> = () => Promise.reject(new Error("none"));
const detailsCalls: string[] = [];
let file: (path: string) => Promise<Blob> = () => Promise.reject(new Error("none"));
const fileCalls: string[] = [];

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  // A plain function, not `vi.fn()`: the spy's own bookkeeping of a rejected promise counts as unhandled.
  return {
    ...real,
    api: {
      ...real.api,
      sectionUpload: (path: string, chosen: File) => upload(path, chosen),
      sectionAssetDetails: (path: string) => {
        detailsCalls.push(path);
        return details(path);
      },
      sectionFile: (path: string) => {
        fileCalls.push(path);
        return file(path);
      },
    },
  };
});

const SCHEMA: JsonSchema = {
  type: "object",
  properties: {
    logo: {
      type: "string",
      format: "asset",
      title: "logo",
      "x-upload": "/orgs/{org}/files",
      "x-accept": ["image/png", "image/svg+xml"],
      "x-max-bytes": 1024,
    },
  },
};

function form(value: Record<string, unknown> = {}, org: string | null = "acme") {
  const onChange = vi.fn();
  render(<SchemaForm schema={SCHEMA} value={value} onChange={onChange} org={org ?? undefined} />);
  return onChange;
}

function pick(file: File) {
  fireEvent.change(screen.getByLabelText("logo"), { target: { files: [file] } });
}

beforeEach(() => {
  calls.length = 0;
  detailsCalls.length = 0;
  fileCalls.length = 0;
  details = () => Promise.reject(new Error("none"));
  file = () => Promise.reject(new Error("none"));
  upload = async (path, file) => {
    calls.push([path, file]);
    return { ref: "/api/v1/theme-assets/abc.png" };
  };
});

describe("a schema-form asset field (S42-13)", () => {
  it("offers a file input limited to the accepted types", () => {
    form();
    expect(screen.getByLabelText("logo")).toHaveAttribute("type", "file");
    expect(screen.getByLabelText("logo")).toHaveAttribute("accept", "image/png,image/svg+xml");
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
  });

  it("uploads the chosen file to x-upload with {org} filled in and holds the returned ref", async () => {
    const onChange = form();
    const file = new File(["png"], "logo.png", { type: "image/png" });
    pick(file);
    await waitFor(() => expect(onChange).toHaveBeenCalledWith({ logo: "/api/v1/theme-assets/abc.png" }));
    expect(calls).toEqual([["/orgs/acme/files", file]]);
  });

  it("refuses a wrong type or an oversize file in the browser, without calling the route", () => {
    const onChange = form();
    pick(new File(["gif"], "a.gif", { type: "image/gif" }));
    expect(screen.getByRole("alert")).toHaveTextContent("not accepted");
    pick(new File([new Uint8Array(2048)], "big.png", { type: "image/png" }));
    expect(screen.getByRole("alert")).toHaveTextContent("larger than 1 KiB");
    expect(calls).toEqual([]);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("says what the route refused and keeps the previous value", async () => {
    upload = () => Promise.reject(new Error("not an image"));
    const onChange = form({ logo: "/api/v1/theme-assets/old.png" });
    pick(new File(["png"], "logo.png", { type: "image/png" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeNull());
    expect(screen.getByRole("alert")).toHaveTextContent("not an image");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("shows a served file as a thumbnail and any other reference as text, never loaded", () => {
    const { unmount } = render(
      <SchemaForm schema={SCHEMA} value={{ logo: "/api/v1/theme-assets/abc.png" }} onChange={vi.fn()} org="acme" />,
    );
    expect(screen.getByAltText("Current file")).toHaveAttribute("src", "/api/v1/theme-assets/abc.png");
    unmount();
    render(<SchemaForm schema={SCHEMA} value={{ logo: "https://evil.example/x.png" }} onChange={vi.fn()} org="acme" />);
    expect(screen.queryByAltText("Current file")).toBeNull();
    expect(screen.getByText("https://evil.example/x.png")).toBeInTheDocument();
  });

  it("is a button a person sees, not the browser's own control, and it says when it replaces", () => {
    const { unmount } = render(<SchemaForm schema={SCHEMA} value={{}} onChange={vi.fn()} org="acme" />);
    expect(screen.getByLabelText("logo")).toHaveClass("sr-only");
    expect(screen.getByText("Choose a file")).toHaveAttribute("for", screen.getByLabelText("logo").id);
    unmount();
    render(<SchemaForm schema={SCHEMA} value={{ logo: "/api/v1/theme-assets/abc.png" }} onChange={vi.fn()} org="acme" />);
    expect(screen.getByText("Replace the file")).toBeInTheDocument();
  });

  it("names the file just chosen, and never shows a digest", async () => {
    const ref = `template:${"a".repeat(64)}.docx`;
    const { unmount } = render(<SchemaForm schema={SCHEMA} value={{ logo: ref }} onChange={vi.fn()} org="acme" />);
    expect(screen.getByText("A .docx file is in place")).toBeInTheDocument();
    expect(screen.queryByText(ref)).toBeNull();
    unmount();
    upload = async () => ({ ref });
    function Held() {
      const [value, setValue] = useState<Record<string, unknown>>({});
      return <SchemaForm schema={SCHEMA} value={value} onChange={setValue} org="acme" />;
    }
    render(<Held />);
    pick(new File(["png"], "letterhead.png", { type: "image/png" }));
    expect(await screen.findByText("letterhead.png")).toBeInTheDocument();
  });

  it("removes the file by writing null", () => {
    const onChange = form({ logo: "/api/v1/theme-assets/abc.png" });
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(onChange).toHaveBeenCalledWith({ logo: null });
  });

  it("cannot upload without an organisation to fill {org}", () => {
    form({}, null);
    expect(screen.getByLabelText("logo")).toBeDisabled();
  });
});

const DIGEST = `template:${"b".repeat(64)}.docx`;
const WITH_DETAILS: JsonSchema = {
  type: "object",
  properties: {
    letterhead: {
      type: "string",
      format: "asset",
      title: "letterhead",
      "x-upload": "/orgs/{org}/files",
      "x-details": "/orgs/{org}/files/{ref}/details",
      "x-download": "/orgs/{org}/files/{ref}",
    },
  },
};
const SAID: SectionAssetDetails = {
  name: "Quarterly report.docx",
  bytes: 48_640,
  media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  uploaded_at: "2026-12-18T09:30:00Z",
  uploaded_by: "Ada Admin",
};

describe("an asset field that says what is in place and gives it back (S95-21)", () => {
  it("reads x-details with {org} and {ref} filled in, and says when, by whom, how large, and the file's name", async () => {
    details = async () => SAID;
    render(<SchemaForm schema={WITH_DETAILS} value={{ letterhead: DIGEST }} onChange={vi.fn()} org="acme" />);
    const date = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeStyle: "short" }).format(
      new Date(SAID.uploaded_at),
    );
    expect(await screen.findByText(`Uploaded on ${date} by Ada Admin · 48 KiB`)).toBeInTheDocument();
    expect(detailsCalls).toEqual([`/orgs/acme/files/${encodeURIComponent(DIGEST)}/details`]);
    expect(screen.getByText("Quarterly report.docx")).toBeInTheDocument();
    expect(screen.queryByText("A .docx file is in place")).toBeNull();
    expect(screen.queryByText(DIGEST)).toBeNull();
  });

  it("says no one when the route names no one", async () => {
    details = async () => ({ ...SAID, uploaded_by: null, name: null, bytes: 512 });
    render(<SchemaForm schema={WITH_DETAILS} value={{ letterhead: DIGEST }} onChange={vi.fn()} org="acme" />);
    const line = await screen.findByText(/^Uploaded on .* · 512 bytes$/);
    expect(line.textContent).not.toContain(" by ");
    expect(screen.getByText("A .docx file is in place")).toBeInTheDocument();
  });

  it("downloads x-download through the API client and saves it under the file's name", async () => {
    details = async () => SAID;
    const blob = new Blob(["docx"]);
    file = async () => blob;
    const saved: { href: string; download: string }[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push({ href: this.href, download: this.download });
    });
    const create = vi.fn(() => "blob:saved");
    const revoke = vi.fn();
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke }));
    try {
      render(<SchemaForm schema={WITH_DETAILS} value={{ letterhead: DIGEST }} onChange={vi.fn()} org="acme" />);
      await screen.findByText("Quarterly report.docx");
      fireEvent.click(screen.getByRole("button", { name: "Download" }));
      await waitFor(() => expect(saved).toHaveLength(1));
      expect(fileCalls).toEqual([`/orgs/acme/files/${encodeURIComponent(DIGEST)}`]);
      expect(create).toHaveBeenCalledWith(blob);
      expect(saved[0]).toEqual({ href: "blob:saved", download: "Quarterly report.docx" });
      expect(revoke).toHaveBeenCalledWith("blob:saved");
    } finally {
      click.mockRestore();
      vi.unstubAllGlobals();
    }
  });

  it("when the details fail: nothing more is said, the field still works, and a download falls back to a name", async () => {
    const blob = new Blob(["docx"]);
    file = async () => blob;
    const saved: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      saved.push(this.download);
    });
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    try {
      const onChange = vi.fn();
      render(<SchemaForm schema={WITH_DETAILS} value={{ letterhead: DIGEST }} onChange={onChange} org="acme" />);
      await waitFor(() => expect(detailsCalls).toHaveLength(1));
      expect(screen.queryByText(/Uploaded on/)).toBeNull();
      expect(screen.queryByRole("alert")).toBeNull();
      expect(screen.getByText("A .docx file is in place")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Remove" }));
      expect(onChange).toHaveBeenCalledWith({ letterhead: null });
      fireEvent.click(screen.getByRole("button", { name: "Download" }));
      await waitFor(() => expect(saved).toEqual(["letterhead.docx"]));
    } finally {
      click.mockRestore();
      vi.unstubAllGlobals();
    }
  });

  it("says what the download route refused", async () => {
    file = () => Promise.reject(new Error("gone"));
    render(<SchemaForm schema={WITH_DETAILS} value={{ letterhead: DIGEST }} onChange={vi.fn()} org="acme" />);
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("gone");
  });

  it("speaks the reader's language: the sentence, the date and the button", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    try {
      details = async () => SAID;
      render(<SchemaForm schema={WITH_DETAILS} value={{ letterhead: DIGEST }} onChange={vi.fn()} org="acme" />);
      const date = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" }).format(
        new Date(SAID.uploaded_at),
      );
      const said = translate("fr", "partsB.schemaForm.uploadedBy", { date, who: "Ada Admin" });
      expect(said).not.toBe(translate("en", "partsB.schemaForm.uploadedBy", { date, who: "Ada Admin" }));
      const size = translate("fr", "partsB.schemaForm.kib", { n: 48 });
      expect(await screen.findByText(`${said} · ${size}`)).toBeInTheDocument();
      const download = translate("fr", "partsB.schemaForm.download");
      expect(download).not.toBe("Download");
      expect(screen.getByRole("button", { name: download })).toBeInTheDocument();
    } finally {
      window.localStorage.removeItem(LOCALE_KEY);
    }
  });

  it("asks nothing and offers no download without a file in place", () => {
    render(<SchemaForm schema={WITH_DETAILS} value={{}} onChange={vi.fn()} org="acme" />);
    expect(detailsCalls).toEqual([]);
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
  });

  it("asks nothing and offers no download when the field declares neither", async () => {
    render(<SchemaForm schema={SCHEMA} value={{ logo: DIGEST }} onChange={vi.fn()} org="acme" />);
    expect(screen.getByText("A .docx file is in place")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(detailsCalls).toEqual([]);
    expect(fileCalls).toEqual([]);
  });
});

describe("the helpers of an asset field", () => {
  it("fills {org} and {ref}, encoded, and refuses without a file or with another placeholder", () => {
    expect(assetPath("/orgs/{org}/f/{ref}", "acme", "a/b c")).toBe("/orgs/acme/f/a%2Fb%20c");
    expect(assetPath("/orgs/{org}/f/{ref}", "acme", null)).toBeNull();
    expect(assetPath("/orgs/{org}/f/{ref}", undefined, "r")).toBeNull();
    expect(assetPath("/orgs/{org}/f/{id}", "acme", "r")).toBeNull();
    expect(assetPath(undefined, "acme", "r")).toBeNull();
  });

  it("names a file from the field and the reference's extension", () => {
    expect(fallbackFileName("letterhead", DIGEST)).toBe("letterhead.docx");
    expect(fallbackFileName("logo", "/api/v1/theme-assets/abc.PNG")).toBe("logo.png");
    expect(fallbackFileName("logo", "sha256:abc")).toBe("logo");
  });

  it("says a size in the reader's words", () => {
    expect(sizeLabel(512)).toBe("512 bytes");
    expect(sizeLabel(48_640)).toBe("48 KiB");
    expect(sizeLabel(3 * 1024 * 1024 + 300_000)).toBe("3.3 MiB");
    const french: Translate = (key, values) => translate("fr", key, values);
    expect(sizeLabel(512, french)).toBe(translate("fr", "partsB.schemaForm.bytes", { n: 512 }));
    expect(sizeLabel(48_640, french)).toBe(translate("fr", "partsB.schemaForm.kib", { n: 48 }));
  });

  it("fills {org} (encoded) and refuses any other placeholder", () => {
    expect(uploadPath("/orgs/{org}/x", "a b")).toBe("/orgs/a%20b/x");
    expect(uploadPath("/x", undefined)).toBe("/x");
    expect(uploadPath("/orgs/{org}/x/{id}", "acme")).toBeNull();
    expect(uploadPath(undefined, "acme")).toBeNull();
  });

  it("judges type and size from the schema's limits", () => {
    expect(fileRefusal({ type: "image/png", size: 10 }, SCHEMA.properties!.logo!)).toBeNull();
    expect(fileRefusal({ type: "image/png", size: 5000 }, { "x-max-bytes": 100 })).toContain("100 bytes");
    expect(fileRefusal({ type: "text/html", size: 1 }, { "x-accept": ["image/png"] })).toContain("not accepted");
  });
});
