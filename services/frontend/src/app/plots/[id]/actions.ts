"use server";
// The plot page's one Server Action: upload the plot photo through the registry.

import { refresh } from "next/cache";
import { UPLOAD_FAILED, uploadErrorMessage } from "@/lib/photo";
import { uploadPlotPhoto } from "@/lib/registry";

/**
 * Send the form's `file` to the registry as the plot's photo. Returns null on success (and
 * refreshes the page so the new photo shows), or the message to show. Anyone can POST to an
 * action, so the inputs are checked here too; the registry checks the file itself.
 */
export async function uploadPhoto(plotId: string, form: FormData): Promise<string | null> {
  const file = form.get("file");
  if (typeof plotId !== "string" || !(file instanceof File)) {
    return UPLOAD_FAILED;
  }
  const result = await uploadPlotPhoto(plotId, file);
  if (!result.ok) {
    return uploadErrorMessage(result.problem);
  }
  refresh();
  return null;
}
