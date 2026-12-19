"use client";
import { animate, useReducedMotion } from "framer-motion";
import { useEffect, useRef, useState } from "react";

/** Charts animate their first draw unless the person prefers reduced motion. */
export function useChartAnimation(): { isAnimationActive: boolean; animationDuration: number; animationEasing: "ease-out" } {
  const reduce = useReducedMotion();
  return { isAnimationActive: !reduce, animationDuration: 700, animationEasing: "ease-out" };
}

/** Counts a number up from zero once, when it first appears. */
export function useCountUp(value: number, duration = 0.9): number {
  const reduce = useReducedMotion();
  const [shown, setShown] = useState(reduce ? value : 0);
  const from = useRef(0);
  useEffect(() => {
    if (reduce) { setShown(value); return; }
    const c = animate(from.current, value, { duration, ease: [0.22, 1, 0.36, 1], onUpdate: (v) => setShown(v) });
    from.current = value;
    return () => c.stop();
  }, [value, duration, reduce]);
  return shown;
}
