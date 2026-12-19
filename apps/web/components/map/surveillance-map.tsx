"use client";
import type { Map as MLMap, GeoJSONSource, MapLayerMouseEvent } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { STREAM_COLORS, titleCase } from "@/lib/format";

export type MapPoint = {
  id: string; lat: number; lon: number; layer: string; label: string; synthetic: boolean; value?: string; extra?: Record<string, unknown>; emphasis?: number;
};

const BASEMAP = "https://tiles.openfreemap.org/styles/positron";
const FALLBACK_STYLE = { version: 8 as const, sources: {}, layers: [{ id: "bg", type: "background" as const, paint: { "background-color": "#EEF2F3" } }] };
const LAYER_COLORS: Record<string, string> = { ...STREAM_COLORS, sites: "#17252D", candidates: "#D99B37", investigations: "#C95353", signals: "#C95353" };

export function SurveillanceMap({ points, layers, height = 460, onSelect, fitKey, defaultHidden = [] }: {
  points: MapPoint[]; layers: string[]; height?: number; onSelect?: (p: MapPoint) => void; fitKey?: string; defaultHidden?: string[];
}) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const [hidden, setHidden] = useState<Set<string>>(new Set(defaultHidden));
  const [basemapFailed, setBasemapFailed] = useState(false);
  const selectRef = useRef(onSelect);
  selectRef.current = onSelect;
  const pointsRef = useRef(points);
  pointsRef.current = points;

  useEffect(() => {
    let cancelled = false;
    let cleanupBreathe = () => {};
    (async () => {
      const maplibre = (await import("maplibre-gl")).default;
      if (cancelled || !el.current) return;
      const m = new maplibre.Map({ container: el.current, style: BASEMAP, center: [0, 20], zoom: 1.4, attributionControl: { compact: true } });
      map.current = m;
      m.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");
      let fellBack = false;
      let breatheId = 0;
      cleanupBreathe = () => cancelAnimationFrame(breatheId);
      m.on("error", (e) => {
        if (!fellBack && !m.isStyleLoaded() && String(e.error?.message ?? "").length) {
          fellBack = true;
          setBasemapFailed(true);
          m.setStyle(FALLBACK_STYLE);
        }
      });
      const init = () => {
        if (m.getSource("pts")) return;
        m.addSource("pts", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
        m.addLayer({ id: "pts-halo", type: "circle", source: "pts", filter: [">", ["get", "emphasis"], 0],
          paint: { "circle-radius": ["+", 10, ["*", 4, ["get", "emphasis"]]], "circle-color": ["get", "color"], "circle-opacity": 0 } });
        m.addLayer({ id: "pts", type: "circle", source: "pts", paint: {
          "circle-radius": ["case", ["==", ["get", "layer"], "candidates"], 5, ["==", ["get", "layer"], "sites"], 4, 6.5],
          // Real records are solid; simulated records are hollow (white fill, coloured ring).
          "circle-color": ["case", ["get", "synthetic"], "#ffffff", ["get", "color"]],
          "circle-stroke-color": ["get", "color"], "circle-stroke-width": ["case", ["get", "synthetic"], 2.5, 1.2],
          "circle-opacity": 0, "circle-stroke-opacity": 0 } });
        m.setPaintProperty("pts", "circle-opacity-transition", { duration: 600, delay: 0 });
        m.setPaintProperty("pts", "circle-stroke-opacity-transition", { duration: 600, delay: 0 });
        m.setPaintProperty("pts-halo", "circle-opacity-transition", { duration: 900, delay: 300 });
        // Points fade in once; active signals then breathe gently so they are easy to find (off with reduced motion).
        requestAnimationFrame(() => {
          m.setPaintProperty("pts", "circle-opacity", 0.95);
          m.setPaintProperty("pts", "circle-stroke-opacity", 1);
          m.setPaintProperty("pts-halo", "circle-opacity", 0.15);
        });
        if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
          const t0 = performance.now();
          const breathe = (t: number) => {
            if (!map.current || !m.getLayer("pts-halo")) return;
            const k = 0.5 + 0.5 * Math.sin(((t - t0) / 1600) * Math.PI * 2);
            m.setPaintProperty("pts-halo", "circle-radius", ["+", 9 + 4 * k, ["*", 4, ["get", "emphasis"]]]);
            if (t - t0 > 1200) m.setPaintProperty("pts-halo", "circle-opacity", 0.1 + 0.1 * (1 - k));
            breatheId = requestAnimationFrame(breathe);
          };
          breatheId = requestAnimationFrame(breathe);
        }
        m.on("click", "pts", (e: MapLayerMouseEvent) => {
          const f = e.features?.[0];
          if (!f) return;
          const p = pointsRef.current.find((x) => x.id === f.properties?.id);
          if (p && selectRef.current) selectRef.current(p);
          new maplibre.Popup({ closeButton: false, offset: 10 }).setLngLat(e.lngLat)
            .setHTML(`<div style="font-size:12px;max-width:240px"><div style="font-weight:600">${escapeHtml(String(f.properties?.label ?? ""))}</div>
              <div style="color:#667781">${escapeHtml(titleCase(String(f.properties?.layer)))}${f.properties?.value ? " · " + escapeHtml(String(f.properties.value)) : ""}</div>
              ${f.properties?.synthetic ? '<div style="color:#7a5ea8;font-weight:600;margin-top:2px">SIMULATED DATA</div>' : ""}</div>`).addTo(m);
        });
        m.on("mouseenter", "pts", () => (m.getCanvas().style.cursor = "pointer"));
        m.on("mouseleave", "pts", () => (m.getCanvas().style.cursor = ""));
        setReady(true);
      };
      m.on("load", init);
      m.on("style.load", init);
    })();
    return () => {
      cancelled = true;
      cleanupBreathe();
      map.current?.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const src = m.getSource("pts") as GeoJSONSource | undefined;
    if (!src) return;
    const visible = points.filter((p) => !hidden.has(p.layer));
    src.setData({ type: "FeatureCollection", features: visible.map((p) => ({ type: "Feature", geometry: { type: "Point", coordinates: [p.lon, p.lat] },
      properties: { id: p.id, layer: p.layer, label: p.label, synthetic: p.synthetic, value: p.value ?? "", color: LAYER_COLORS[p.layer] ?? "#667781", emphasis: p.emphasis ?? 0 } })) });
  }, [points, hidden, ready]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !points.length) return;
    const lons = points.map((p) => p.lon), lats = points.map((p) => p.lat);
    const bounds: [[number, number], [number, number]] = [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]];
    m.fitBounds(bounds, { padding: 50, maxZoom: 9, duration: 600 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, fitKey, points.length]);

  const anySynthetic = points.some((p) => p.synthetic);
  const anyReal = points.some((p) => !p.synthetic);
  return (
    <div className="relative overflow-hidden rounded-lg border border-line" style={{ height }}>
      <div ref={el} className="h-full w-full" role="region" aria-label="Surveillance map" />
      <div className="absolute left-3 top-3 max-w-[240px] rounded-md border border-line bg-surface/95 p-2.5 text-xs shadow-sm backdrop-blur">
        <p className="mb-1.5 font-semibold">Layers</p>
        <div className="space-y-1">
          {layers.map((l) => {
            const count = points.filter((p) => p.layer === l).length;
            return (
              <label key={l} className="flex cursor-pointer items-center gap-2">
                <input type="checkbox" checked={!hidden.has(l)} onChange={() => setHidden((h) => { const n = new Set(h); if (n.has(l)) n.delete(l); else n.add(l); return n; })} className="accent-[#176B68]" />
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: LAYER_COLORS[l] ?? "#667781" }} aria-hidden />
                <span className="flex-1">{titleCase(l)}</span>
                <span className="num text-muted">{count}</span>
              </label>
            );
          })}
        </div>
        <div className="mt-2 space-y-1 border-t border-line pt-2 text-[11px] text-muted">
          <p className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full bg-ink" aria-hidden />Solid: real source record {anyReal ? "" : "(none shown)"}</p>
          <p className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full border-2 border-synthetic bg-white" aria-hidden />Hollow: simulated {anySynthetic ? "" : "(none shown)"}</p>
        </div>
      </div>
      {basemapFailed && <p className="absolute bottom-2 left-3 rounded bg-surface/90 px-2 py-1 text-[11px] text-muted">Basemap tiles unavailable — showing points only.</p>}
      {!points.length && <div className="absolute inset-0 flex items-center justify-center text-sm text-muted">No geocoded observations for the current filters.</div>}
    </div>
  );
}

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] as string);
}
