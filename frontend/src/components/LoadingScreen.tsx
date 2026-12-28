"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, isWakeableError } from "@/lib/api";
import type { User } from "@/lib/types";

export function useAuthSession() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;

    async function check() {
      setAuthError(null);
      try {
        const u = await api.me(15_000);
        if (!cancelled) {
          setUser(u);
          setAuthChecked(true);
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) {
          setUser(null);
          setAuthChecked(true);
          return;
        }
        if (isWakeableError(err)) {
          // One quiet retry gives a sleeping free-tier Render instance time to spin up.
          await new Promise<void>((resolve) => {
            retryTimer = setTimeout(resolve, 2000);
          });
          if (cancelled) return;
          try {
            const u = await api.me(25_000);
            if (!cancelled) {
              setUser(u);
              setAuthChecked(true);
            }
          } catch (retryErr) {
            if (cancelled) return;
            if (retryErr instanceof ApiError && retryErr.status === 401) {
              setUser(null);
              setAuthChecked(true);
              return;
            }
            setAuthError(
              "The server is still waking up or unreachable. Please retry in a moment."
            );
          }
          return;
        }
        setUser(null);
        setAuthChecked(true);
      }
    }

    void check();
    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
    };
  }, [attempt]);

  const retryAuth = useCallback(() => {
    setAuthChecked(false);
    setAuthError(null);
    setAttempt((n) => n + 1);
  }, []);

  const skipAuthCheck = useCallback(() => {
    setAuthError(null);
    setAuthChecked(true);
  }, []);

  return { user, setUser, authChecked, authError, retryAuth, skipAuthCheck };
}

export function LoadingScreen({
  error,
  onRetry,
  onSkip,
  skipLabel = "Continue to home",
}: {
  error?: string | null;
  onRetry?: () => void;
  onSkip?: () => void;
  skipLabel?: string;
}) {
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    if (error) return;
    const t = setTimeout(() => setSlow(true), 3000);
    return () => clearTimeout(t);
  }, [error]);

  return (
    <main
      id="main-content"
      className="flex min-h-screen items-center justify-center bg-white px-4"
    >
      <div
        role={error ? "alert" : "status"}
        className="w-full max-w-sm rounded-lg border border-[#E5E5E5] bg-white p-6 text-center"
      >
        {error ? (
          <>
            <p className="font-mono text-xs font-medium uppercase tracking-wider text-[#991B1B]">
              Server waking up
            </p>
            <p className="mt-2 text-sm leading-relaxed text-[#525252]">{error}</p>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
              {onRetry && (
                <button
                  type="button"
                  onClick={onRetry}
                  className="min-h-[38px] rounded-md bg-[#111111] px-4 py-1.5 text-xs font-medium text-white transition-colors hover:bg-[#262626]"
                >
                  Retry
                </button>
              )}
              {onSkip && (
                <button
                  type="button"
                  onClick={onSkip}
                  className="min-h-[38px] rounded-md border border-[#D4D4D4] bg-white px-4 py-1.5 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111]"
                >
                  {skipLabel}
                </button>
              )}
            </div>
          </>
        ) : (
          <>
            <p className="font-mono text-xs text-[#525252] motion-safe:animate-pulse">
              {slow ? "Waking up server..." : "Loading..."}
            </p>
            {slow && (
              <>
                <p className="mt-2 text-xs leading-relaxed text-[#666666]">
                  Free-tier hosting sleeps when idle and can take 30–60 seconds to wake up.
                </p>
                {onSkip && (
                  <button
                    type="button"
                    onClick={onSkip}
                    className="mt-4 min-h-[34px] rounded-md border border-[#D4D4D4] bg-white px-3.5 py-1 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111]"
                  >
                    {skipLabel}
                  </button>
                )}
              </>
            )}
          </>
        )}
      </div>
    </main>
  );
}
