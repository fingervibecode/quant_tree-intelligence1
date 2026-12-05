"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

export interface ApiState<T> {
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  /** true when data is from an earlier successful load and the latest refresh failed */
  stale: boolean;
  updatedAt: number | undefined;
  reload: () => void;
}

/**
 * Fetch + optional polling. Keeps last good data on failure but flags it `stale` so the UI never presents
 * it as current. Polls pause while the tab is hidden; in-flight requests are aborted on unmount.
 */
export function useApi<T>(path: string | null, pollMs?: number, timeoutMs?: number): ApiState<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError>();
  const [loading, setLoading] = useState<boolean>(!!path);
  const [updatedAt, setUpdatedAt] = useState<number>();
  const [tick, setTick] = useState(0);
  const inflight = useRef<AbortController | null>(null);
  const reload = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    setData(undefined);
    setError(undefined);
    setUpdatedAt(undefined);
  }, [path]);

  useEffect(() => {
    if (!path) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    const run = async () => {
      inflight.current?.abort();
      const ctrl = new AbortController();
      inflight.current = ctrl;
      setLoading(true);
      try {
        const d = await api<T>(path, { signal: ctrl.signal, timeoutMs });
        if (!cancelled) {
          setData(d);
          setError(undefined);
          setUpdatedAt(Date.now());
        }
      } catch (e) {
        if (!cancelled && !(e instanceof ApiError && e.message === "aborted")) {
          setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    run();
    let timer: ReturnType<typeof setInterval> | undefined;
    if (pollMs) {
      timer = setInterval(() => {
        if (typeof document === "undefined" || document.visibilityState === "visible") run();
      }, pollMs);
    }
    return () => {
      cancelled = true;
      if (timer) clearInterval(timer);
      inflight.current?.abort();
    };
  }, [path, pollMs, timeoutMs, tick]);

  return { data, error, loading, stale: !!error && data !== undefined, updatedAt, reload };
}
