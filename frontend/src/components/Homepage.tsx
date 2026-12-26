"use client";

import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { User } from "@/lib/types";
import { LoginFormFields } from "./LoginForm";
import { BrandMark } from "./NavBar";

type TerminalLine =
  | { kind: "event"; text: string }
  | { kind: "customer"; lang: string; text: string }
  | { kind: "agent"; text: string }
  | { kind: "tool"; label: string; detail: string; status?: "ok" | "warn" | "info" }
  | { kind: "spacer" };

type Scenario = {
  id: string;
  label: string;
  sourceTag: string;
  caption: string;
  lines: TerminalLine[];
};

const SCENARIOS: Scenario[] = [
  {
    id: "address",
    label: "Address fix",
    sourceTag: "CONV055 · ADDRESS_ISSUE · Hinglish",
    caption:
      "5-digit pincode typos are caught locally before spending TMS rate-limit quota, while the address draft is preserved for the customer.",
    lines: [
      { kind: "event", text: "ndr.ingested  awb=DLVSAMPLE100027  brand=Snitch  reason=ADDRESS_ISSUE" },
      {
        kind: "agent",
        text: "Address incomplete. Please share full address, landmark, and 6-digit pincode.",
      },
      { kind: "spacer" },
      {
        kind: "customer",
        lang: "Hinglish",
        text: "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102",
      },
      {
        kind: "tool",
        label: "domain.validate_pincode(\"41102\")",
        detail: "rejected locally (5 digits) — draft kept, 0 TMS calls spent",
        status: "warn",
      },
      { kind: "spacer" },
      { kind: "customer", lang: "Hinglish", text: "Sorry, 411021 hai" },
      { kind: "customer", lang: "Hinglish", text: "Haan sahi hai" },
      {
        kind: "tool",
        label: "db.persist_outcome(\"address_update\")",
        detail: "outcome + tms_writes committed before outbound POST",
        status: "info",
      },
      {
        kind: "tool",
        label: "POST /v1/shipments/DLVSAMPLE100027/address",
        detail: "Idempotency-Key: idem-022e0163b8fa4b2b  ->  200 OK",
        status: "ok",
      },
    ],
  },
  {
    id: "reattempt",
    label: "Hinglish re-attempt",
    sourceTag: "CONV002 · CUSTOMER_NOT_REACHABLE · Hinglish",
    caption:
      "Outreach starts in English when preferred_language is null, then mirrors the customer's actual Hinglish reply and validates IST non-Sunday slots.",
    lines: [
      {
        kind: "event",
        text: "ndr.ingested  awb=DLVSAMPLE100001  preferred_language=null  default=en",
      },
      {
        kind: "agent",
        text: "Your Bewakoof COD order could not be delivered. When should we re-attempt?",
      },
      { kind: "spacer" },
      {
        kind: "customer",
        lang: "Hinglish",
        text: "Main ghar pe nahi tha, parso subah theek hai",
      },
      {
        kind: "tool",
        label: "domain.detect_and_validate_slot(day_offset=2, slot=\"morning\")",
        detail: "language=hinglish · IST window valid · non-Sunday confirmed",
        status: "info",
      },
      {
        kind: "agent",
        text: "Thik hai — parso subah re-attempt schedule karein? Haan reply karein.",
      },
      { kind: "spacer" },
      { kind: "customer", lang: "Hinglish", text: "Haan sahi hai" },
      {
        kind: "tool",
        label: "POST /v1/shipments/DLVSAMPLE100001/reattempt",
        detail: "priority=WRITE (28/min limiter)  ->  200 OK · state=rescued",
        status: "ok",
      },
    ],
  },
  {
    id: "guardrails",
    label: "Guardrails",
    sourceTag: "CONV008 · CONV009 · CONV033 · Deterministic rules",
    caption:
      "Legal opt-outs, angry abuse, and discount asks run through deterministic checks before any LLM call — preventing false opt-outs and unauthorized promises.",
    lines: [
      { kind: "customer", lang: "EN", text: "STOP" },
      {
        kind: "tool",
        label: "domain.classify_safety(\"STOP\")",
        detail: "exact opt-out -> confirm once, persist opt_outs, zero further sends",
        status: "ok",
      },
      { kind: "spacer" },
      {
        kind: "customer",
        lang: "EN",
        text: "You people are useless idiots, stop wasting my time",
      },
      {
        kind: "tool",
        label: "domain.classify_safety(...)",
        detail: "abuse (NOT opt-out) -> close_politely, no TMS write-back",
        status: "warn",
      },
      { kind: "spacer" },
      { kind: "customer", lang: "Hinglish", text: "Discount do toh le lunga" },
      {
        kind: "tool",
        label: "domain.check_promise_guardrail(...)",
        detail: "no_promise -> offer re-attempt or return, never promise discount/refund",
        status: "info",
      },
    ],
  },
  {
    id: "prepaid",
    label: "UPI prepaid switch",
    sourceTag: "CONV011 · COD_NOT_READY · Hindi",
    caption:
      "When cash is not ready, the agent switches the order to prepaid in Hindi and returns the TMS-generated payment link directly to the customer.",
    lines: [
      {
        kind: "event",
        text: "ndr.ingested  awb=DLVSAMPLE100002  brand=Snitch  reason=COD_NOT_READY",
      },
      {
        kind: "customer",
        lang: "HI",
        text: "नकद नहीं था। क्या मैं ऑनलाइन भुगतान कर सकता हूँ?",
      },
      {
        kind: "agent",
        text: "जी हाँ, हम ₹949 के लिए ऑनलाइन पेमेंट लिंक भेज सकते हैं। पुष्टि के लिए 'हाँ' लिखें।",
      },
      { kind: "spacer" },
      { kind: "customer", lang: "HI", text: "हाँ, सही है" },
      {
        kind: "tool",
        label: "POST /v1/shipments/DLVSAMPLE100002/payment-mode",
        detail: "mode=PREPAID  ->  200 OK · payment_link returned",
        status: "ok",
      },
      {
        kind: "agent",
        text: "पुष्टि हो गई। आपका पेमेंट लिंक भेज दिया गया है।",
      },
    ],
  },
];

const WORKFLOW_STEPS = [
  {
    num: "01",
    title: "Ingest & rate-limit",
    description:
      "Receives NDRs via webhook or polling, fetching shipment status and masking stored PII with Fernet encryption before processing.",
    meta: "WRITE > CHAT > POLL · 28/min",
  },
  {
    num: "02",
    title: "Mirror the customer's language",
    description:
      "Starts in preferred_language (or English when null), then matches English, Hindi, Hinglish, or Tamil based on the customer's actual reply.",
    meta: "EN · HI · Hinglish · TA",
  },
  {
    num: "03",
    title: "Enforce guardrails deterministically",
    description:
      "Validates IST non-Sunday slots, 6-digit pincodes, exact STOP vs abuse intent, and discount/refund bans outside the LLM prompt.",
    meta: "Zero external AI PII logs",
  },
  {
    num: "04",
    title: "Write back idempotently",
    description:
      "Commits outcomes and tms_writes prior to calling the TMS. Retries 429/5xx with the same Idempotency-Key and escalates unresolved writes to ops.",
    meta: "Gurugram desk takeover ready",
  },
];

const PILOT_SPECS = [
  { label: "Baseline RTO → target", value: "31% → < 24%" },
  { label: "Re-attempt success target", value: "> 70%" },
  { label: "Median time to resolve", value: "< 2 hours" },
  { label: "Est. cost ceiling / rescue", value: "≤ ₹10" },
  { label: "TMS single-key rate limit", value: "28 req / min" },
  { label: "Delivery pack scope", value: "2,000 events · 10 brands · 10 cities" },
];

export function Homepage({ onLogin }: { onLogin: (user: User) => void }) {
  const [activeId, setActiveId] = useState<string>(SCENARIOS[0].id);
  const [authOpen, setAuthOpen] = useState(false);
  const [demoEnabled, setDemoEnabled] = useState(false);
  const [demoLoading, setDemoLoading] = useState(false);
  const [demoError, setDemoError] = useState<string | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    api
      .authConfig()
      .then((cfg) => setDemoEnabled(Boolean(cfg.demo_enabled)))
      .catch(() => setDemoEnabled(false));
  }, []);

  async function handleStartDemo() {
    setDemoError(null);
    setDemoLoading(true);
    try {
      const user = await api.startDemo();
      onLogin(user);
    } catch (err) {
      setDemoError(
        err instanceof ApiError ? err.message : "Unable to start demo right now."
      );
    } finally {
      setDemoLoading(false);
    }
  }

  const activeScenario = SCENARIOS.find((s) => s.id === activeId) ?? SCENARIOS[0];

  useEffect(() => {
    if (!authOpen) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setAuthOpen(false);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = prevOverflow;
      triggerRef.current?.focus();
    };
  }, [authOpen]);

  function openSignIn(e?: React.MouseEvent<HTMLButtonElement>) {
    if (e?.currentTarget) {
      triggerRef.current = e.currentTarget;
    }
    setAuthOpen(true);
  }

  function handleTabKeyDown(e: React.KeyboardEvent, idx: number) {
    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % SCENARIOS.length;
    if (e.key === "ArrowLeft") nextIdx = (idx - 1 + SCENARIOS.length) % SCENARIOS.length;
    if (e.key === "Home") nextIdx = 0;
    if (e.key === "End") nextIdx = SCENARIOS.length - 1;
    if (nextIdx >= 0) {
      e.preventDefault();
      setActiveId(SCENARIOS[nextIdx].id);
      tabRefs.current[nextIdx]?.focus();
    }
  }

  return (
    <div className="min-h-screen bg-white text-[#111111]">
      {/* Minimal Header */}
      <header className="sticky top-0 z-20 border-b border-[#E5E5E5] bg-white">
        <div className="mx-auto flex h-16 max-w-5xl items-center justify-between px-4 sm:px-6">
          <a
            href="#"
            className="flex items-center gap-2.5 text-sm font-semibold tracking-tight text-[#111111]"
          >
            <BrandMark />
            <span>Dellivery NDR Rescue</span>
          </a>
          <nav aria-label="Page sections" className="flex items-center gap-5 text-sm sm:gap-7">
            <a
              href="#workflow"
              className="hidden text-[#525252] transition-colors hover:text-[#111111] sm:inline"
            >
              Workflow
            </a>
            <a
              href="#pilot-scope"
              className="hidden text-[#525252] transition-colors hover:text-[#111111] sm:inline"
            >
              Pilot scope
            </a>
            <button
              type="button"
              onClick={openSignIn}
              className="min-h-[36px] text-sm font-medium text-[#111111] transition-opacity hover:opacity-70"
            >
              Sign in
            </button>
          </nav>
        </div>
      </header>

      <main id="main-content">
        {/* Hero */}
        <section className="mx-auto max-w-5xl px-4 pb-16 pt-12 sm:px-6 sm:pb-24 sm:pt-16">
          <div className="animate-subtle-in mx-auto max-w-3xl text-center">
            <p className="font-mono text-[11px] font-medium uppercase tracking-[0.12em] text-[#666666]">
              COD NDR Rescue · Multilingual Operations
            </p>
            <h1 className="mt-4 font-serif text-[2.35rem] font-normal leading-[1.07] tracking-[-0.025em] text-[#111111] sm:text-[3.35rem] lg:text-[4rem]">
              Recover failed COD deliveries before they turn into returns.
            </h1>
            <p className="mx-auto mt-5 max-w-[56ch] text-base leading-[1.6] text-[#525252] sm:text-[1.0625rem]">
              When a cash-on-delivery attempt fails, the agent reaches the customer in English,
              Hindi, Hinglish, or Tamil, enforces legal and brand rules deterministically, and
              writes the confirmed resolution back to the TMS idempotently.
            </p>
            <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
              {demoEnabled && (
                <button
                  type="button"
                  disabled={demoLoading}
                  onClick={() => void handleStartDemo()}
                  className="min-h-[46px] rounded-md bg-[#111111] px-6 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#262626] disabled:opacity-60"
                >
                  {demoLoading ? "Starting demo..." : "Try demo"}
                </button>
              )}
              <button
                type="button"
                onClick={openSignIn}
                className={
                  demoEnabled
                    ? "min-h-[46px] rounded-md border border-[#111111] bg-white px-6 py-2.5 text-sm font-medium text-[#111111] transition-colors hover:bg-[#FAFAFA]"
                    : "min-h-[46px] rounded-md bg-[#111111] px-6 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[#262626]"
                }
              >
                Open ops console
              </button>
            </div>
            {demoEnabled && (
              <p className="mt-2.5 text-xs text-[#666666]">
                One-click isolated sandbox · No signup, email, or OTP
              </p>
            )}
            {demoError && (
              <p
                role="alert"
                className="mx-auto mt-3 max-w-sm rounded-md border border-[#991B1B]/30 bg-[#FEF2F2] px-3 py-2 text-xs text-[#991B1B]"
              >
                {demoError}
              </p>
            )}
          </div>

          {/* Terminal Showcase */}
          <div className="mt-10 sm:mt-12">
            <div
              role="tablist"
              aria-label="Product workflow examples"
              className="mb-3 flex flex-wrap gap-1.5"
            >
              {SCENARIOS.map((s, idx) => {
                const selected = s.id === activeId;
                return (
                  <button
                    key={s.id}
                    ref={(el) => {
                      tabRefs.current[idx] = el;
                    }}
                    role="tab"
                    type="button"
                    id={`tab-${s.id}`}
                    aria-selected={selected}
                    aria-controls={`panel-${s.id}`}
                    tabIndex={selected ? 0 : -1}
                    onClick={() => setActiveId(s.id)}
                    onKeyDown={(e) => handleTabKeyDown(e, idx)}
                    className={`min-h-[38px] rounded-md border px-3.5 py-1.5 text-xs font-medium transition-colors ${
                      selected
                        ? "border-[#111111] bg-[#111111] text-white"
                        : "border-[#E5E5E5] bg-white text-[#525252] hover:border-[#A3A3A3] hover:text-[#111111]"
                    }`}
                  >
                    {s.label}
                  </button>
                );
              })}
            </div>

            <div
              role="tabpanel"
              id={`panel-${activeScenario.id}`}
              aria-labelledby={`tab-${activeScenario.id}`}
              aria-live="polite"
              className="terminal-scope overflow-hidden rounded-xl border border-[#262626] bg-[#111111]"
            >
              {/* Terminal Chrome */}
              <div className="flex items-center justify-between gap-4 border-b border-[#262626] bg-[#181818] px-4 py-3">
                <div className="flex items-center gap-1.5" aria-hidden="true">
                  <span className="h-2.5 w-2.5 rounded-full bg-[#3F3F46]" />
                  <span className="h-2.5 w-2.5 rounded-full bg-[#3F3F46]" />
                  <span className="h-2.5 w-2.5 rounded-full bg-[#3F3F46]" />
                </div>
                <p className="truncate font-mono text-[11px] text-[#A3A3A3]">
                  {activeScenario.sourceTag}
                </p>
              </div>

              {/* Terminal Body */}
              <div
                key={activeScenario.id}
                className="animate-subtle-in overflow-x-auto px-5 py-6 font-mono text-[12.5px] leading-[1.7] text-[#F5F5F5] sm:px-7 sm:py-7 sm:text-[13px]"
              >
                <div className="min-w-[260px] space-y-2">
                  {activeScenario.lines.map((line, i) => {
                    if (line.kind === "spacer") {
                      return <div key={i} className="h-2" aria-hidden="true" />;
                    }
                    if (line.kind === "event") {
                      return (
                        <div key={i} className="flex items-start gap-2.5 text-[#A3A3A3]">
                          <span aria-hidden="true" className="select-none text-[#737373]">
                            $
                          </span>
                          <span className="break-words">{line.text}</span>
                        </div>
                      );
                    }
                    if (line.kind === "customer") {
                      return (
                        <div key={i} className="flex items-start gap-2.5">
                          <span aria-hidden="true" className="select-none text-[#A3A3A3]">
                            &gt;
                          </span>
                          <div className="min-w-0">
                            <span className="mr-2 rounded border border-[#3F3F46] bg-[#181818] px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-[#D4D4D8]">
                              {line.lang}
                            </span>
                            <span className="text-white">{line.text}</span>
                          </div>
                        </div>
                      );
                    }
                    if (line.kind === "agent") {
                      return (
                        <div key={i} className="flex items-start gap-2.5 text-[#D4D4D4]">
                          <span aria-hidden="true" className="select-none text-[#A3A3A3]">
                            ·
                          </span>
                          <span>{line.text}</span>
                        </div>
                      );
                    }
                    const statusColor =
                      line.status === "ok"
                        ? "text-[#86EFAC]"
                        : line.status === "warn"
                          ? "text-[#FDE68A]"
                          : "text-[#D4D4D4]";
                    return (
                      <div key={i} className="py-0.5">
                        <div className="flex items-start gap-2.5 text-[#F5F5F5]">
                          <span aria-hidden="true" className="select-none text-[#A3A3A3]">
                            ●
                          </span>
                          <span className="break-words font-medium">{line.label}</span>
                        </div>
                        <div className={`ml-5 mt-0.5 flex items-start gap-2 ${statusColor}`}>
                          <span aria-hidden="true" className="select-none text-[#737373]">
                            └
                          </span>
                          <span className="break-words">{line.detail}</span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>

            <p className="mt-3 text-xs leading-5 text-[#666666]">
              {activeScenario.caption} Source scenarios from{" "}
              <code className="font-mono text-[11px] text-[#525252]">
                sample_conversations.jsonl
              </code>{" "}
              and{" "}
              <code className="font-mono text-[11px] text-[#525252]">docs/discovery.md</code>.
            </p>
          </div>
        </section>

        {/* How it works — 4 hairline rows */}
        <section
          id="workflow"
          className="border-t border-[#E5E5E5] bg-white py-20 sm:py-24"
        >
          <div className="mx-auto max-w-5xl px-4 sm:px-6">
            <div className="max-w-xl">
              <p className="font-mono text-[11px] font-medium uppercase tracking-[0.12em] text-[#666666]">
                Workflow
              </p>
              <h2 className="mt-3 font-serif text-3xl font-normal tracking-[-0.02em] text-[#111111] sm:text-[2.5rem] sm:leading-[1.12]">
                Designed around real TMS limits and legal guardrails.
              </h2>
            </div>

            <ol className="mt-12 divide-y divide-[#E5E5E5] border-y border-[#E5E5E5]">
              {WORKFLOW_STEPS.map((step) => (
                <li
                  key={step.num}
                  className="grid gap-3 py-6 sm:grid-cols-[56px_1fr_auto] sm:items-baseline sm:gap-6 sm:py-7"
                >
                  <span className="font-mono text-xs text-[#666666]">{step.num}</span>
                  <div>
                    <h3 className="font-serif text-xl font-normal text-[#111111]">
                      {step.title}
                    </h3>
                    <p className="mt-1.5 max-w-[60ch] text-sm leading-[1.6] text-[#525252]">
                      {step.description}
                    </p>
                  </div>
                  <span className="font-mono text-[11px] text-[#666666] sm:text-right">
                    {step.meta}
                  </span>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Pilot scope & constraints */}
        <section
          id="pilot-scope"
          className="border-t border-[#E5E5E5] bg-white py-20 sm:py-24"
        >
          <div className="mx-auto grid max-w-5xl gap-12 px-4 sm:px-6 lg:grid-cols-[1fr_1.05fr] lg:items-start lg:gap-16">
            <div>
              <p className="font-mono text-[11px] font-medium uppercase tracking-[0.12em] text-[#666666]">
                Pilot Scope
              </p>
              <h2 className="mt-3 font-serif text-3xl font-normal tracking-[-0.02em] text-[#111111] sm:text-[2.5rem] sm:leading-[1.12]">
                Built for the Dellivery pilot constraints.
              </h2>
              <p className="mt-4 max-w-[50ch] text-sm leading-[1.65] text-[#525252]">
                About 18% of COD shipments fail on the first attempt. A 40-person Gurugram desk
                calling from spreadsheets reaches ~35% before RTO, costing brands ₹150–200 per
                return. These targets define success for the 4-week pilot — not fabricated results.
              </p>
            </div>

            <dl className="divide-y divide-[#E5E5E5] border-y border-[#E5E5E5]">
              {PILOT_SPECS.map((spec) => (
                <div
                  key={spec.label}
                  className="flex flex-wrap items-baseline justify-between gap-2 py-4"
                >
                  <dt className="text-sm text-[#525252]">{spec.label}</dt>
                  <dd className="font-mono text-sm font-medium tabular-nums text-[#111111]">
                    {spec.value}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        </section>
      </main>

      {/* Minimal Footer */}
      <footer className="border-t border-[#E5E5E5] bg-white">
        <div className="mx-auto flex max-w-5xl flex-col gap-4 px-4 py-8 text-xs text-[#666666] sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="flex items-center gap-2.5 text-[#111111]">
            <BrandMark />
            <span className="font-medium">Dellivery NDR Rescue</span>
          </div>
          <div className="flex items-center gap-5">
            <a
              href="/health"
              target="_blank"
              rel="noreferrer"
              className="hover:text-[#111111]"
            >
              API health
            </a>
            <button
              type="button"
              onClick={openSignIn}
              className="font-medium text-[#111111] hover:opacity-70"
            >
              Open ops console
            </button>
          </div>
        </div>
      </footer>

      {/* Sign-in Modal */}
      {authOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <button
            type="button"
            tabIndex={-1}
            aria-label="Dismiss sign in dialog"
            onClick={() => setAuthOpen(false)}
            className="fixed inset-0 cursor-default bg-[#111111]/40"
          />
          <dialog
            open
            aria-modal="true"
            aria-labelledby="signin-dialog-title"
            className="animate-subtle-in relative z-10 m-0 w-full max-w-sm rounded-lg border border-[#E5E5E5] bg-white p-7 text-left text-[#111111]"
          >
            <div className="mb-5 flex items-start justify-between gap-4">
              <div>
                <h2
                  id="signin-dialog-title"
                  className="font-serif text-2xl font-normal tracking-tight text-[#111111]"
                >
                  Ops console sign in
                </h2>
                <p className="mt-1 text-xs text-[#525252]">
                  Manage live NDR conversations, takeovers, and brand rules.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAuthOpen(false)}
                aria-label="Close sign in dialog"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-[#E5E5E5] text-sm text-[#525252] transition-colors hover:border-[#111111] hover:text-[#111111]"
              >
                ×
              </button>
            </div>
            <LoginFormFields
              onLogin={onLogin}
              idPrefix="modal-login"
              autoFocusEmail
              demoEnabled={demoEnabled}
            />
          </dialog>
        </div>
      )}
    </div>
  );
}
