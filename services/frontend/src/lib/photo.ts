// The plot photo's rules and messages. No server code here: the browser uses the file check too.

import { asSentence } from "./format";
import type { Problem } from "./http";

// The same rules as registry-service (photos.py): the registry still checks every upload.
export const PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const PHOTO_MAX_BYTES = 5 * 1024 * 1024; // 5 MB

export const WRONG_TYPE = "The photo must be a JPEG, PNG or WebP image.";
export const TOO_BIG = "The photo must be at most 5 MB.";
export const EMPTY_FILE = "The photo file is empty.";
export const UPLOAD_RACE = "Another upload finished first, try again.";
export const STORAGE_DOWN = "Photo storage is unavailable, try again later.";
export const UPLOAD_FAILED = "Could not upload the photo.";

/**
 * The address of the plot's photo on this site (src/app/plots/[id]/photo/route.ts). `version`,
 * the time of the last upload, makes a replaced photo a new address, so the browser loads it again.
 */
export function photoAddress(plotId: string, version: number | null): string {
  const path = `/plots/${encodeURIComponent(plotId)}/photo`;
  return version === null ? path : `${path}?v=${version}`;
}

/** What is wrong with a chosen file before it is sent, or null if it may be sent. */
export function checkPhotoFile(file: { type: string; size: number }): string | null {
  if (!PHOTO_TYPES.includes(file.type)) {
    return WRONG_TYPE;
  }
  if (file.size > PHOTO_MAX_BYTES) {
    return TOO_BIG;
  }
  if (file.size === 0) {
    return EMPTY_FILE;
  }
  return null;
}

/** A failed upload in plain words: the registry's own text for 422, a fixed sentence otherwise. */
export function uploadErrorMessage(problem: Problem): string {
  if (problem.status === 422) {
    return asSentence(problem.detail);
  }
  if (problem.status === 409) {
    return UPLOAD_RACE;
  }
  if (problem.status === 503) {
    return STORAGE_DOWN;
  }
  return UPLOAD_FAILED;
}
