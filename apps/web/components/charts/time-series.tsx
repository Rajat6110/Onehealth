"use client";
import { Area, CartesianGrid, ComposedChart, Line, ReferenceArea, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";
import { fmtNum } from "@/lib/format";
import { useChartAnimation } from "@/lib/motion";

export type SeriesPoint = { week: string; value: number | null; expected?: number | null; lower?: number | null; upper?: number | null; flagged?: boolean };
export type ForecastPoint = { week: string; mean: number; lower: number; upper: number };

export function TimeSeriesChart({ data, forecast = [], unit, highlight, height = 280, description }: {
  data: SeriesPoint[]; forecast?: ForecastPoint[]; unit?: string | null; highlight?: [string, string]; height?: number; description: string;
}) {
  const anim = useChartAnimation();
  const rows = [
    ...data.map((d) => ({ ...d, band: d.lower != null && d.upper != null ? [d.lower, d.upper] : null, flaggedValue: d.flagged ? d.value : null })),
    ...forecast.map((f) => ({ week: f.week, forecast: f.mean, fband: [f.lower, f.upper] })),
  ];
  return (
    <figure>
      <div style={{ height }} role="img" aria-label={description}>
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={rows} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="#E3E9EC" vertical={false} />
            <XAxis dataKey="week" tick={{ fontSize: 11, fill: "#667781" }} tickFormatter={(w: string) => w.slice(2, 7)} minTickGap={28} />
            <YAxis tick={{ fontSize: 11, fill: "#667781" }} tickFormatter={(v: number) => fmtNum(v, 0)} width={48} />
            <Tooltip contentStyle={{ fontSize: 12, borderRadius: 6, borderColor: "#E3E9EC" }}
              formatter={(v: unknown, name: string) => [Array.isArray(v) ? `${fmtNum(v[0] as number)} – ${fmtNum(v[1] as number)}` : fmtNum(v as number), name]} />
            {highlight && <ReferenceArea x1={highlight[0]} x2={highlight[1]} fill="#D99B37" fillOpacity={0.12} />}
            <Area dataKey="band" name="Expected range (±2 robust SD)" stroke="none" fill="#176B68" fillOpacity={0.1} {...anim} />
            <Line dataKey="expected" name="Seasonal expectation" stroke="#176B68" strokeDasharray="4 3" dot={false} strokeWidth={1.5} {...anim} />
            <Line dataKey="value" name={`Observed${unit ? ` (${unit})` : ""}`} stroke="#17252D" dot={false} strokeWidth={1.8} connectNulls={false} {...anim} />
            <Scatter dataKey="flaggedValue" name="Anomalous week" fill="#C95353" />
            <Area dataKey="fband" name="Forecast 80% interval" stroke="none" fill="#3575A3" fillOpacity={0.12} {...anim} />
            <Line dataKey="forecast" name="Forecast" stroke="#3575A3" strokeDasharray="2 3" dot={false} {...anim} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-muted">
        <span><span className="mr-1 inline-block h-0.5 w-4 bg-ink align-middle" />Observed</span>
        <span><span className="mr-1 inline-block h-0.5 w-4 border-t-2 border-dashed border-accent align-middle" />Seasonal expectation</span>
        <span><span className="mr-1 inline-block h-2 w-4 bg-accent/15 align-middle" />Expected range</span>
        <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-critical align-middle" />Flagged week (≥2 detectors)</span>
        {forecast.length > 0 && <span><span className="mr-1 inline-block h-0.5 w-4 border-t-2 border-dotted border-secondary align-middle" />4-week forecast</span>}
      </figcaption>
    </figure>
  );
}
