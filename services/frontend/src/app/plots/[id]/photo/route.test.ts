// Tests for the photo route handler: it passes the plot id from the address to fetchPlotPhoto
// and returns that answer as it is. fetchPlotPhoto itself is tested in src/lib/registry.test.ts.
import type { NextRequest } from "next/server";
import { describe, expect, it, vi } from "vitest";
import { fetchPlotPhoto } from "@/lib/registry";
import { GET } from "./route";

vi.mock("@/lib/registry", () => ({ fetchPlotPhoto: vi.fn() }));

describe("GET /plots/{id}/photo", () => {
  it("answers with the registry photo for the id in the address", async () => {
    const answer = new Response("jpeg", { status: 200 });
    vi.mocked(fetchPlotPhoto).mockResolvedValue(answer);
    const request = new Request("http://site/plots/a%20b/photo?v=1") as NextRequest;
    const response = await GET(request, { params: Promise.resolve({ id: "a b" }) });
    expect(fetchPlotPhoto).toHaveBeenCalledWith("a b");
    expect(response).toBe(answer);
  });
});
