"use client";

import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { User } from "@/lib/types";
import { BrandMark } from "./NavBar";

function humanizeAuthError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 0 || err.status === 502 || err.status === 503 || err.status === 504) {
      return "The server is waking up (free-tier cold start). Please wait a few seconds and try again.";
    }
    if (err.status >= 500) {
      return "Service temporarily unavailable. Please try again in a moment.";
    }
    return err.message;
  }
  return "Unable to sign in. Please check your connection and try again.";
}

export function LoginFormFields({
  onLogin,
  idPrefix = "login",
  autoFocusEmail = false,
  demoEnabled = false,
}: {
  onLogin: (user: User) => void;
  idPrefix?: string;
  autoFocusEmail?: boolean;
  demoEnabled?: boolean;
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);

  async function handleDemo() {
    setError(null);
    setDemoLoading(true);
    try {
      const user = await api.startDemo();
      onLogin(user);
    } catch (err) {
      setError(humanizeAuthError(err));
    } finally {
      setDemoLoading(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const user = await api.login(email.trim(), password);
      onLogin(user);
    } catch (err) {
      setError(humanizeAuthError(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div>
        <label
          htmlFor={`${idPrefix}-email`}
          className="mb-1.5 block text-xs font-medium text-[#111111]"
        >
          Email
        </label>
        <input
          id={`${idPrefix}-email`}
          type="email"
          required
          autoFocus={autoFocusEmail}
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@dellivery.example"
          className="min-h-[42px] w-full rounded-md border border-[#D4D4D4] bg-white px-3 py-2 text-sm text-[#111111] placeholder:text-[#737373] transition-colors focus:border-[#111111] focus:outline-none"
        />
      </div>
      <div>
        <label
          htmlFor={`${idPrefix}-password`}
          className="mb-1.5 block text-xs font-medium text-[#111111]"
        >
          Password
        </label>
        <div className="relative">
          <input
            id={`${idPrefix}-password`}
            type={showPassword ? "text" : "password"}
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="min-h-[42px] w-full rounded-md border border-[#D4D4D4] bg-white px-3 py-2 pr-14 text-sm text-[#111111] transition-colors focus:border-[#111111] focus:outline-none"
          />
          <button
            type="button"
            onClick={() => setShowPassword((v) => !v)}
            aria-label={showPassword ? "Hide password" : "Show password"}
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-2 py-1 text-xs font-medium text-[#525252] hover:text-[#111111]"
          >
            {showPassword ? "Hide" : "Show"}
          </button>
        </div>
      </div>
      {error && (
        <p
          role="alert"
          className="rounded-md border border-[#991B1B]/30 bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]"
        >
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={loading || demoLoading}
        className="min-h-[44px] w-full rounded-md bg-[#111111] py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#262626] disabled:opacity-60"
      >
        {loading ? "Signing in..." : "Sign in"}
      </button>
      {demoEnabled && (
        <div className="space-y-2 border-t border-[#E5E5E5] pt-4">
          <button
            type="button"
            disabled={loading || demoLoading}
            onClick={() => void handleDemo()}
            className="min-h-[42px] w-full rounded-md border border-[#111111] bg-white py-2 text-sm font-medium text-[#111111] transition-colors hover:bg-[#FAFAFA] disabled:opacity-60"
          >
            {demoLoading ? "Starting demo..." : "Try demo"}
          </button>
          <p className="text-center text-[11px] text-[#666666]">
            One-click isolated sandbox · No signup required
          </p>
        </div>
      )}
    </form>
  );
}

export function LoginForm({ onLogin }: { onLogin: (user: User) => void }) {
  const [demoEnabled, setDemoEnabled] = useState(false);

  useEffect(() => {
    api
      .authConfig()
      .then((cfg) => setDemoEnabled(Boolean(cfg.demo_enabled)))
      .catch(() => setDemoEnabled(false));
  }, []);

  return (
    <main
      id="main-content"
      className="flex min-h-screen items-center justify-center bg-white px-4 py-12"
    >
      <div className="animate-subtle-in w-full max-w-sm rounded-lg border border-[#E5E5E5] bg-white p-8">
        <div className="mb-6 flex items-center gap-2.5">
          <BrandMark />
          <span className="text-sm font-semibold tracking-tight text-[#111111]">
            Dellivery NDR Rescue
          </span>
        </div>
        <h1 className="font-serif text-3xl font-normal tracking-tight text-[#111111]">
          Sign in
        </h1>
        <p className="mb-6 mt-1.5 text-sm text-[#525252]">
          Access the operations console and brand guardrails.
        </p>
        <LoginFormFields
          onLogin={onLogin}
          idPrefix="standalone-login"
          demoEnabled={demoEnabled}
        />
      </div>
    </main>
  );
}
