"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { LoginForm } from "@/components/LoginForm";
import { MetricsCards } from "@/components/MetricsCards";
import { NavBar } from "@/components/NavBar";
import { LangBadge, StatusBadge, formatReason, formatTime } from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import type { ConversationListItem, Metrics, User } from "@/lib/types";

export default function ConsoleHomePage() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);

  const [items, setItems] = useState<ConversationListItem[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);

  const [stateFilter, setStateFilter] = useState("");
  const [langFilter, setLangFilter] = useState("");
  const [reasonFilter, setReasonFilter] = useState("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const loadData = useCallback(async () => {
    if (!user) return;
    setLoading(true);
    try {
      const [convRes, metricsRes] = await Promise.all([
        api.listConversations({
          state: stateFilter,
          language: langFilter,
          reason_code: reasonFilter,
          q: query,
          limit: "100",
        }),
        api.getMetrics(),
      ]);
      setItems(convRes.items);
      setMetrics(metricsRes);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setUser(null);
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load data");
    } finally {
      setLoading(false);
    }
  }, [user, stateFilter, langFilter, reasonFilter, query]);

  useEffect(() => {
    if (!user) return;
    void loadData();
  }, [user, loadData]);

  useEffect(() => {
    if (!user || !autoRefresh) return;
    const timer = setInterval(() => {
      void loadData();
    }, 5000);
    return () => clearInterval(timer);
  }, [user, autoRefresh, loadData]);

  async function handleLogout() {
    await api.logout().catch(() => {});
    setUser(null);
    setItems([]);
    setMetrics(null);
  }

  if (!authChecked) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading...
      </main>
    );
  }

  if (!user) {
    return <LoginForm onLogin={setUser} />;
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <NavBar user={user} onLogout={handleLogout} />
      <main className="mx-auto max-w-7xl space-y-5 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-slate-900">NDR Operations Console</h1>
            <p className="text-xs text-slate-500">
              Live COD rescue conversations, outcomes, and estimated cost per rescue.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <label className="flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
                className="rounded border-slate-300"
              />
              Auto-refresh (5s)
            </label>
            <button
              type="button"
              onClick={() => void loadData()}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              {loading ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        </div>

        <MetricsCards metrics={metrics} />

        <section className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex flex-wrap items-center gap-2.5 border-b border-slate-200 p-4">
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search AWB..."
              className="w-48 rounded-lg border border-slate-300 px-3 py-1.5 text-sm outline-none focus:border-slate-900"
            />
            <select
              value={stateFilter}
              onChange={(e) => setStateFilter(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-700"
            >
              <option value="">All states</option>
              <option value="open">Open</option>
              <option value="awaiting_confirmation">Awaiting Yes</option>
              <option value="writing">Writing</option>
              <option value="rescued">Rescued</option>
              <option value="rto">RTO</option>
              <option value="human">Human</option>
              <option value="opted_out">Opted out</option>
              <option value="closed_abuse">Closed (abuse)</option>
            </select>
            <select
              value={langFilter}
              onChange={(e) => setLangFilter(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-700"
            >
              <option value="">All languages</option>
              <option value="en">English</option>
              <option value="hinglish">Hinglish</option>
              <option value="hi">Hindi</option>
              <option value="ta">Tamil</option>
            </select>
            <select
              value={reasonFilter}
              onChange={(e) => setReasonFilter(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-700"
            >
              <option value="">All reasons</option>
              <option value="CUSTOMER_NOT_REACHABLE">Not reachable</option>
              <option value="ADDRESS_ISSUE">Address issue</option>
              <option value="FUTURE_DELIVERY_REQUESTED">Future delivery</option>
              <option value="CUSTOMER_REFUSED">Refused</option>
              <option value="COD_NOT_READY">COD not ready</option>
            </select>
            <span className="ml-auto text-xs text-slate-500">{items.length} shown</span>
          </div>

          {error && (
            <div className="border-b border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">AWB</th>
                  <th className="px-4 py-2.5">Brand</th>
                  <th className="px-4 py-2.5">Reason</th>
                  <th className="px-4 py-2.5">Lang</th>
                  <th className="px-4 py-2.5">COD</th>
                  <th className="px-4 py-2.5">State</th>
                  <th className="px-4 py-2.5">Outcome</th>
                  <th className="px-4 py-2.5">Updated</th>
                  <th className="px-4 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-10 text-center text-sm text-slate-500">
                      No conversations yet. Ingest NDRs via webhook, poller, or{" "}
                      <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs">
                        POST /api/eval/conversations
                      </code>
                      .
                    </td>
                  </tr>
                ) : (
                  items.map((row) => (
                    <tr key={row.id} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3 font-mono text-xs font-medium text-slate-900">
                        <Link href={`/conversations/${row.id}`} className="hover:underline">
                          {row.awb}
                        </Link>
                        {row.unresolved_reason && (
                          <p className="mt-0.5 font-sans text-[11px] font-normal text-rose-600">
                            {row.unresolved_reason}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-700">{row.brand || "—"}</td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {formatReason(row.reason_code)}
                      </td>
                      <td className="px-4 py-3">
                        <LangBadge lang={row.language} />
                      </td>
                      <td className="px-4 py-3 tabular-nums text-slate-700">₹{row.cod_amount}</td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-1.5">
                          <StatusBadge value={row.state} />
                          {row.human_takeover && (
                            <span className="rounded bg-orange-100 px-1.5 py-0.5 text-[10px] font-medium text-orange-800">
                              Desk
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {row.outcome_action ? formatReason(row.outcome_action) : "—"}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-500">
                        {formatTime(row.updated_at)}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-2">
                          <Link
                            href={`/conversations/${row.id}`}
                            className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800"
                          >
                            Open
                          </Link>
                          <Link
                            href={`/chat/${row.chat_token}`}
                            target="_blank"
                            className="rounded-md border border-slate-300 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50"
                          >
                            Chat
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
