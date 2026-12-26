import type { Metrics } from "@/lib/types";

export function MetricsCards({ metrics }: { metrics: Metrics | null }) {
  if (!metrics) {
    return (
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-[#E5E5E5] bg-[#E5E5E5] sm:grid-cols-3 lg:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="h-[92px] animate-pulse bg-[#FAFAFA] p-4" />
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
      tone: "text-[#111111]",
    },
    {
      label: "Resolved",
      value: metrics.resolved.toString(),
      sub: `${metrics.rto} RTO · ${metrics.opted_out} opted out`,
      tone: "text-[#111111]",
    },
    {
      label: "Rescued",
      value: metrics.rescued.toString(),
      sub: `${metrics.rescued_pct_of_contacted}% of contacted`,
      tone: "text-[#166534]",
    },
    {
      label: "Rescue rate",
      value: `${metrics.rescued_pct_of_resolved}%`,
      sub: "Of resolved, excl. opt-out",
      tone: metrics.rescued_pct_of_resolved >= 70 ? "text-[#166534]" : "text-[#111111]",
    },
    {
      label: "Median TTR",
      value: `${metrics.median_time_to_resolve_minutes}m`,
      sub: "Target < 120m",
      tone: "text-[#111111]",
    },
    {
      label: "Est. cost / rescue",
      value: `₹${metrics.estimated_cost_per_rescue_inr.toFixed(2)}`,
      sub: `Target ≤ ₹${metrics.cost_target_inr.toFixed(0)} · ₹${metrics.total_estimated_cost_inr.toFixed(2)} total`,
      tone: overBudget ? "text-[#991B1B]" : "text-[#166534]",
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-[#E5E5E5] bg-[#E5E5E5] sm:grid-cols-3 lg:grid-cols-6">
      {cards.map((c) => (
        <div key={c.label} className="bg-white p-4">
          <p className="text-xs font-medium text-[#525252]">{c.label}</p>
          <p
            className={`mt-1.5 font-mono text-2xl font-medium tabular-nums tracking-tight ${c.tone}`}
          >
            {c.value}
          </p>
          <p className="mt-1 text-[11px] leading-4 text-[#666666]">{c.sub}</p>
        </div>
      ))}
    </div>
  );
}
