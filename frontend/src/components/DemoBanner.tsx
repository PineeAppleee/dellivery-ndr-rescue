"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { User } from "@/lib/types";

export function DemoBanner({
  user,
  onReset,
  onExit,
}: {
  user: User;
  onReset: () => void | Promise<void>;
  onExit: () => void | Promise<void>;
}) {
  const [resetting, setResetting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (user.role !== "demo" && !user.is_demo) return null;

  async function handleReset() {
    setResetting(true);
    setError(null);
    try {
      await api.resetDemo();
      await onReset();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reset demo data");
    } finally {
      setResetting(false);
    }
  }

  return (
    <div
      role="status"
      className="border-b border-[#111111] bg-[#FAFAFA]"
    >
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-2 text-xs sm:px-6">
        <div className="flex flex-wrap items-center gap-2 text-[#111111]">
          <span className="rounded border border-[#111111] bg-[#111111] px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-wider text-white">
            Demo mode
          </span>
          <span className="text-[#525252]">
            Isolated sample workspace · Simulated TMS writes · No real customer data
          </span>
          {error && <span className="text-[#991B1B]">{error}</span>}
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={resetting}
            onClick={() => void handleReset()}
            className="min-h-[28px] rounded border border-[#D4D4D4] bg-white px-2.5 py-1 text-[11px] font-medium text-[#111111] transition-colors hover:border-[#111111] disabled:opacity-50"
          >
            {resetting ? "Resetting..." : "Reset demo"}
          </button>
          <button
            type="button"
            onClick={() => void onExit()}
            className="min-h-[28px] rounded border border-[#D4D4D4] bg-white px-2.5 py-1 text-[11px] font-medium text-[#525252] transition-colors hover:border-[#111111] hover:text-[#111111]"
          >
            Exit demo
          </button>
        </div>
      </div>
    </div>
  );
}
