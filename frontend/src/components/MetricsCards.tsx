import type { Metrics } from "@/lib/types";

export function MetricsCards({ metrics }: { metrics: Metrics | null }) {
  if (!metrics) {
    return (
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => (
          <div
            key={i}
            className="h-24 animate-pulse rounded-xl border border-slate-200 bg-white p-4"
          />
        ))}
      </div>
    );
  }

  const overBudget =
    metrics.rescued > 0 && metrics.estimated_cost_per_rescue_inr > metrics.cost_target_inr;

  const cards = [
    {
      label: "Contacted",
      value: metrics.contacted.toString(),
      sub: `${metrics.human} in human queue`,
      tone: "text-slate-900",
    },
    {
      label: "Resolved",
      value: metrics.resolved.toString(),
      sub: `${metrics.rto} RTO · ${metrics.opted_out} opted out`,
      tone: "text-slate-900",
    },
    {
      label: "Rescued",
      value: metrics.rescued.toString(),
      sub: `${metrics.rescued_pct_of_contacted}% of contacted`,
      tone: "text-emerald-700",
    },
    {
      label: "Rescued % (resolved)",
      value: `${metrics.rescued_pct_of_resolved}%`,
      sub: "Excl. open & opted out",
      tone: metrics.rescued_pct_of_resolved >= 70 ? "text-emerald-700" : "text-slate-900",
    },
    {
      label: "Median TTR",
      value: `${metrics.median_time_to_resolve_minutes}m`,
      sub: "Target < 120m",
      tone: "text-slate-900",
    },
    {
      label: "Est. Cost / Rescue",
      value: `₹${metrics.estimated_cost_per_rescue_inr.toFixed(2)}`,
      sub: `Target ≤ ₹${metrics.cost_target_inr.toFixed(0)} · ₹${metrics.total_estimated_cost_inr.toFixed(2)} total`,
      tone: overBudget ? "text-rose-700" : "text-emerald-700",
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {cards.map((c) => (
        <div key={c.label} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <p className="text-xs font-medium text-slate-500">{c.label}</p>
          <p className={`mt-1 text-2xl font-semibold tabular-nums ${c.tone}`}>{c.value}</p>
          <p className="mt-1 text-[11px] text-slate-500">{c.sub}</p>
        </div>
      ))}
    </div>
  );
}
