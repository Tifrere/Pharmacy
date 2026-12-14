"use client";
import { useId, useMemo, useState } from "react";

/* Graphiques SVG sans dépendance : une seule série, une seule couleur (cyan),
   grille discrète, info-bulle au survol, cibles de survol plus larges que les marques. */

const CYAN = "#22e4ff";

export function Sparkline({ values, height = 34 }: { values: number[]; height?: number }) {
  const id = useId();
  if (values.length < 2) return <div style={{ height }} />;
  const w = 120;
  const max = Math.max(...values, 1);
  const min = Math.min(...values);
  const pts = values.map((v, i) => [
    (i / (values.length - 1)) * w,
    height - 3 - ((v - min) / (max - min || 1)) * (height - 6),
  ]);
  const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  return (
    <svg viewBox={`0 0 ${w} ${height}`} className="w-full" style={{ height }} aria-hidden>
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0" stopColor={CYAN} stopOpacity=".35" />
          <stop offset="1" stopColor={CYAN} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${line}L${w},${height}L0,${height}Z`} fill={`url(#${id})`} />
      <path d={line} fill="none" stroke={CYAN} strokeWidth={1.5} strokeLinejoin="round" />
    </svg>
  );
}

type Point = { label: string; value: number | null; detail?: string };

export function AreaChart({
  points,
  format,
  height = 300,
  ariaLabel,
}: {
  points: Point[];
  format: (v: number) => string;
  height?: number;
  ariaLabel: string;
}) {
  const id = useId();
  const [hover, setHover] = useState<number | null>(null);
  const W = 760;
  const pad = { l: 88, r: 16, t: 12, b: 28 };
  const iw = W - pad.l - pad.r;
  const ih = height - pad.t - pad.b;

  const { max, ticks } = useMemo(() => {
    const vals = points.map((p) => p.value ?? 0);
    const rawMax = Math.max(...vals, 1);
    const step = niceStep(rawMax / 4);
    const m = Math.ceil(rawMax / step) * step;
    return { max: m, ticks: Array.from({ length: Math.round(m / step) + 1 }, (_, i) => i * step) };
  }, [points]);

  const x = (i: number) => pad.l + (points.length < 2 ? iw / 2 : (i / (points.length - 1)) * iw);
  const y = (v: number) => pad.t + ih - (v / max) * ih;

  const segs: string[] = [];
  let cur = "";
  points.forEach((p, i) => {
    if (p.value === null) {
      if (cur) segs.push(cur);
      cur = "";
      return;
    }
    cur += `${cur ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`;
  });
  if (cur) segs.push(cur);
  const line = segs.join("");
  const firstIdx = points.findIndex((p) => p.value !== null);
  const lastIdx = points.length - 1 - [...points].reverse().findIndex((p) => p.value !== null);
  const area =
    firstIdx >= 0 && segs.length === 1
      ? `${line}L${x(lastIdx)},${pad.t + ih}L${x(firstIdx)},${pad.t + ih}Z`
      : "";
  const labelEvery = Math.max(1, Math.ceil(points.length / 8));
  const h = hover !== null ? points[hover] : null;

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${W} ${height}`}
        className="w-full"
        role="img"
        aria-label={ariaLabel}
        onMouseLeave={() => setHover(null)}
      >
        <defs>
          <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor={CYAN} stopOpacity=".28" />
            <stop offset="1" stopColor={CYAN} stopOpacity="0" />
          </linearGradient>
          <filter id={`${id}-glow`}>
            <feGaussianBlur stdDeviation="3" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} stroke="#1b2a3d" strokeWidth={1} />
            <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" fontSize={11} fill="#8aa0b8">
              {format(t)}
            </text>
          </g>
        ))}
        {points.map((p, i) =>
          (i % labelEvery === 0 && points.length - 1 - i >= labelEvery / 2) || i === points.length - 1 ? (
            <text key={i} x={x(i)} y={height - 8} textAnchor="middle" fontSize={11} fill="#8aa0b8">
              {p.label}
            </text>
          ) : null,
        )}
        {area && <path d={area} fill={`url(#${id})`} />}
        <path d={line} fill="none" stroke={CYAN} strokeWidth={2} strokeLinejoin="round" filter={`url(#${id}-glow)`} />
        {h && h.value !== null && hover !== null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={pad.t} y2={pad.t + ih} stroke="#8aa0b8" strokeDasharray="3 3" />
            <circle cx={x(hover)} cy={y(h.value)} r={5} fill={CYAN} stroke="#0a111c" strokeWidth={2} />
          </g>
        )}
        {points.map((_, i) => (
          <rect
            key={i}
            x={x(i) - iw / Math.max(points.length - 1, 1) / 2}
            y={pad.t}
            width={iw / Math.max(points.length - 1, 1)}
            height={ih}
            fill="transparent"
            onMouseEnter={() => setHover(i)}
          />
        ))}
      </svg>
      {h && hover !== null && (
        <div
          className="pointer-events-none absolute top-2 rounded-md border border-nx-line bg-nx-panel2/95 px-3 py-2 text-xs shadow-glow"
          style={{
            left: `${(x(hover) / W) * 100}%`,
            transform: hover > points.length / 2 ? "translateX(calc(-100% - 12px))" : "translateX(12px)",
          }}
        >
          <div className="text-nx-mute">{h.label}</div>
          <div className="font-semibold text-nx-ink">{h.value === null ? "—" : format(h.value)}</div>
          {h.detail && <div className="text-nx-mute">{h.detail}</div>}
        </div>
      )}
    </div>
  );
}

export function BarChart({
  bars,
  format,
  height = 150,
  ariaLabel,
}: {
  bars: { label: string; value: number; detail?: string; muted?: boolean }[];
  format: (v: number) => string;
  height?: number;
  ariaLabel: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 760;
  const pad = { l: 8, r: 8, t: 8, b: 22 };
  const ih = height - pad.t - pad.b;
  const slot = (W - pad.l - pad.r) / bars.length;
  const bw = Math.max(slot - 4, 2); // 2px d'espace de chaque côté
  const max = Math.max(...bars.map((b) => b.value), 1);
  const h = hover !== null ? bars[hover] : null;

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${height}`} className="w-full" role="img" aria-label={ariaLabel} onMouseLeave={() => setHover(null)}>
        <line x1={pad.l} x2={W - pad.r} y1={pad.t + ih} y2={pad.t + ih} stroke="#1b2a3d" />
        {bars.map((b, i) => {
          const bh = (b.value / max) * ih;
          const bx = pad.l + i * slot + 2;
          return (
            <g key={i} onMouseEnter={() => setHover(i)}>
              <rect x={pad.l + i * slot} y={pad.t} width={slot} height={ih + pad.b} fill="transparent" />
              {b.value > 0 && (
                <path
                  d={roundedTop(bx, pad.t + ih - bh, bw, bh, Math.min(4, bw / 2, bh))}
                  fill={CYAN}
                  opacity={b.muted ? 0.35 : hover === null || hover === i ? 1 : 0.55}
                />
              )}
              {i % 3 === 0 && (
                <text x={bx + bw / 2} y={height - 6} textAnchor="middle" fontSize={11} fill="#8aa0b8">
                  {b.label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {h && hover !== null && (
        <div
          className="pointer-events-none absolute top-0 rounded-md border border-nx-line bg-nx-panel2/95 px-3 py-2 text-xs shadow-glow"
          style={{
            left: `${((pad.l + hover * slot + slot / 2) / W) * 100}%`,
            transform: hover > bars.length / 2 ? "translateX(calc(-100% - 8px))" : "translateX(8px)",
          }}
        >
          <div className="text-nx-mute">{h.label}</div>
          <div className="font-semibold text-nx-ink">{format(h.value)}</div>
          {h.detail && <div className="text-nx-mute">{h.detail}</div>}
        </div>
      )}
    </div>
  );
}

function roundedTop(x: number, y: number, w: number, h: number, r: number) {
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function niceStep(raw: number) {
  if (raw <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const n = raw / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
}
