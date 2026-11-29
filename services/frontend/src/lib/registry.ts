// Calls to registry-service. Field names match its API (GET /v1/farms, /v1/plots, the catalogues,
// and the plot photo).

import { getConfig } from "./config";
import { getJson, getStream, postForm, type Result } from "./http";

export type Farm = {
  id: string;
  name: string;
};

export type Crop = {
  id: string;
  name: string;
};

export type Soil = {
  id: string;
  name: string;
  available_water_mm_per_m: number;
};

export type Emitter = {
  id: string;
  name: string;
  flow_lph: number;
};

export type Plot = {
  id: string;
  farm_id: string;
  name: string;
  area_m2: number;
  crop_id: string;
  planting_date: string;
  soil_id: string;
  row_spacing_m: number;
  emitter_spacing_m: number;
  emitter_id: string;
  lat: number;
  lon: number;
};

/** The registry's answer to a photo upload. */
export type PlotPhoto = {
  plot_id: string;
  key: string;
  content_type: string;
};

/** Build a registry URL and GET it. */
function getFromRegistry<T>(path: string): Promise<Result<T>> {
  const config = getConfig();
  return getJson<T>("registry-service", config.registryUrl + path, config.registryTimeoutSeconds);
}

/** Every farm. */
export function listFarms(): Promise<Result<Farm[]>> {
  return getFromRegistry<Farm[]>("/v1/farms");
}

/** Every crop, for showing a crop's name instead of its id. */
export function listCrops(): Promise<Result<Crop[]>> {
  return getFromRegistry<Crop[]>("/v1/crops");
}

/** Every soil, with the water it holds per metre of root depth. */
export function listSoils(): Promise<Result<Soil[]>> {
  return getFromRegistry<Soil[]>("/v1/soils");
}

/** Every emitter, with its flow in litres per hour. */
export function listEmitters(): Promise<Result<Emitter[]>> {
  return getFromRegistry<Emitter[]>("/v1/emitters");
}

/** Every plot, of every farm. */
export function listPlots(): Promise<Result<Plot[]>> {
  return getFromRegistry<Plot[]>("/v1/plots");
}

/** One plot by id. An unknown id comes back as a Problem with status 404. */
export function getPlot(plotId: string): Promise<Result<Plot>> {
  return getFromRegistry<Plot>(`/v1/plots/${encodeURIComponent(plotId)}`);
}

// An upload carries up to 5 MB, and the registry passes it on to S3 before it answers, so it
// gets longer than the 2 s registry timeout used for the small JSON reads.
export const UPLOAD_TIMEOUT_SECONDS = 20;

/** Send a photo of the plot (POST, multipart field `file`); it replaces any earlier one. */
export function uploadPlotPhoto(plotId: string, file: Blob): Promise<Result<PlotPhoto>> {
  const config = getConfig();
  const form = new FormData();
  form.set("file", file);
  const url = `${config.registryUrl}/v1/plots/${encodeURIComponent(plotId)}/photo`;
  return postForm<PlotPhoto>("registry-service", url, form, UPLOAD_TIMEOUT_SECONDS);
}

/**
 * The plot's photo, as an answer for the browser, always with `Cache-Control: no-store`:
 * the image stream on 200, the registry's status with no body otherwise (404: no plot or
 * no photo), and 503 if the registry did not answer.
 */
export async function fetchPlotPhoto(plotId: string): Promise<Response> {
  const config = getConfig();
  const url = `${config.registryUrl}/v1/plots/${encodeURIComponent(plotId)}/photo`;
  const answer = await getStream(url, config.registryTimeoutSeconds);
  const headers = new Headers({ "Cache-Control": "no-store" });
  if (answer === null) {
    return new Response(null, { status: 503, headers });
  }
  if (!answer.ok) {
    await answer.body?.cancel();
    return new Response(null, { status: answer.status, headers });
  }
  headers.set("Content-Type", answer.headers.get("Content-Type") ?? "application/octet-stream");
  return new Response(answer.body, { status: 200, headers });
}
