import { describe, expect, it, vi } from "vitest";
import { api, ApiError, post } from "./api";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn().mockResolvedValue(new Response(typeof body === "string" ? body : JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("api client", () => {
  it("returns parsed JSON on success", async () => {
    mockFetch(200, { ok: 1 });
    await expect(api("/x")).resolves.toEqual({ ok: 1 });
  });

  it("surfaces the backend's detail message with the status", async () => {
    mockFetch(503, { detail: "all providers failed" });
    const err = await api("/x").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(503);
    expect(err.message).toBe("all providers failed");
  });

  it("handles structured details and non-JSON bodies", async () => {
    mockFetch(400, { detail: { detail: "bad", reason: "why" } });
    expect((await api("/x").catch((e) => e)).message).toBe("bad: why");
    mockFetch(502, "<html>gateway</html>");
    expect((await api("/x").catch((e) => e)).message).toBe("Request failed (HTTP 502)");
  });

  it("reports network failure as status 0 (backend offline)", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = await api("/x").catch((e) => e);
    expect(err.status).toBe(0);
    expect(err.message).toBe("Backend unreachable");
  });

  it("sends JSON bodies on POST", async () => {
    const fn = mockFetch(200, {});
    await post("/paper/spot", { asset: "BTC" });
    const [, init] = fn.mock.calls[0];
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ asset: "BTC" });
  });
});
