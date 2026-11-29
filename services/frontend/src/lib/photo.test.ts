// Tests for the photo rules: the file check before sending, and the upload error messages.
import { describe, expect, it } from "vitest";
import {
  checkPhotoFile,
  EMPTY_FILE,
  PHOTO_MAX_BYTES,
  PHOTO_TYPES,
  photoAddress,
  STORAGE_DOWN,
  TOO_BIG,
  UPLOAD_FAILED,
  UPLOAD_RACE,
  uploadErrorMessage,
  WRONG_TYPE,
} from "./photo";

describe("photoAddress", () => {
  it("is the plot's photo route, with the upload time once there is one", () => {
    expect(photoAddress("a b", null)).toBe("/plots/a%20b/photo");
    expect(photoAddress("p", 1764400000000)).toBe("/plots/p/photo?v=1764400000000");
  });
});

describe("checkPhotoFile", () => {
  it.each(["image/jpeg", "image/png", "image/webp"])("accepts %s", (type) => {
    expect(checkPhotoFile({ type, size: 1000 })).toBeNull();
  });

  it.each(["image/gif", "image/svg+xml", "application/pdf", ""])("refuses the type %j", (type) => {
    expect(checkPhotoFile({ type, size: 1000 })).toBe(WRONG_TYPE);
  });

  it("accepts exactly 5 MB and refuses one byte more", () => {
    expect(checkPhotoFile({ type: "image/png", size: PHOTO_MAX_BYTES })).toBeNull();
    expect(checkPhotoFile({ type: "image/png", size: PHOTO_MAX_BYTES + 1 })).toBe(TOO_BIG);
  });

  it("refuses an empty file", () => {
    expect(checkPhotoFile({ type: "image/jpeg", size: 0 })).toBe(EMPTY_FILE);
  });

  it("names the type first when a file is both the wrong type and too big", () => {
    expect(checkPhotoFile({ type: "image/gif", size: PHOTO_MAX_BYTES + 1 })).toBe(WRONG_TYPE);
  });

  it.each(["IMAGE/JPEG", "image/jpeg; charset=binary", " image/png"])(
    "refuses %j, like the registry's exact type check",
    (type) => {
      expect(checkPhotoFile({ type, size: 1000 })).toBe(WRONG_TYPE);
    },
  );
});

describe("the same rules as the registry", () => {
  it("allows the registry's three types and its 5 MB limit (photos.py)", () => {
    expect(PHOTO_TYPES).toEqual(["image/jpeg", "image/png", "image/webp"]);
    expect(PHOTO_MAX_BYTES).toBe(5 * 1024 * 1024);
  });
});

describe("uploadErrorMessage", () => {
  it("shows the registry's own text for 422, as a sentence", () => {
    const problem = { status: 422, code: "VALIDATION", detail: "file: must be at most 5 MB" };
    expect(uploadErrorMessage(problem)).toBe("file: must be at most 5 MB.");
  });

  it("does not add a second full stop to a 422 text that has one", () => {
    const problem = { status: 422, code: "VALIDATION", detail: "file: must not be empty." };
    expect(uploadErrorMessage(problem)).toBe("file: must not be empty.");
  });

  it.each([
    [409, UPLOAD_RACE],
    [503, STORAGE_DOWN],
    [404, UPLOAD_FAILED],
    [500, UPLOAD_FAILED],
    [null, UPLOAD_FAILED],
  ])("status %s gives %j", (status, message) => {
    expect(uploadErrorMessage({ status, code: null, detail: "anything" })).toBe(message);
  });
});
