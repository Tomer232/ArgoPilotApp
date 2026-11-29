// Tests for the upload Server Action: bad inputs, the registry's answer in plain words, and
// the refresh on success. The registry call and Next's refresh are fakes.
import { afterEach, describe, expect, it, vi } from "vitest";
import { STORAGE_DOWN, UPLOAD_FAILED, UPLOAD_RACE } from "@/lib/photo";
import { uploadPlotPhoto } from "@/lib/registry";
import { refresh } from "next/cache";
import { uploadPhoto } from "./actions";

vi.mock("next/cache", () => ({ refresh: vi.fn() }));
vi.mock("@/lib/registry", () => ({ uploadPlotPhoto: vi.fn() }));

const upload = vi.mocked(uploadPlotPhoto);
const photo = { plot_id: "p", key: "f/p/photo", content_type: "image/png" };

/** A form with one field `file` holding `value`. */
function formWith(value: string | File): FormData {
  const form = new FormData();
  form.set("file", value);
  return form;
}

afterEach(() => {
  vi.clearAllMocks();
});

describe("uploadPhoto", () => {
  it("sends the file, refreshes the page and returns no message on success", async () => {
    upload.mockResolvedValue({ ok: true, data: photo });
    const file = new File(["png"], "a.png", { type: "image/png" });
    expect(await uploadPhoto("p", formWith(file))).toBeNull();
    expect(upload).toHaveBeenCalledWith("p", file);
    expect(refresh).toHaveBeenCalledOnce();
  });

  it.each([
    ["no file field", new FormData()],
    ["a text field instead of a file", formWith("hello")],
  ])("refuses %s without calling the registry", async (_case, form) => {
    expect(await uploadPhoto("p", form)).toBe(UPLOAD_FAILED);
    expect(upload).not.toHaveBeenCalled();
  });

  it("refuses a plot id that is not a string (anyone can POST to an action)", async () => {
    const file = new File(["x"], "a.png", { type: "image/png" });
    expect(await uploadPhoto(42 as unknown as string, formWith(file))).toBe(UPLOAD_FAILED);
    expect(upload).not.toHaveBeenCalled();
  });

  it.each([
    [422, "file: must be at most 5 MB", "file: must be at most 5 MB."],
    [409, "race", UPLOAD_RACE],
    [503, "down", STORAGE_DOWN],
    [null, "registry-service is not reachable", UPLOAD_FAILED],
  ])("a %s from the registry shows %j and does not refresh", async (status, detail, message) => {
    upload.mockResolvedValue({ ok: false, problem: { status, code: null, detail } });
    const file = new File(["x"], "a.png", { type: "image/png" });
    expect(await uploadPhoto("p", formWith(file))).toBe(message);
    expect(refresh).not.toHaveBeenCalled();
  });
});
