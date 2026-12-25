"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { StatusBadge, formatTime } from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import type { PublicChat } from "@/lib/types";

export default function CustomerChatPage() {
  const params = useParams<{ token: string }>();
  const token = params.token;

  const [chat, setChat] = useState<PublicChat | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const loadChat = useCallback(async () => {
    try {
      const data = await api.getPublicChat(token);
      setChat(data);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 404
          ? "This delivery chat link is invalid or expired."
          : "Unable to load chat right now."
      );
    }
  }, [token]);

  useEffect(() => {
    void loadChat();
    const timer = setInterval(() => void loadChat(), 5000);
    return () => clearInterval(timer);
  }, [loadChat]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat?.messages.length]);

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim() || sending) return;
    setSending(true);
    setError(null);
    try {
      await api.sendPublicChat(token, text.trim());
      setText("");
      await loadChat();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to send message");
    } finally {
      setSending(false);
    }
  }

  const closed =
    chat?.state === "opted_out" || chat?.state === "closed_abuse";

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col bg-slate-100 shadow-lg">
      <header className="flex items-center justify-between bg-slate-900 px-4 py-3 text-white">
        <div>
          <p className="text-sm font-semibold">Dellivery Support</p>
          {chat && (
            <p className="font-mono text-[11px] text-slate-300">
              {chat.awb} · COD ₹{chat.cod_amount}
            </p>
          )}
        </div>
        {chat && <StatusBadge value={chat.state} />}
      </header>

      <div className="flex-1 space-y-2.5 overflow-y-auto p-4">
        {!chat && !error && (
          <p className="py-10 text-center text-sm text-slate-500">Loading your delivery chat...</p>
        )}
        {error && (
          <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 ring-1 ring-inset ring-rose-200">
            {error}
          </div>
        )}
        {chat?.messages.map((m) => {
          const isCustomer = m.role === "customer";
          return (
            <div key={m.id} className={`flex ${isCustomer ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-sm shadow-sm ${
                  isCustomer
                    ? "rounded-br-sm bg-emerald-600 text-white"
                    : "rounded-bl-sm bg-white text-slate-900"
                }`}
              >
                <p className="whitespace-pre-wrap break-words">{m.text}</p>
                <p
                  className={`mt-1 text-right text-[10px] ${
                    isCustomer ? "text-emerald-100" : "text-slate-400"
                  }`}
                >
                  {formatTime(m.created_at)}
                </p>
              </div>
            </div>
          );
        })}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={handleSend}
        className="flex gap-2 border-t border-slate-200 bg-white p-3"
      >
        <input
          type="text"
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={!chat || closed || sending}
          placeholder={
            closed
              ? "This chat is closed"
              : "Type in English, Hindi, Hinglish, or Tamil..."
          }
          className="flex-1 rounded-full border border-slate-300 px-4 py-2 text-sm outline-none focus:border-slate-900 disabled:bg-slate-100"
        />
        <button
          type="submit"
          disabled={!chat || closed || sending || !text.trim()}
          className="rounded-full bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          {sending ? "..." : "Send"}
        </button>
      </form>
    </main>
  );
}
