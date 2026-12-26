"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { DemoBanner } from "@/components/DemoBanner";
import { Homepage } from "@/components/Homepage";
import { MetricsCards } from "@/components/MetricsCards";
import { NavBar } from "@/components/NavBar";
import {
  LangBadge,
  StatusBadge,
  formatAction,
  formatReason,
  formatTime,
} from "@/components/StatusBadge";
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
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const inFlightRef = useRef(false);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query), 250);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const loadData = useCallback(
    async (manual = false) => {
      if (!user || inFlightRef.current) return;
      inFlightRef.current = true;
      if (manual) setLoading(true);
      try {
        const [convRes, metricsRes] = await Promise.all([
          api.listConversations({
            state: stateFilter,
            language: langFilter,
            reason_code: reasonFilter,
            q: debouncedQuery,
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
        inFlightRef.current = false;
        if (manual) setLoading(false);
      }
    },
    [user, stateFilter, langFilter, reasonFilter, debouncedQuery]
  );

  useEffect(() => {
    if (!user) return;
    void loadData(true);
  }, [user, loadData]);

  useEffect(() => {
    if (!user || !autoRefresh) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadData(false);
      }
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
      <main
        id="main-content"
        className="flex min-h-screen items-center justify-center bg-white font-mono text-xs text-[#666666]"
      >
        Loading...
      </main>
    );
  }

  if (!user) {
    return <Homepage onLogin={setUser} />;
  }

  return (
    <div className="min-h-screen bg-white">
      <NavBar user={user} onLogout={handleLogout} />
      <DemoBanner user={user} onReset={() => loadData(true)} onExit={handleLogout} />
      <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[#E5E5E5] pb-5">
          <div>
            <h1 className="font-serif text-3xl font-normal tracking-tight text-[#111111]">
              NDR Operations Console
            </h1>
            <p className="mt-1 text-sm text-[#525252]">
              Live COD rescue conversations, outcomes, and estimated cost per rescue.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <label className="flex min-h-[36px] cursor-pointer items-center gap-2 rounded-md border border-[#E5E5E5] bg-white px-3 py-1.5 text-xs text-[#525252] transition-colors hover:border-[#A3A3A3]">
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
                className="rounded border-[#A3A3A3] accent-[#111111]"
              />
              Auto-refresh (5s)
            </label>
            <button
              type="button"
              onClick={() => void loadData(true)}
              className="min-h-[36px] rounded-md border border-[#D4D4D4] bg-white px-3 py-1.5 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111] hover:bg-[#FAFAFA]"
            >
              {loading ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        </div>

        <MetricsCards metrics={metrics} />

        <section
          aria-label="Conversations"
          className="overflow-hidden rounded-lg border border-[#E5E5E5] bg-white"
        >
          <div className="flex flex-wrap items-center gap-2.5 border-b border-[#E5E5E5] bg-[#FAFAFA] p-4">
            <input
              type="search"
              aria-label="Search by AWB"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search AWB..."
              className="min-h-[36px] w-full rounded-md border border-[#D4D4D4] bg-white px-3 py-1.5 font-mono text-xs text-[#111111] placeholder:font-sans placeholder:text-[#737373] focus:border-[#111111] focus:outline-none sm:w-52"
            />
            <select
              aria-label="Filter by state"
              value={stateFilter}
              onChange={(e) => setStateFilter(e.target.value)}
              className="min-h-[36px] rounded-md border border-[#D4D4D4] bg-white px-2.5 py-1.5 text-xs text-[#111111] focus:border-[#111111] focus:outline-none"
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
              aria-label="Filter by language"
              value={langFilter}
              onChange={(e) => setLangFilter(e.target.value)}
              className="min-h-[36px] rounded-md border border-[#D4D4D4] bg-white px-2.5 py-1.5 text-xs text-[#111111] focus:border-[#111111] focus:outline-none"
            >
              <option value="">All languages</option>
              <option value="en">English</option>
              <option value="hinglish">Hinglish</option>
              <option value="hi">Hindi</option>
              <option value="ta">Tamil</option>
            </select>
            <select
              aria-label="Filter by failure reason"
              value={reasonFilter}
              onChange={(e) => setReasonFilter(e.target.value)}
              className="min-h-[36px] rounded-md border border-[#D4D4D4] bg-white px-2.5 py-1.5 text-xs text-[#111111] focus:border-[#111111] focus:outline-none"
            >
              <option value="">All reasons</option>
              <option value="CUSTOMER_NOT_REACHABLE">Not reachable</option>
              <option value="ADDRESS_ISSUE">Address issue</option>
              <option value="FUTURE_DELIVERY_REQUESTED">Future delivery</option>
              <option value="CUSTOMER_REFUSED">Refused</option>
              <option value="COD_NOT_READY">COD not ready</option>
            </select>
            <span className="ml-auto font-mono text-xs text-[#666666]">{items.length} shown</span>
          </div>

          {error && (
            <div
              role="alert"
              className="border-b border-[#991B1B]/25 bg-[#FEF2F2] px-4 py-2.5 text-xs text-[#991B1B]"
            >
              {error}
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-left text-sm">
              <thead className="border-b border-[#E5E5E5] bg-white font-mono text-[11px] font-medium uppercase tracking-wider text-[#666666]">
                <tr>
                  <th className="px-4 py-3">AWB</th>
                  <th className="px-4 py-3">Brand</th>
                  <th className="px-4 py-3">Reason</th>
                  <th className="px-4 py-3">Lang</th>
                  <th className="px-4 py-3">COD</th>
                  <th className="px-4 py-3">State</th>
                  <th className="px-4 py-3">Outcome</th>
                  <th className="px-4 py-3">Updated</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E5E5]">
                {items.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-4 py-12 text-center text-sm text-[#525252]">
                      No conversations yet. Ingest NDRs via webhook, poller, or{" "}
                      <code className="rounded border border-[#E5E5E5] bg-[#FAFAFA] px-1.5 py-0.5 font-mono text-xs text-[#111111]">
                        POST /api/eval/conversations
                      </code>
                      .
                    </td>
                  </tr>
                ) : (
                  items.map((row) => (
                    <tr key={row.id} className="transition-colors hover:bg-[#FAFAFA]">
                      <td className="px-4 py-3.5 align-top">
                        <Link
                          href={`/conversations/${row.id}`}
                          className="font-mono text-xs font-medium text-[#111111] underline-offset-4 hover:underline"
                        >
                          {row.awb}
                        </Link>
                        {row.unresolved_reason && (
                          <p className="mt-1 max-w-[230px] text-[11px] leading-4 text-[#991B1B]">
                            {row.unresolved_reason}
                          </p>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top text-sm text-[#111111]">
                        {row.brand || "—"}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top text-xs text-[#525252]">
                        {formatReason(row.reason_code)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top">
                        <LangBadge lang={row.language} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top font-mono text-xs tabular-nums text-[#111111]">
                        ₹{row.cod_amount}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top">
                        <div className="flex items-center gap-1.5">
                          <StatusBadge value={row.state} />
                          {row.human_takeover && (
                            <span className="rounded border border-[#D4D4D4] bg-white px-1.5 py-0.5 font-mono text-[10px] font-medium text-[#525252]">
                              Desk
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top text-xs text-[#525252]">
                        {row.outcome_action ? formatAction(row.outcome_action) : "—"}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top font-mono text-xs text-[#666666]">
                        {formatTime(row.updated_at)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 align-top text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <Link
                            href={`/conversations/${row.id}`}
                            className="inline-flex min-h-[32px] items-center rounded-md bg-[#111111] px-2.5 py-1 text-xs font-medium text-white transition-colors hover:bg-[#262626]"
                          >
                            Open
                          </Link>
                          <Link
                            href={`/chat/${row.chat_token}`}
                            target="_blank"
                            className="inline-flex min-h-[32px] items-center rounded-md border border-[#D4D4D4] bg-white px-2.5 py-1 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111]"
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
