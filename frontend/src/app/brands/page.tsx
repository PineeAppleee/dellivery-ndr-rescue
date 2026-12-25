"use client";

import { useCallback, useEffect, useState } from "react";
import { LoginForm } from "@/components/LoginForm";
import { NavBar } from "@/components/NavBar";
import { api, ApiError } from "@/lib/api";
import type { BrandConfig, User } from "@/lib/types";

const ALL_ACTIONS = ["reattempt", "address_update", "prepaid", "rto"];
const ALL_LANGS = ["en", "hinglish", "hi", "ta"];

export default function BrandsPage() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [brands, setBrands] = useState<BrandConfig[]>([]);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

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
      setBrands(await api.listBrands());
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) setUser(null);
    }
  }, [user]);

  useEffect(() => {
    void load();
  }, [load]);

  function toggleValue(list: string[], val: string): string[] {
    return list.includes(val) ? list.filter((x) => x !== val) : [...list, val];
  }

  async function saveBrand(b: BrandConfig) {
    setSavingId(b.id);
    setMessage(null);
    try {
      await api.updateBrand(b.id, {
        tone: b.tone,
        allowed_actions: b.allowed_actions,
        languages: b.languages,
      });
      setMessage(`Saved ${b.name}`);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSavingId(null);
    }
  }

  if (!authChecked) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading...
      </main>
    );
  }
  if (!user) return <LoginForm onLogin={setUser} />;

  const isAdmin = user.role === "admin";

  return (
    <div className="min-h-screen bg-slate-50">
      <NavBar
        user={user}
        onLogout={async () => {
          await api.logout().catch(() => {});
          setUser(null);
        }}
      />
      <main className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Brand Guardrails & Tone</h1>
          <p className="text-xs text-slate-500">
            Configure tone, allowed actions, and supported languages per brand.
            {!isAdmin && " (Read-only for agent role.)"}
          </p>
        </div>

        {message && (
          <div className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-xs text-slate-700">
            {message}
          </div>
        )}

        {brands.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
            Brands appear automatically once their first NDR is ingested.
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {brands.map((b) => (
              <div
                key={b.id}
                className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div className="flex items-center justify-between">
                  <h2 className="font-semibold text-slate-900">{b.name}</h2>
                  {isAdmin && (
                    <button
                      type="button"
                      disabled={savingId === b.id}
                      onClick={() => void saveBrand(b)}
                      className="rounded-md bg-slate-900 px-3 py-1 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                    >
                      {savingId === b.id ? "Saving..." : "Save"}
                    </button>
                  )}
                </div>
                <div>
                  <label className="text-[11px] font-medium text-slate-500">Tone</label>
                  <select
                    disabled={!isAdmin}
                    value={b.tone}
                    onChange={(e) =>
                      setBrands((prev) =>
                        prev.map((x) => (x.id === b.id ? { ...x, tone: e.target.value } : x))
                      )
                    }
                    className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm disabled:bg-slate-100"
                  >
                    <option value="warm_concise">Warm & concise</option>
                    <option value="formal">Formal</option>
                    <option value="friendly">Friendly</option>
                  </select>
                </div>
                <div>
                  <p className="text-[11px] font-medium text-slate-500">Allowed actions</p>
                  <div className="mt-1 flex flex-wrap gap-2">
                    {ALL_ACTIONS.map((a) => (
                      <label
                        key={a}
                        className="flex cursor-pointer items-center gap-1.5 rounded border border-slate-200 px-2 py-1 text-xs"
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
                        />
                        {a.replace(/_/g, " ")}
                      </label>
                    ))}
                  </div>
                </div>
                <div>
                  <p className="text-[11px] font-medium text-slate-500">Languages</p>
                  <div className="mt-1 flex flex-wrap gap-2">
                    {ALL_LANGS.map((l) => (
                      <label
                        key={l}
                        className="flex cursor-pointer items-center gap-1.5 rounded border border-slate-200 px-2 py-1 text-xs uppercase"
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
                        />
                        {l}
                      </label>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
