// The plot's photo for the <img> on the plot page. The browser never calls the registry:
// this handler fetches the photo on the Next.js server and streams it on (Cache-Control: no-store).

import type { NextRequest } from "next/server";
import { fetchPlotPhoto } from "@/lib/registry";

/** GET /plots/{id}/photo: the image, or the registry's status (404: no plot or no photo). */
export async function GET(_request: NextRequest, context: RouteContext<"/plots/[id]/photo">) {
  const { id } = await context.params;
  return fetchPlotPhoto(id);
}
