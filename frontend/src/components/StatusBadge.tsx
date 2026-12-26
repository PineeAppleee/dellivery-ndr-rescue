const STATE_STYLES: Record<string, string> = {
  open: "border-[#D4D4D4] bg-white text-[#111111]",
  awaiting_confirmation: "border-[#B45309]/40 bg-[#FFFBEB] text-[#92400E]",
  writing: "border-[#111111]/40 bg-[#FAFAFA] text-[#111111]",
  rescued: "border-[#166534]/35 bg-[#F0FDF4] text-[#166534]",
  rto: "border-[#991B1B]/35 bg-[#FEF2F2] text-[#991B1B]",
  opted_out: "border-[#D4D4D4] bg-[#FAFAFA] text-[#525252]",
  closed_abuse: "border-[#D4D4D4] bg-[#FAFAFA] text-[#525252]",
  human: "border-[#9A3412]/35 bg-[#FFF7ED] text-[#9A3412]",
  succeeded: "border-[#166534]/35 bg-[#F0FDF4] text-[#166534]",
  pending: "border-[#B45309]/40 bg-[#FFFBEB] text-[#92400E]",
  in_flight: "border-[#111111]/40 bg-[#FAFAFA] text-[#111111]",
  unresolved: "border-[#991B1B]/35 bg-[#FEF2F2] text-[#991B1B]",
  failed_permanent: "border-[#991B1B]/35 bg-[#FEF2F2] text-[#991B1B]",
};

const LABELS: Record<string, string> = {
  awaiting_confirmation: "Awaiting Yes",
  opted_out: "Opted Out",
  closed_abuse: "Closed (Abuse)",
  failed_permanent: "Failed (4xx)",
  in_flight: "In Flight",
  rto: "RTO",
};

export function StatusBadge({ value }: { value: string }) {
  const cls = STATE_STYLES[value] ?? "border-[#E5E5E5] bg-[#FAFAFA] text-[#525252]";
  const label = LABELS[value] ?? value.replace(/_/g, " ");
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded border px-2 py-0.5 font-mono text-[11px] font-medium leading-4 ${
        LABELS[value] ? "" : "capitalize"
      } ${cls}`}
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

export function formatLang(lang: string): string {
  return LANG_LABELS[lang] ?? lang;
}

export function LangBadge({ lang }: { lang: string }) {
  return (
    <span className="inline-flex items-center whitespace-nowrap rounded border border-[#E5E5E5] bg-[#FAFAFA] px-1.5 py-0.5 font-mono text-[11px] font-normal leading-4 text-[#111111]">
      {formatLang(lang)}
    </span>
  );
}

export function formatAction(action: string): string {
  const map: Record<string, string> = {
    reattempt: "Re-attempt",
    address_update: "Address update",
    prepaid: "Prepaid switch",
    rto: "RTO",
  };
  return map[action] ?? formatReason(action);
}

export function formatTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  });
}

const ACRONYMS = new Set(["cod", "rto", "ndr", "tms", "awb", "upi", "ist", "pii", "http"]);

export function formatReason(code: string): string {
  return code
    .toLowerCase()
    .split("_")
    .map((w) => {
      if (!w) return "";
      if (ACRONYMS.has(w)) return w.toUpperCase();
      return w[0].toUpperCase() + w.slice(1);
    })
    .join(" ");
}
