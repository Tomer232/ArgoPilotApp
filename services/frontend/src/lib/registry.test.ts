// Tests for the registry calls: each one asks the right url.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  fetchPlotPhoto,
  getPlot,
  listCrops,
  listEmitters,
  listFarms,
  listPlots,
  listSoils,
  UPLOAD_TIMEOUT_SECONDS,
  uploadPlotPhoto,
} from "./registry";

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.stubEnv("REGISTRY_URL", "http://registry");
  vi.stubEnv("WEATHER_URL", "http://weather");
  vi.stubEnv("PLANNER_URL", "http://planner");
  vi.stubEnv("REGISTRY_TIMEOUT_SECONDS", "2");
  vi.stubEnv("PLANNER_TIMEOUT_SECONDS", "2");
  vi.stubEnv("HEALTH_TIMEOUT_SECONDS", "1");
  fetchMock = vi.fn().mockImplementation(async () => new Response('[{"id":"a"}]', { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("registry calls", () => {
  it.each([
    ["listFarms", listFarms, "http://registry/v1/farms"],
    ["listCrops", listCrops, "http://registry/v1/crops"],
    ["listSoils", listSoils, "http://registry/v1/soils"],
    ["listEmitters", listEmitters, "http://registry/v1/emitters"],
    ["listPlots", listPlots, "http://registry/v1/plots"],
  ])("%s asks %s", async (_name, call, url) => {
    const result = await call();
    expect(result).toEqual({ ok: true, data: [{ id: "a" }] });
    expect(fetchMock.mock.calls[0][0]).toBe(url);
  });

  it("getPlot encodes the id into the url", async () => {
    await getPlot("a b/c");
    expect(fetchMock.mock.calls[0][0]).toBe("http://registry/v1/plots/a%20b%2Fc");
  });
});

describe("uploadPlotPhoto", () => {
  it("POSTs the file as the multipart field `file` to the plot's photo url", async () => {
    const photo = { plot_id: "p", key: "f/p/photo", content_type: "image/png" };
    fetchMock.mockResolvedValue(new Response(JSON.stringify(photo), { status: 201 }));
    const file = new Blob(["png"], { type: "image/png" });
    const result = await uploadPlotPhoto("a b", file);
    expect(result).toEqual({ ok: true, data: photo });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://registry/v1/plots/a%20b/photo");
    expect(init.method).toBe("POST");
    expect(await (init.body as FormData).get("file")).toBeInstanceOf(Blob);
  });
});

describe("fetchPlotPhoto", () => {
  it("streams the photo with its type and no caching", async () => {
    fetchMock.mockResolvedValue(new Response("jpeg bytes", { status: 200, headers: { "Content-Type": "image/jpeg" } }));
    const answer = await fetchPlotPhoto("a b");
    expect(fetchMock.mock.calls[0][0]).toBe("http://registry/v1/plots/a%20b/photo");
    expect(answer.status).toBe(200);
    expect(answer.headers.get("Content-Type")).toBe("image/jpeg");
    expect(answer.headers.get("Cache-Control")).toBe("no-store");
    expect(await answer.text()).toBe("jpeg bytes");
  });

  it("falls back to a generic type when the registry sends none", async () => {
    const body = new Response(new Blob(["x"])).body;
    fetchMock.mockResolvedValue(new Response(body, { status: 200 }));
    const answer = await fetchPlotPhoto("p");
    expect(answer.headers.get("Content-Type")).toBe("application/octet-stream");
  });

  it.each([404, 503])("passes the registry's %s on, with no body", async (status) => {
    fetchMock.mockResolvedValue(new Response('{"detail":"x"}', { status }));
    const answer = await fetchPlotPhoto("p");
    expect(answer.status).toBe(status);
    expect(answer.headers.get("Cache-Control")).toBe("no-store");
    expect(await answer.text()).toBe("");
  });

  it("answers 503 when the registry is not reachable", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    const answer = await fetchPlotPhoto("p");
    expect(answer.status).toBe(503);
    expect(answer.headers.get("Cache-Control")).toBe("no-store");
  });
});

describe("photo timeouts and contract", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("gives an upload the 20 s upload timeout, not the 2 s registry one", async () => {
    const timeout = vi.spyOn(AbortSignal, "timeout");
    fetchMock.mockResolvedValue(new Response("{}", { status: 201 }));
    await uploadPlotPhoto("p", new Blob(["x"], { type: "image/png" }));
    expect(UPLOAD_TIMEOUT_SECONDS).toBe(20);
    expect(timeout).toHaveBeenCalledWith(20_000);
  });

  it("keeps the file's type in the form, so the registry can check it", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 201 }));
    await uploadPlotPhoto("p", new Blob(["x"], { type: "image/webp" }));
    const sent = (fetchMock.mock.calls[0][1].body as FormData).get("file") as Blob;
    expect(sent.type).toBe("image/webp");
  });

  it("passes the registry's 503 problem on to the caller", async () => {
    const problem = '{"detail":"Photo storage unavailable","code":"UNAVAILABLE"}';
    fetchMock.mockResolvedValue(new Response(problem, { status: 503 }));
    const result = await uploadPlotPhoto("p", new Blob(["x"]));
    expect(result).toEqual({
      ok: false,
      problem: { status: 503, code: "UNAVAILABLE", detail: "Photo storage unavailable" },
    });
  });

  it("asks the registry for the photo with no query (the registry 422s the page's ?v=)", async () => {
    fetchMock.mockResolvedValue(new Response("x", { status: 200 }));
    await fetchPlotPhoto("p");
    expect(fetchMock.mock.calls[0][0]).toBe("http://registry/v1/plots/p/photo");
  });

  it("answers 503 when the registry hangs past the 2 s registry timeout", async () => {
    vi.useFakeTimers();
    // A fetch that never answers, except by failing when it is aborted.
    fetchMock.mockImplementation(
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new Error("aborted")))),
    );
    const pending = fetchPlotPhoto("p");
    await vi.advanceTimersByTimeAsync(2000);
    expect((await pending).status).toBe(503);
  });
});
