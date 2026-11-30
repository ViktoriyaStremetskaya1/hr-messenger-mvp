import { useMemo, useRef, useState } from 'react';
import './charts.css';

const fmt = (n: number) => n.toLocaleString('ru-RU');

// ---------- Воронка: горизонтальные столбцы, одна серия ----------

export interface FunnelStep { key: string; label: string; value: number; ofTotal: number | null; ofPrev: number | null }

export function FunnelChart({ steps }: { steps: FunnelStep[] }) {
  const [tip, setTip] = useState<{ i: number; x: number; y: number } | null>(null);
  const max = Math.max(1, ...steps.map((s) => s.value));
  const rowH = 34, labelW = 130, valueW = 110, W = 640;
  const barW = W - labelW - valueW;
  const H = steps.length * rowH;
  return (
    <div className="viz-root">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Воронка рассылок">
        {steps.map((s, i) => {
          const w = s.value > 0 ? Math.max(4, (s.value / max) * barW) : 0;
          const y = i * rowH + 7;
          return (
            <g key={s.key}>
              <text x={labelW - 10} y={y + 14} textAnchor="end" fontSize="13" fill="var(--viz-text)">{s.label}</text>
              <line x1={labelW} x2={labelW} y1={i * rowH} y2={(i + 1) * rowH} stroke="var(--viz-axis)" />
              {w > 0 && (
                <path className="viz-bar" tabIndex={0}
                  d={`M${labelW},${y} h${w - 4} a4,4 0 0 1 4,4 v12 a4,4 0 0 1 -4,4 h${-(w - 4)} z`}
                  fill="var(--viz-s1)"
                  onPointerMove={(e) => setTip({ i, x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY })}
                  onPointerLeave={() => setTip(null)} onFocus={() => setTip({ i, x: labelW + w, y })} onBlur={() => setTip(null)} />
              )}
              {/* прозрачная зона наведения шире столбца */}
              <rect x={labelW} y={i * rowH} width={barW} height={rowH} fill="transparent"
                onPointerMove={(e) => setTip({ i, x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY })} onPointerLeave={() => setTip(null)} />
              <text x={labelW + w + 8} y={y + 14} fontSize="13" fontWeight={600} fill="var(--viz-text)">
                {fmt(s.value)}
                {i > 0 && s.ofTotal != null && <tspan fontWeight={400} fill="var(--viz-text-2)">{`  ${s.ofTotal}%`}</tspan>}
              </text>
            </g>
          );
        })}
      </svg>
      {tip && steps[tip.i] && (
        <div className="viz-tip" style={{ left: Math.min(tip.x + 12, 460), top: tip.y + 8 }}>
          <div style={{ fontWeight: 600, marginBottom: 2 }}>{steps[tip.i].label}</div>
          <div className="row"><span className="lbl">Кандидатов</span><span className="val">{fmt(steps[tip.i].value)}</span></div>
          {tip.i > 0 && <div className="row"><span className="lbl">От отправленных</span><span className="val">{steps[tip.i].ofTotal ?? '—'}%</span></div>}
          {tip.i > 0 && <div className="row"><span className="lbl">От предыдущего шага</span><span className="val">{steps[tip.i].ofPrev ?? '—'}%</span></div>}
        </div>
      )}
    </div>
  );
}

// ---------- Динамика по дням: линии, одна ось ----------

export interface Series { key: string; label: string; color: string }

export function LineChart({ data, series, xKey }: { data: Record<string, number | string>[]; series: Series[]; xKey: string }) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 240, m = { l: 36, r: 96, t: 10, b: 24 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const max = useMemo(() => {
    const v = Math.max(1, ...data.flatMap((d) => series.map((s) => Number(d[s.key]) || 0)));
    const step = v <= 5 ? 1 : v <= 10 ? 2 : Math.pow(10, Math.floor(Math.log10(v))) * (v / Math.pow(10, Math.floor(Math.log10(v))) > 5 ? 2 : 1);
    return Math.ceil(v / step) * step;
  }, [data, series]);
  const x = (i: number) => m.l + (data.length <= 1 ? iw / 2 : (i * iw) / (data.length - 1));
  const y = (v: number) => m.t + ih - (v / max) * ih;
  const ticks = Array.from(new Set([0, max / 2, max].map((t) => Math.round(t))));
  const day = (s: string) => new Date(s).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });
  const labelEvery = Math.max(1, Math.ceil(data.length / 8));

  // подписи на конце линий без наложений
  const ends = series.map((s) => ({ s, y: y(Number(data[data.length - 1]?.[s.key]) || 0) })).sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 13) ends[i].y = ends[i - 1].y + 13;
  const bottom = m.t + ih;
  for (let i = ends.length - 1; i >= 0; i--) {  // не уходить ниже оси: сдвигаем стопку вверх
    const limit = i === ends.length - 1 ? bottom : ends[i + 1].y - 13;
    if (ends[i].y > limit) ends[i].y = limit;
  }
  const showX = (i: number) => i === data.length - 1 || (i % labelEvery === 0 && data.length - 1 - i >= labelEvery * 0.7);

  const onMove = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.round(((px - m.l) / iw) * (data.length - 1));
    setHover(Math.max(0, Math.min(data.length - 1, i)));
  };

  return (
    <div className="viz-root">
      <div className="viz-legend" style={{ marginBottom: 6 }}>
        {series.map((s) => <span key={s.key}><span className="k" style={{ background: s.color }} />{s.label}</span>)}
      </div>
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Динамика по дням"
        onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={m.l} x2={W - m.r} y1={y(t)} y2={y(t)} stroke={t === 0 ? 'var(--viz-axis)' : 'var(--viz-grid)'} />
            <text x={m.l - 6} y={y(t) + 4} fontSize="11" textAnchor="end" fill="var(--viz-text-2)">{t}</text>
          </g>
        ))}
        {data.map((d, i) => showX(i) && (
          <text key={i} x={x(i)} y={H - 6} fontSize="11" textAnchor="middle" fill="var(--viz-text-2)">{day(String(d[xKey]))}</text>
        ))}
        {series.map((s) => (
          <polyline key={s.key} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
            points={data.map((d, i) => `${x(i)},${y(Number(d[s.key]) || 0)}`).join(' ')} />
        ))}
        {ends.map(({ s, y: ly }) => (
          <text key={s.key} x={W - m.r + 8} y={ly + 4} fontSize="11" fill="var(--viz-text)">{s.label}</text>
        ))}
        {hover != null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={m.t} y2={m.t + ih} stroke="var(--viz-axis)" />
            {series.map((s) => (
              <circle key={s.key} cx={x(hover)} cy={y(Number(data[hover][s.key]) || 0)} r={4} fill={s.color} stroke="var(--viz-surface)" strokeWidth={2} />
            ))}
          </g>
        )}
      </svg>
      {hover != null && (
        <div className="viz-tip" style={{ left: `${Math.min((x(hover) / W) * 100, 70)}%`, top: 24 }}>
          <div style={{ fontWeight: 600, marginBottom: 2 }}>{day(String(data[hover][xKey]))}</div>
          {series.map((s) => (
            <div className="row" key={s.key}><span className="key" style={{ background: s.color }} /><span className="lbl">{s.label}</span>
              <span className="val">{fmt(Number(data[hover][s.key]) || 0)}</span></div>
          ))}
        </div>
      )}
    </div>
  );
}
