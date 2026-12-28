"use client";

import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { StatusBadge, formatTime } from "@/components/StatusBadge";
import { api, ApiError, isWakeableError } from "@/lib/api";
import type { PublicChat } from "@/lib/types";

const LANGUAGE_OPTIONS: { code: string; label: string }[] = [
  { code: "en", label: "EN" },
  { code: "hinglish", label: "Hinglish" },
  { code: "hi", label: "हिंदी" },
  { code: "ta", label: "தமிழ்" },
];

export default function CustomerChatPage() {
  const params = useParams<{ token: string }>();
  const token = params.token;

  const [chat, setChat] = useState<PublicChat | null>(null);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [switchingLang, setSwitchingLang] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [slowLoad, setSlowLoad] = useState(false);
  const messagesRef = useRef<HTMLDivElement | null>(null);
  const inFlightRef = useRef(false);

  const loadChat = useCallback(async () => {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    try {
      const data = await api.getPublicChat(token);
      setChat(data);
      setError(null);
      setNotFound(false);
      setSlowLoad(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setNotFound(true);
        setError("This delivery chat link is invalid or expired.");
      } else if (isWakeableError(err)) {
        setError("Server is waking up — retrying automatically...");
      } else {
        setError("Unable to load chat right now.");
      }
    } finally {
      inFlightRef.current = false;
    }
  }, [token]);

  useEffect(() => {
    if (chat || notFound || error) return;
    const t = setTimeout(() => setSlowLoad(true), 3000);
    return () => clearTimeout(t);
  }, [chat, notFound, error]);

  const closed = chat?.state === "opted_out" || chat?.state === "closed_abuse";
  const resolved = chat?.state === "rescued" || chat?.state === "rto";

  useEffect(() => {
    void loadChat();
  }, [loadChat]);

  useEffect(() => {
    if (closed || notFound) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") {
        void loadChat();
      }
    }, 5000);
    return () => clearInterval(timer);
  }, [loadChat, closed, notFound]);

  useEffect(() => {
    if (messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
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

  async function handleLanguageSwitch(langCode: string) {
    if (!chat || closed || resolved || chat.language === langCode || switchingLang || sending) {
      return;
    }
    setSwitchingLang(langCode);
    setError(null);
    try {
      await api.switchPublicChatLanguage(token, langCode);
      await loadChat();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to switch language");
    } finally {
      setSwitchingLang(null);
    }
  }

  const allowedLangs = chat?.allowed_languages ?? ["en", "hinglish", "hi", "ta"];
  const visibleLangs = LANGUAGE_OPTIONS.filter((opt) => allowedLangs.includes(opt.code));

  return (
    <div className="h-dvh overflow-hidden bg-[#FAFAFA] sm:py-6">
      <main
        id="main-content"
        className="mx-auto flex h-full max-w-md flex-col overflow-hidden bg-white sm:rounded-xl sm:border sm:border-[#E5E5E5]"
      >
        <header className="flex shrink-0 items-center justify-between gap-3 bg-[#111111] px-4 py-3.5 text-white">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-semibold tracking-tight">Dellivery Support</h1>
              {chat?.is_demo && (
                <span className="rounded border border-white/30 px-1.5 py-0.5 font-mono text-[9px] uppercase tracking-wider text-white">
                  Demo
                </span>
              )}
            </div>
            {chat ? (
              <p className="mt-0.5 truncate font-mono text-[11px] text-[#A3A3A3]">
                {chat.awb} · COD ₹{chat.cod_amount}
              </p>
            ) : (
              <p className="mt-0.5 text-[11px] text-[#A3A3A3]">Delivery resolution chat</p>
            )}
          </div>
          {chat && <StatusBadge value={chat.state} />}
        </header>

        {chat && !closed && !resolved && visibleLangs.length > 1 && (
          <div
            role="group"
            aria-label="Chat language"
            className="flex shrink-0 items-center justify-between gap-2 border-b border-[#E5E5E5] bg-white px-4 py-2"
          >
            <span className="font-mono text-[10px] uppercase tracking-wider text-[#666666]">
              Language
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              {visibleLangs.map((opt) => {
                const active = chat.language === opt.code;
                return (
                  <button
                    key={opt.code}
                    type="button"
                    aria-pressed={active}
                    disabled={active || switchingLang !== null || sending}
                    onClick={() => void handleLanguageSwitch(opt.code)}
                    className={`min-h-[26px] rounded border px-2.5 py-0.5 text-[11px] font-medium transition-colors disabled:opacity-60 ${
                      active
                        ? "border-[#111111] bg-[#111111] text-white"
                        : "border-[#D4D4D4] bg-white text-[#111111] hover:border-[#111111]"
                    }`}
                  >
                    {switchingLang === opt.code ? "..." : opt.label}
                  </button>
                );
              })}
            </div>
          </div>
        )}

        <div
          ref={messagesRef}
          aria-live="polite"
          className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-[#FAFAFA] p-4"
        >
          {!chat && !error && (
            <div role="status" className="py-12 text-center">
              <p className="font-mono text-xs text-[#666666] motion-safe:animate-pulse">
                {slowLoad ? "Waking up server..." : "Loading your delivery chat..."}
              </p>
              {slowLoad && (
                <p className="mx-auto mt-2 max-w-[260px] text-xs leading-relaxed text-[#666666]">
                  Free-tier hosting can take 30–60 seconds to wake up. Thanks for waiting.
                </p>
              )}
            </div>
          )}
          {error && (
            <div
              role="alert"
              className="flex items-center justify-between gap-3 rounded-md border border-[#991B1B]/30 bg-[#FEF2F2] px-3 py-2.5 text-xs text-[#991B1B]"
            >
              <span>{error}</span>
              {!notFound && (
                <button
                  type="button"
                  onClick={() => void loadChat()}
                  className="shrink-0 rounded border border-[#991B1B]/40 bg-white px-2.5 py-1 text-[11px] font-medium text-[#991B1B] hover:bg-[#FEF2F2]"
                >
                  Retry
                </button>
              )}
            </div>
          )}
          {chat?.messages.map((m) => {
            const isCustomer = m.role === "customer";
            const isSystem = m.role === "system";
            if (isSystem) {
              return (
                <div key={m.id} className="text-center">
                  <span className="inline-block rounded border border-[#E5E5E5] bg-white px-3 py-1 font-mono text-[11px] text-[#525252]">
                    {m.text}
                  </span>
                </div>
              );
            }
            return (
              <div key={m.id} className={`flex ${isCustomer ? "justify-end" : "justify-start"}`}>
                <div
                  className={`max-w-[85%] rounded-lg px-3.5 py-2.5 text-sm leading-relaxed ${
                    isCustomer
                      ? "bg-[#111111] text-white"
                      : "border border-[#E5E5E5] bg-white text-[#111111]"
                  }`}
                >
                  <p className="whitespace-pre-wrap break-words">{m.text}</p>
                  <p
                    className={`mt-1.5 text-right font-mono text-[10px] ${
                      isCustomer ? "text-[#A3A3A3]" : "text-[#666666]"
                    }`}
                  >
                    {formatTime(m.created_at)}
                  </p>
                </div>
              </div>
            );
          })}
        </div>

        <div className="shrink-0 border-t border-[#E5E5E5] bg-white">
          {resolved && !closed && (
            <p className="border-b border-[#E5E5E5] bg-[#FAFAFA] px-4 py-1.5 text-[11px] text-[#525252]">
              This request is confirmed. Send a message if you still need help.
            </p>
          )}
          <form onSubmit={handleSend} className="flex gap-2 p-3">
            <input
              type="text"
              aria-label="Message"
              value={text}
              onChange={(e) => setText(e.target.value)}
              disabled={!chat || closed || sending}
              placeholder={closed ? "This chat is closed" : "Reply in EN, HI, Hinglish, or TA"}
              className="min-h-[42px] flex-1 rounded-md border border-[#D4D4D4] bg-white px-3.5 py-2 text-sm text-[#111111] placeholder:text-[#737373] focus:border-[#111111] focus:outline-none disabled:bg-[#FAFAFA]"
            />
            <button
              type="submit"
              disabled={!chat || closed || sending || !text.trim()}
              className="min-h-[42px] rounded-md bg-[#111111] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#262626] disabled:opacity-40"
            >
              {sending ? "..." : "Send"}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
