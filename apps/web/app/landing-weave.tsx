"use client";
import { motion } from "framer-motion";

// An abstract, clearly illustrative diagram: three surveillance streams converging on one investigation.
const STREAMS = [
  { y: 60, color: "#C95353", label: "Clinical aggregates" },
  { y: 140, color: "#3575A3", label: "Wastewater" },
  { y: 220, color: "#D99B37", label: "Animal health" },
  { y: 300, color: "#176B68", label: "Environment" },
];

export function SignalWeave() {
  return (
    <div className="relative rounded-xl border border-line bg-surface p-4">
      <svg viewBox="0 0 520 360" className="h-auto w-full" role="img" aria-label="Illustration: four surveillance streams converging into one evidence-grounded investigation">
        <defs>
          <pattern id="grid" width="26" height="26" patternUnits="userSpaceOnUse"><path d="M26 0H0V26" fill="none" stroke="#E3E9EC" strokeWidth="1" /></pattern>
        </defs>
        <rect width="520" height="360" fill="url(#grid)" />
        {STREAMS.map((s, i) => {
          const pts = Array.from({ length: 12 }, (_, k) => {
            const x = 20 + k * 22;
            const bump = k > 7 ? (k - 7) * (i === 3 ? 2 : 6) : 0;
            return `${x},${s.y - Math.sin(k * 0.9 + i) * 6 - bump}`;
          }).join(" ");
          return (
            <g key={s.label}>
              <text x="20" y={s.y - 22} fontSize="11" fill="#667781">{s.label}</text>
              <polyline points={pts} fill="none" stroke={s.color} strokeWidth="2" pathLength={1} className="weave-draw" style={{ animationDelay: `${i * 0.15}s` }} />
              <path d={`M 262 ${s.y - (i === 3 ? 8 : 24)} C 330 ${s.y}, 350 180, 400 180`} fill="none" stroke={s.color} strokeWidth="1.5" strokeDasharray="3 4" opacity={0.8}
                className="weave-fade" style={{ animationDelay: `${1.2 + i * 0.12}s` }} />
            </g>
          );
        })}
        <motion.g initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} transition={{ delay: 1.9 }} style={{ transformOrigin: "450px 180px" }}>
          <rect x="400" y="138" width="104" height="84" rx="8" fill="#101A21" />
          <text x="452" y="164" textAnchor="middle" fontSize="11" fill="#fff" fontWeight="600">Investigation</text>
          <text x="452" y="182" textAnchor="middle" fontSize="10" fill="#9fb3bd">3 hypotheses</text>
          <text x="452" y="197" textAnchor="middle" fontSize="10" fill="#9fb3bd">12 evidence items</text>
          <text x="452" y="212" textAnchor="middle" fontSize="10" fill="#D99B37">awaiting review</text>
        </motion.g>
      </svg>
      <p className="mt-2 text-center text-[11px] text-muted">Illustrative diagram — not real data.</p>
    </div>
  );
}
