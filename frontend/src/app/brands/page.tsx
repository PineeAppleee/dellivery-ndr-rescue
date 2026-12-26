"use client";

import { useCallback, useEffect, useState } from "react";
import { DemoBanner } from "@/components/DemoBanner";
import { LoginForm } from "@/components/LoginForm";
import { NavBar } from "@/components/NavBar";
import { formatAction, formatLang } from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import type { BrandConfig, User } from "@/lib/types";

const ALL_ACTIONS = ["reattempt", "address_update", "prepaid", "rto"];
const ALL_LANGS = ["en", "hinglish", "hi", "ta"];

function serializeBrand(b: BrandConfig): string {
  return JSON.stringify({
    tone: b.tone,
    allowed_actions: [...b.allowed_actions].sort((x, y) => x.localeCompare(y)),
    languages: [...b.languages].sort((x, y) => x.localeCompare(y)),
  });
}

export default function BrandsPage() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [brands, setBrands] = useState<BrandConfig[]>([]);
  const [snapshots, setSnapshots] = useState<Record<string, string>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const load = useCallback(async () => {
    if (!user) return;
    try {
      const data = await api.listBrands();
      setBrands(data);
      const nextSnaps: Record<string, string> = {};
      for (const b of data) {
        nextSnaps[b.id] = serializeBrand(b);
      }
      setSnapshots(nextSnaps);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setUser(null);
        return;
      }
      setMessage({
        kind: "error",
        text: err instanceof Error ? err.message : "Failed to load brands",
      });
    }
  }, [user]);

  useEffect(() => {
    void load();
  }, [load]);

  function toggleValue(list: string[], val: string): string[] {
    return list.includes(val) ? list.filter((x) => x !== val) : [...list, val];
  }

  async function saveBrand(b: BrandConfig) {
    if (b.allowed_actions.length === 0) {
      setMessage({ kind: "error", text: `Select at least one action for ${b.name}` });
      return;
    }
    if (b.languages.length === 0) {
      setMessage({ kind: "error", text: `Select at least one language for ${b.name}` });
      return;
    }
    setSavingId(b.id);
    setMessage(null);
    try {
      await api.updateBrand(b.id, {
        tone: b.tone,
        allowed_actions: b.allowed_actions,
        languages: b.languages,
      });
      setSnapshots((prev) => ({ ...prev, [b.id]: serializeBrand(b) }));
      setMessage({ kind: "ok", text: `Saved ${b.name}` });
    } catch (err) {
      setMessage({ kind: "error", text: err instanceof Error ? err.message : "Save failed" });
    } finally {
      setSavingId(null);
    }
  }

  if (!authChecked) {
    return (
      <main
        id="main-content"
        className="flex min-h-screen items-center justify-center bg-white font-mono text-xs text-[#666666]"
      >
        Loading...
      </main>
    );
  }
  if (!user) return <LoginForm onLogin={setUser} />;

  const isAdmin = user.role === "admin";

  return (
    <div className="min-h-screen bg-white">
      <NavBar
        user={user}
        onLogout={async () => {
          await api.logout().catch(() => {});
          setUser(null);
        }}
      />
      <DemoBanner
        user={user}
        onReset={() => load()}
        onExit={async () => {
          await api.logout().catch(() => {});
          setUser(null);
        }}
      />
      <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6">
        <div className="border-b border-[#E5E5E5] pb-5">
          <h1 className="font-serif text-3xl font-normal tracking-tight text-[#111111]">
            Brand Guardrails & Tone
          </h1>
          <p className="mt-1 text-sm text-[#525252]">
            Configure tone, allowed actions, and supported languages per brand.
            {!isAdmin && " Read-only for agent role."}
          </p>
        </div>

        {message && (
          <div
            role={message.kind === "error" ? "alert" : "status"}
            className={`rounded-md border px-4 py-2.5 text-xs ${
              message.kind === "error"
                ? "border-[#991B1B]/30 bg-[#FEF2F2] text-[#991B1B]"
                : "border-[#166534]/30 bg-[#F0FDF4] text-[#166534]"
            }`}
          >
            {message.text}
          </div>
        )}

        {brands.length === 0 ? (
          <div className="rounded-lg border border-[#E5E5E5] bg-white p-12 text-center text-sm text-[#525252]">
            Brands appear automatically once their first NDR is ingested.
          </div>
        ) : (
          <div className="divide-y divide-[#E5E5E5] overflow-hidden rounded-lg border border-[#E5E5E5] bg-white">
            {brands.map((b) => {
              const isDirty = snapshots[b.id] !== undefined && serializeBrand(b) !== snapshots[b.id];
              return (
                <section
                  key={b.id}
                  aria-label={`${b.name} configuration`}
                  className="grid gap-5 p-5 lg:grid-cols-[180px_180px_1fr_1fr_auto] lg:items-start lg:gap-6"
                >
                  <div>
                    <h2 className="font-serif text-xl font-normal text-[#111111]">{b.name}</h2>
                    {isDirty && (
                      <p className="mt-1 font-mono text-[10px] uppercase tracking-wider text-[#92400E]">
                        Unsaved changes
                      </p>
                    )}
                  </div>

                  <div>
                    <label
                      htmlFor={`tone-${b.id}`}
                      className="block font-mono text-[11px] uppercase tracking-wider text-[#666666]"
                    >
                      Tone
                    </label>
                    <select
                      id={`tone-${b.id}`}
                      disabled={!isAdmin}
                      value={b.tone}
                      onChange={(e) =>
                        setBrands((prev) =>
                          prev.map((x) => (x.id === b.id ? { ...x, tone: e.target.value } : x))
                        )
                      }
                      className="mt-2 min-h-[38px] w-full rounded-md border border-[#D4D4D4] bg-white px-2.5 py-1.5 text-xs text-[#111111] focus:border-[#111111] focus:outline-none disabled:bg-[#FAFAFA] disabled:text-[#666666]"
                    >
                      <option value="warm_concise">Warm & concise</option>
                      <option value="formal">Formal</option>
                      <option value="friendly">Friendly</option>
                    </select>
                  </div>

                  <fieldset>
                    <legend className="font-mono text-[11px] uppercase tracking-wider text-[#666666]">
                      Allowed actions
                    </legend>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {ALL_ACTIONS.map((a) => (
                        <label
                          key={a}
                          className={`inline-flex min-h-[34px] items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs transition-colors ${
                            b.allowed_actions.includes(a)
                              ? "border-[#111111] bg-[#FAFAFA] text-[#111111]"
                              : "border-[#E5E5E5] bg-white text-[#666666]"
                          } ${isAdmin ? "cursor-pointer hover:border-[#111111]" : "cursor-default opacity-75"}`}
                        >
                          <input
                            type="checkbox"
                            disabled={!isAdmin}
                            checked={b.allowed_actions.includes(a)}
                            onChange={() =>
                              setBrands((prev) =>
                                prev.map((x) =>
                                  x.id === b.id
                                    ? { ...x, allowed_actions: toggleValue(x.allowed_actions, a) }
                                    : x
                                )
                              )
                            }
                            className="accent-[#111111]"
                          />
                          {formatAction(a)}
                        </label>
                      ))}
                    </div>
                  </fieldset>

                  <fieldset>
                    <legend className="font-mono text-[11px] uppercase tracking-wider text-[#666666]">
                      Languages
                    </legend>
                    <div className="mt-2 flex flex-wrap gap-2">
                      {ALL_LANGS.map((l) => (
                        <label
                          key={l}
                          className={`inline-flex min-h-[34px] items-center gap-1.5 rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                            b.languages.includes(l)
                              ? "border-[#111111] bg-[#FAFAFA] text-[#111111]"
                              : "border-[#E5E5E5] bg-white text-[#666666]"
                          } ${isAdmin ? "cursor-pointer hover:border-[#111111]" : "cursor-default opacity-75"}`}
                        >
                          <input
                            type="checkbox"
                            disabled={!isAdmin}
                            checked={b.languages.includes(l)}
                            onChange={() =>
                              setBrands((prev) =>
                                prev.map((x) =>
                                  x.id === b.id
                                    ? { ...x, languages: toggleValue(x.languages, l) }
                                    : x
                                )
                              )
                            }
                            className="accent-[#111111]"
                          />
                          {formatLang(l)}
                        </label>
                      ))}
                    </div>
                  </fieldset>

                  {isAdmin && (
                    <div className="lg:pt-6">
                      <button
                        type="button"
                        disabled={savingId === b.id || !isDirty}
                        onClick={() => void saveBrand(b)}
                        className={`min-h-[38px] rounded-md px-4 py-1.5 text-xs font-medium transition-colors ${
                          isDirty
                            ? "bg-[#111111] text-white hover:bg-[#262626]"
                            : "border border-[#E5E5E5] bg-white text-[#737373]"
                        } disabled:cursor-not-allowed disabled:opacity-70`}
                      >
                        {savingId === b.id ? "Saving..." : "Save"}
                      </button>
                    </div>
                  )}
                </section>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}
