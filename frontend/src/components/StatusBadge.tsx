const STATE_STYLES: Record<string, string> = {
  open: "bg-sky-50 text-sky-700 ring-sky-200",
  awaiting_confirmation: "bg-amber-50 text-amber-800 ring-amber-200",
  writing: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  rescued: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  rto: "bg-rose-50 text-rose-700 ring-rose-200",
  opted_out: "bg-slate-100 text-slate-700 ring-slate-300",
  closed_abuse: "bg-slate-100 text-slate-600 ring-slate-300",
  human: "bg-orange-50 text-orange-800 ring-orange-200",
  succeeded: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  pending: "bg-amber-50 text-amber-800 ring-amber-200",
  in_flight: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  unresolved: "bg-rose-50 text-rose-700 ring-rose-200",
  failed_permanent: "bg-rose-50 text-rose-700 ring-rose-200",
};

const LABELS: Record<string, string> = {
  awaiting_confirmation: "Awaiting Yes",
  opted_out: "Opted Out",
  closed_abuse: "Closed (Abuse)",
  failed_permanent: "Failed (4xx)",
  in_flight: "In Flight",
};

export function StatusBadge({ value }: { value: string }) {
  const cls = STATE_STYLES[value] ?? "bg-slate-100 text-slate-700 ring-slate-200";
  const label = LABELS[value] ?? value.replace(/_/g, " ");
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ring-1 ring-inset ${cls}`}
    >
      {label}
    </span>
  );
}

const LANG_LABELS: Record<string, string> = {
  en: "EN",
  hi: "HI (हि)",
  hinglish: "Hinglish",
  ta: "TA (த)",
};

export function LangBadge({ lang }: { lang: string }) {
  return (
    <span className="inline-flex items-center rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
      {LANG_LABELS[lang] ?? lang}
    </span>
  );
}

export function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatReason(code: string): string {
  return code
    .toLowerCase()
    .split("_")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ""))
    .join(" ");
}
