import { PhotoCard } from "@/components/photo-card";
import { fetchPlotPhoto } from "@/lib/registry";

/**
 * The Photo panel's server half: ask the registry once whether the plot has a photo (the
 * answer's body is not read), then let the card show it, or say there is none or it is unavailable.
 */
export async function PlotPhoto({ plotId }: { plotId: string }) {
  const answer = await fetchPlotPhoto(plotId);
  await answer.body?.cancel();
  return <PhotoCard plotId={plotId} hasPhoto={answer.ok} unavailable={!answer.ok && answer.status !== 404} />;
}
