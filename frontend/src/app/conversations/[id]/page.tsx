"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { LoginForm } from "@/components/LoginForm";
import { NavBar } from "@/components/NavBar";
import { LangBadge, StatusBadge, formatReason, formatTime } from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import type { ConversationDetail, User } from "@/lib/types";

export default function ConversationDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const convId = params.id;

  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [replyText, setReplyText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const loadDetail = useCallback(async () => {
    if (!user || !convId) return;
    try {
      const data = await api.getConversation(convId);
      setDetail(data);
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setUser(null);
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load conversation");
    }
  }, [user, convId]);

  useEffect(() => {
    if (!user) return;
    void loadDetail();
    const timer = setInterval(() => void loadDetail(), 4000);
    return () => clearInterval(timer);
  }, [user, loadDetail]);

  async function handleTakeoverToggle() {
    if (!detail) return;
    setBusy(true);
    setError(null);
    try {
      if (detail.conversation.human_takeover) {
        await api.release(detail.conversation.id);
      } else {
        await api.takeover(detail.conversation.id);
      }
      await loadDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusy(false);
    }
  }

  async function handleSendReply(e: React.FormEvent) {
    e.preventDefault();
    if (!detail || !replyText.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.reply(detail.conversation.id, replyText.trim());
      setReplyText("");
      await loadDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send reply");
    } finally {
      setBusy(false);
    }
  }

  async function copyChatLink() {
    if (!detail) return;
    const url = `${window.location.origin}/chat/${detail.conversation.chat_token}`;
    await navigator.clipboard.writeText(url).catch(() => {});
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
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

  const isOptedOut = detail?.conversation.state === "opted_out";

  return (
    <div className="min-h-screen bg-slate-50">
      <NavBar
        user={user}
        onLogout={async () => {
          await api.logout().catch(() => {});
          router.push("/");
        }}
      />
      <main className="mx-auto max-w-7xl space-y-4 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              ← Back
            </Link>
            {detail && (
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="font-mono text-lg font-semibold text-slate-900">
                  {detail.conversation.awb}
                </h1>
                <StatusBadge value={detail.conversation.state} />
                <LangBadge lang={detail.conversation.language} />
              </div>
            )}
          </div>
          {detail && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void copyChatLink()}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                {copied ? "Copied link" : "Copy customer link"}
              </button>
              <Link
                href={`/chat/${detail.conversation.chat_token}`}
                target="_blank"
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Open chat
              </Link>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleTakeoverToggle()}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium text-white disabled:opacity-60 ${
                  detail.conversation.human_takeover
                    ? "bg-emerald-600 hover:bg-emerald-700"
                    : "bg-orange-600 hover:bg-orange-700"
                }`}
              >
                {detail.conversation.human_takeover ? "Release to AI" : "Take over"}
              </button>
            </div>
          )}
        </div>

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}

        {!detail ? (
          <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
            Loading conversation...
          </div>
        ) : (
          <div className="grid gap-4 lg:grid-cols-3">
            {/* Left 2 cols: transcript & human composer */}
            <section className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:col-span-2">
              <div className="border-b border-slate-200 px-4 py-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Conversation Transcript
                </p>
                {detail.conversation.unresolved_reason && (
                  <p className="mt-1 rounded bg-rose-50 px-2.5 py-1 text-xs text-rose-700">
                    Needs attention: {detail.conversation.unresolved_reason}
                  </p>
                )}
              </div>
              <div className="flex-1 space-y-3 overflow-y-auto p-4" style={{ maxHeight: "520px" }}>
                {detail.messages.map((m) => {
                  const isCustomer = m.role === "customer";
                  const isSystem = m.role === "system";
                  if (isSystem) {
                    return (
                      <div key={m.id} className="text-center">
                        <span className="inline-block rounded-full bg-slate-100 px-3 py-1 text-[11px] text-slate-600">
                          {m.text}
                        </span>
                      </div>
                    );
                  }
                  return (
                    <div
                      key={m.id}
                      className={`flex ${isCustomer ? "justify-start" : "justify-end"}`}
                    >
                      <div
                        className={`max-w-[82%] rounded-2xl px-3.5 py-2.5 text-sm shadow-sm ${
                          isCustomer
                            ? "bg-slate-100 text-slate-900"
                            : m.role === "human"
                              ? "bg-orange-600 text-white"
                              : "bg-slate-900 text-white"
                        }`}
                      >
                        <div className="mb-1 flex items-center justify-between gap-3 text-[10px] opacity-75">
                          <span className="font-semibold uppercase">
                            {m.role === "agent" ? "AI Agent" : m.role}
                          </span>
                          <span>{formatTime(m.created_at)}</span>
                        </div>
                        <p className="whitespace-pre-wrap break-words">{m.text}</p>
                        {typeof m.estimated_cost_inr === "number" && m.estimated_cost_inr > 0 && (
                          <p className="mt-1 text-right text-[10px] opacity-65">
                            est. ₹{m.estimated_cost_inr.toFixed(2)}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              <form
                onSubmit={handleSendReply}
                className="flex gap-2 border-t border-slate-200 p-3"
              >
                <input
                  type="text"
                  value={replyText}
                  onChange={(e) => setReplyText(e.target.value)}
                  disabled={isOptedOut || busy}
                  placeholder={
                    isOptedOut
                      ? "Customer opted out — messaging blocked"
                      : "Send a manual ops reply..."
                  }
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-900 disabled:bg-slate-100"
                />
                <button
                  type="submit"
                  disabled={isOptedOut || busy || !replyText.trim()}
                  className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                >
                  Send
                </button>
              </form>
            </section>

            {/* Right col: shipment summary, TMS writes, timeline */}
            <aside className="space-y-4">
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Shipment
                </h2>
                <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-xs">
                  <div>
                    <dt className="text-slate-500">Brand</dt>
                    <dd className="font-medium text-slate-900">
                      {detail.conversation.brand || "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">TMS Status</dt>
                    <dd className="font-medium text-slate-900">{detail.shipment.status}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Reason</dt>
                    <dd className="font-medium text-slate-900">
                      {formatReason(detail.shipment.reason_code)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Attempt</dt>
                    <dd className="font-medium text-slate-900">#{detail.shipment.attempt_no}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">COD Amount</dt>
                    <dd className="font-medium tabular-nums text-slate-900">
                      ₹{detail.shipment.cod_amount}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Payment Mode</dt>
                    <dd className="font-medium text-slate-900">{detail.shipment.payment_mode}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">City / Pin</dt>
                    <dd className="font-medium text-slate-900">
                      {detail.shipment.city} · {detail.shipment.pincode}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Opted out</dt>
                    <dd className="font-medium text-slate-900">
                      {detail.shipment.opted_out ? "Yes" : "No"}
                    </dd>
                  </div>
                </dl>
                {detail.shipment.payment_link && (
                  <p className="mt-3 break-all rounded bg-emerald-50 px-2.5 py-1.5 text-[11px] text-emerald-800">
                    Link: {detail.shipment.payment_link}
                  </p>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  TMS Writes (Idempotent)
                </h2>
                {detail.tms_writes.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">No TMS writes yet.</p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {detail.tms_writes.map((w) => (
                      <li
                        key={w.id}
                        className="rounded-lg border border-slate-100 bg-slate-50 p-2.5 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-mono text-[11px] text-slate-800">
                            {w.endpoint}
                          </span>
                          <StatusBadge value={w.status} />
                        </div>
                        <p className="mt-1 truncate font-mono text-[10px] text-slate-500">
                          key: {w.idempotency_key}
                        </p>
                        <p className="mt-0.5 text-[11px] text-slate-600">
                          attempts: {w.attempts}
                          {w.last_status_code ? ` · HTTP ${w.last_status_code}` : ""}
                        </p>
                        {w.last_error && (
                          <p className="mt-1 text-[11px] text-rose-600">{w.last_error}</p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Shipment Timeline
                </h2>
                <ol className="mt-3 space-y-2.5 border-l border-slate-200 pl-3">
                  {detail.timeline.map((ev) => (
                    <li key={ev.id} className="relative text-xs">
                      <span className="absolute -left-[17px] top-1 h-2 w-2 rounded-full bg-slate-400" />
                      <p className="font-medium text-slate-800">
                        {formatReason(ev.event_type)}
                      </p>
                      <p className="text-[11px] text-slate-500">
                        {ev.actor} · {formatTime(ev.created_at)}
                      </p>
                    </li>
                  ))}
                </ol>
              </div>
            </aside>
          </div>
        )}
      </main>
    </div>
  );
}
