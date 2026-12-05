export const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail?: unknown,
  ) {
    super(message);
  }
}

function messageFrom(status: number, body: unknown): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (d && typeof d === "object") {
      const o = d as Record<string, unknown>;
      const parts = [o.detail, o.reason].filter((x) => typeof x === "string");
      if (parts.length) return parts.join(": ");
    }
  }
  if (status === 0) return "Backend unreachable";
  return `Request failed (HTTP ${status})`;
}

export async function api<T>(path: string, init?: RequestInit & { timeoutMs?: number }): Promise<T> {
  const ctrl = new AbortController();
  const timeout = setTimeout(() => ctrl.abort(), init?.timeoutMs ?? 30000);
  const signal = init?.signal;
  if (signal) signal.addEventListener("abort", () => ctrl.abort(), { once: true });
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      signal: ctrl.signal,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
    });
  } catch (e) {
    clearTimeout(timeout);
    if ((e as Error).name === "AbortError" && !signal?.aborted) throw new ApiError(0, "Request timed out");
    throw new ApiError(0, (e as Error).name === "AbortError" ? "aborted" : "Backend unreachable");
  }
  clearTimeout(timeout);
  let body: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!res.ok) throw new ApiError(res.status, messageFrom(res.status, body), body);
  return body as T;
}

export const post = <T,>(path: string, data?: unknown, timeoutMs?: number) =>
  api<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data), timeoutMs });
export const put = <T,>(path: string, data: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(data) });
export const del = <T,>(path: string) => api<T>(path, { method: "DELETE" });
