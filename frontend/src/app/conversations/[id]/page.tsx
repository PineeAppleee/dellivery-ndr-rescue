"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { DemoBanner } from "@/components/DemoBanner";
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
  const inFlightRef = useRef(false);
  const transcriptRef = useRef<HTMLDivElement | null>(null);
  const prevMsgCountRef = useRef(0);

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const loadDetail = useCallback(async () => {
    if (!user || !convId || inFlightRef.current) return;
    inFlightRef.current = true;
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
    } finally {
      inFlightRef.current = false;
    }
  }, [user, convId]);

  useEffect(() => {
    if (!user) return;
    void loadDetail();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadDetail();
      }
    }, 4000);
    return () => clearInterval(timer);
  }, [user, loadDetail]);

  useEffect(() => {
    const count = detail?.messages.length ?? 0;
    if (count > prevMsgCountRef.current && transcriptRef.current) {
      transcriptRef.current.scrollTop = transcriptRef.current.scrollHeight;
    }
    prevMsgCountRef.current = count;
  }, [detail?.messages.length]);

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
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("Could not copy link. Please copy it from the Open chat tab.");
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
  if (!user) {
    return <LoginForm onLogin={setUser} />;
  }

  const isReplyBlocked =
    detail?.conversation.state === "opted_out" || detail?.conversation.state === "closed_abuse";
  const isResolved =
    detail?.conversation.state === "rescued" || detail?.conversation.state === "rto";

  return (
    <div className="min-h-screen bg-white">
      <NavBar
        user={user}
        onLogout={async () => {
          await api.logout().catch(() => {});
          router.push("/");
        }}
      />
      <DemoBanner
        user={user}
        onReset={async () => {
          router.push("/");
        }}
        onExit={async () => {
          await api.logout().catch(() => {});
          router.push("/");
        }}
      />
      <main id="main-content" className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#E5E5E5] pb-5">
          <div className="flex flex-wrap items-center gap-3">
            <Link
              href="/"
              className="inline-flex min-h-[34px] items-center rounded-md border border-[#D4D4D4] bg-white px-2.5 py-1 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111]"
            >
              ← Back
            </Link>
            {detail && (
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="font-mono text-lg font-medium tracking-tight text-[#111111]">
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
                className="min-h-[36px] rounded-md border border-[#D4D4D4] bg-white px-3 py-1.5 text-xs font-medium text-[#111111] transition-colors hover:border-[#111111]"
              >
                {copied ? "Copied link" : "Copy customer link"}
              </button>
              <Link
                href={`/chat/${detail.conversation.chat_token}`}
                target="_blank"
                className="inline-flex min-h-[36px] items-center rounded-md border border-[#111111] bg-white px-3 py-1.5 text-xs font-medium text-[#111111] transition-colors hover:bg-[#FAFAFA]"
              >
                Open customer chat ↗
              </Link>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleTakeoverToggle()}
                className={`min-h-[36px] rounded-md px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                  detail.conversation.human_takeover
                    ? "bg-[#111111] text-white hover:bg-[#262626]"
                    : isResolved
                      ? "border border-[#D4D4D4] bg-white text-[#525252] hover:border-[#111111] hover:text-[#111111]"
                      : "bg-[#111111] text-white hover:bg-[#262626]"
                }`}
              >
                {detail.conversation.human_takeover ? "Release to AI" : "Take over"}
              </button>
            </div>
          )}
        </div>

        {error && (
          <div
            role="alert"
            className="rounded-md border border-[#991B1B]/30 bg-[#FEF2F2] px-4 py-2.5 text-xs text-[#991B1B]"
          >
            {error}
          </div>
        )}

        {!detail ? (
          <div className="rounded-lg border border-[#E5E5E5] bg-white p-12 text-center font-mono text-xs text-[#666666]">
            Loading conversation...
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-3">
            {/* Left 2 cols: transcript & composer */}
            <section className="flex flex-col overflow-hidden rounded-lg border border-[#E5E5E5] bg-white lg:col-span-2">
              <div className="border-b border-[#E5E5E5] bg-[#FAFAFA] px-5 py-3.5">
                <p className="font-mono text-[11px] font-medium uppercase tracking-wider text-[#525252]">
                  Conversation Transcript
                </p>
                {detail.conversation.unresolved_reason && (
                  <p className="mt-2 rounded border border-[#991B1B]/30 bg-[#FEF2F2] px-3 py-1.5 text-xs text-[#991B1B]">
                    Needs attention: {detail.conversation.unresolved_reason}
                  </p>
                )}
              </div>
              <div
                ref={transcriptRef}
                aria-live="polite"
                className="flex-1 space-y-3.5 overflow-y-auto p-5"
                style={{ maxHeight: "560px" }}
              >
                {detail.messages.map((m) => {
                  const isCustomer = m.role === "customer";
                  const isSystem = m.role === "system";
                  if (isSystem) {
                    return (
                      <div key={m.id} className="text-center">
                        <span className="inline-block rounded border border-[#E5E5E5] bg-[#FAFAFA] px-3 py-1 font-mono text-[11px] text-[#525252]">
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
                        className={`max-w-[85%] rounded-lg px-4 py-3 text-sm sm:max-w-[78%] ${
                          isCustomer
                            ? "border border-[#E5E5E5] bg-[#FAFAFA] text-[#111111]"
                            : m.role === "human"
                              ? "border-[1.5px] border-[#111111] bg-white text-[#111111]"
                              : "bg-[#111111] text-white"
                        }`}
                      >
                        <div
                          className={`mb-1.5 flex items-center justify-between gap-4 font-mono text-[10px] ${
                            m.role === "agent" ? "text-[#A3A3A3]" : "text-[#666666]"
                          }`}
                        >
                          <span className="font-medium uppercase">
                            {m.role === "agent" ? "AI Agent" : m.role}
                          </span>
                          <span>{formatTime(m.created_at)}</span>
                        </div>
                        <p className="whitespace-pre-wrap break-words leading-relaxed">{m.text}</p>
                        {typeof m.estimated_cost_inr === "number" && m.estimated_cost_inr > 0 && (
                          <p
                            className={`mt-1.5 text-right font-mono text-[10px] ${
                              m.role === "agent" ? "text-[#A3A3A3]" : "text-[#666666]"
                            }`}
                          >
                            est. ₹{m.estimated_cost_inr.toFixed(2)}
                          </p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
              {isReplyBlocked ? (
                <div className="border-t border-[#E5E5E5] bg-[#FAFAFA] px-4 py-3 text-xs text-[#666666]">
                  Conversation closed — messaging blocked.
                </div>
              ) : detail.conversation.human_takeover ? (
                <div className="border-t border-[#E5E5E5] bg-[#FAFAFA] p-3.5">
                  <p className="mb-2 font-mono text-[10px] uppercase tracking-wider text-[#525252]">
                    Replying as Ops Desk (AI paused)
                  </p>
                  <form onSubmit={handleSendReply} className="flex gap-2">
                    <input
                      type="text"
                      aria-label="Send a manual ops reply"
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      disabled={busy}
                      placeholder="Send a manual reply to the customer..."
                      className="min-h-[40px] flex-1 rounded-md border border-[#D4D4D4] bg-white px-3 py-2 text-sm text-[#111111] placeholder:text-[#737373] focus:border-[#111111] focus:outline-none disabled:bg-[#F5F5F5]"
                    />
                    <button
                      type="submit"
                      disabled={busy || !replyText.trim()}
                      className="min-h-[40px] rounded-md bg-[#111111] px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-[#262626] disabled:opacity-40"
                    >
                      Send
                    </button>
                  </form>
                </div>
              ) : (
                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E5E5E5] bg-[#FAFAFA] px-4 py-3">
                  <p className="text-xs text-[#525252]">
                    AI agent is handling this chat. Click{" "}
                    <span className="font-medium text-[#111111]">Take over</span> to reply as ops
                    staff, or open the customer chat to test replying as the customer.
                  </p>
                  <Link
                    href={`/chat/${detail.conversation.chat_token}`}
                    target="_blank"
                    className="inline-flex min-h-[34px] shrink-0 items-center rounded-md bg-[#111111] px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-[#262626]"
                  >
                    Open customer chat ↗
                  </Link>
                </div>
              )}
            </section>

            {/* Right col: shipment summary, TMS writes, timeline */}
            <aside className="space-y-5">
              <div className="rounded-lg border border-[#E5E5E5] bg-white p-5">
                <h2 className="font-mono text-[11px] font-medium uppercase tracking-wider text-[#525252]">
                  Shipment
                </h2>
                <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 text-xs">
                  <div>
                    <dt className="text-[#666666]">Brand</dt>
                    <dd className="mt-0.5 font-medium text-[#111111]">
                      {detail.conversation.brand || "—"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">TMS status</dt>
                    <dd className="mt-0.5 font-mono font-medium text-[#111111]">
                      {detail.shipment.status}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">Reason</dt>
                    <dd className="mt-0.5 font-medium text-[#111111]">
                      {formatReason(detail.shipment.reason_code)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">Attempt</dt>
                    <dd className="mt-0.5 font-mono font-medium text-[#111111]">
                      #{detail.shipment.attempt_no}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">COD amount</dt>
                    <dd className="mt-0.5 font-mono font-medium tabular-nums text-[#111111]">
                      ₹{detail.shipment.cod_amount}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">Payment mode</dt>
                    <dd className="mt-0.5 font-mono font-medium text-[#111111]">
                      {detail.shipment.payment_mode}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">City / Pin</dt>
                    <dd className="mt-0.5 font-medium text-[#111111]">
                      {detail.shipment.city} ·{" "}
                      <span className="font-mono">{detail.shipment.pincode}</span>
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#666666]">Opted out</dt>
                    <dd className="mt-0.5 font-medium text-[#111111]">
                      {detail.shipment.opted_out ? "Yes" : "No"}
                    </dd>
                  </div>
                </dl>
                {detail.shipment.payment_link && (
                  <p className="mt-4 break-all rounded border border-[#166534]/30 bg-[#F0FDF4] px-3 py-2 font-mono text-[11px] text-[#166534]">
                    {detail.shipment.payment_link}
                  </p>
                )}
              </div>

              <div className="rounded-lg border border-[#E5E5E5] bg-white p-5">
                <h2 className="font-mono text-[11px] font-medium uppercase tracking-wider text-[#525252]">
                  TMS Writes (Idempotent)
                </h2>
                {detail.tms_writes.length === 0 ? (
                  <p className="mt-3 text-xs text-[#666666]">No TMS writes yet.</p>
                ) : (
                  <ul className="mt-3 space-y-2.5">
                    {detail.tms_writes.map((w) => (
                      <li
                        key={w.id}
                        className="rounded-md border border-[#E5E5E5] bg-[#FAFAFA] p-3 text-xs"
                      >
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-[10px] uppercase tracking-wider text-[#666666]">
                              POST endpoint
                            </span>
                            <StatusBadge value={w.status} />
                          </div>
                          <p className="break-words font-mono text-[11px] font-medium leading-4 text-[#111111]">
                            {w.endpoint}
                          </p>
                        </div>
                        <p className="mt-2 break-all font-mono text-[10px] text-[#666666]">
                          key: {w.idempotency_key}
                        </p>
                        <p className="mt-1 font-mono text-[11px] text-[#525252]">
                          attempts: {w.attempts}
                          {w.last_status_code ? ` · HTTP ${w.last_status_code}` : ""}
                        </p>
                        {w.last_error && (
                          <p className="mt-1 text-[11px] text-[#991B1B]">{w.last_error}</p>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-lg border border-[#E5E5E5] bg-white p-5">
                <h2 className="font-mono text-[11px] font-medium uppercase tracking-wider text-[#525252]">
                  Shipment Timeline
                </h2>
                <ol className="mt-4 space-y-3 border-l border-[#D4D4D4] pl-4">
                  {detail.timeline.map((ev) => (
                    <li key={ev.id} className="relative text-xs">
                      <span
                        aria-hidden="true"
                        className="absolute -left-[20.5px] top-1.5 h-2 w-2 rounded-full bg-[#111111]"
                      />
                      <p className="font-medium text-[#111111]">{formatReason(ev.event_type)}</p>
                      <p className="mt-0.5 font-mono text-[11px] text-[#666666]">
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
