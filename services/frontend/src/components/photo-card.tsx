"use client";

import { ImageUp } from "lucide-react";
import { useRef, useState, useTransition, type ChangeEvent } from "react";
import { uploadPhoto } from "@/app/plots/[id]/actions";
import { Panel } from "@/components/panel";
import { Button } from "@/components/ui/button";
import { checkPhotoFile, PHOTO_TYPES, photoAddress, UPLOAD_FAILED } from "@/lib/photo";

/**
 * The Photo panel: the plot's photo (or a short text when there is none or it can't be
 * loaded) and the button that uploads a new one. `unavailable` is true when the registry
 * could not say whether there is a photo.
 */
export function PhotoCard({ plotId, hasPhoto, unavailable }: { plotId: string; hasPhoto: boolean; unavailable: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, startUpload] = useTransition();
  // The time of this visit's last upload: it goes into the image address (see photoAddress).
  const [version, setVersion] = useState<number | null>(null);
  // The address of an image that failed to load; a new address (after an upload) tries again.
  const [brokenSrc, setBrokenSrc] = useState<string | null>(null);
  const src = hasPhoto ? photoAddress(plotId, version) : null;

  /** Check the chosen file in the browser, then send it through the Server Action. */
  function onFileChosen(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // so choosing the same file again still counts as a change
    if (!file) {
      return;
    }
    const problem = checkPhotoFile(file);
    setError(problem);
    if (problem) {
      return;
    }
    const form = new FormData();
    form.set("file", file);
    startUpload(async () => {
      // The action refreshes the page itself; a throw (no answer, body too large) is a failed upload.
      const message = await uploadPhoto(plotId, form).catch(() => UPLOAD_FAILED);
      setError(message);
      if (message === null) {
        setVersion(Date.now());
      }
    });
  }

  const action = (
    <>
      <input ref={input} type="file" accept={PHOTO_TYPES.join(",")} hidden onChange={onFileChosen} />
      <Button variant="outline" size="sm" disabled={uploading} onClick={() => input.current?.click()}>
        <ImageUp aria-hidden />
        {uploading ? "Uploading..." : hasPhoto ? "Replace photo" : "Upload photo"}
      </Button>
    </>
  );

  return (
    <Panel id="photo" title="Photo" action={action}>
      {src !== null && brokenSrc !== src ? (
        // A plain <img>: next/image would send the photo through its optimizer and cache it.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={src}
          alt="The plot"
          className="max-h-96 w-full rounded-lg bg-muted object-contain"
          onError={() => setBrokenSrc(src)}
        />
      ) : (
        <p className="text-muted-foreground">
          {hasPhoto || unavailable ? "Photo unavailable." : "No photo of this plot yet."}
        </p>
      )}
      {error && (
        <p role="alert" className="mt-3 rounded-md bg-alarm-soft px-2.5 py-1.5 text-alarm">
          {error}
        </p>
      )}
    </Panel>
  );
}
