"use client";
// Gráficas SVG ligeras (sin librerías): líneas con cursor, mapa de calor día x hora y barra apilada.
import { useEffect, useMemo, useRef, useState } from "react";

const TINTA = "#14213D";
const TEXTO_2 = "#52514e";
const REJILLA = "#e4e1d8";
const SUPERFICIE = "#FBF8F1";

type Serie = { nombre: string; color: string; valores: (number | null)[] };

function Tooltip({ x, y, children, ancho }: { x: number; y: number; children: React.ReactNode; ancho: number }) {
  const izquierda = x > ancho * 0.6;
  return (
    <div className="pointer-events-none absolute z-10 rounded-lg bg-white px-2.5 py-1.5 text-xs shadow-lg ring-1 ring-tinta/10"
      style={{ top: y, left: izquierda ? undefined : x + 12, right: izquierda ? ancho - x + 12 : undefined }}>
      {children}
    </div>
  );
}

function escalaBonita(max: number) {
  if (max <= 0) return { tope: 1, marcas: [0, 1] };
  const paso0 = max / 4;
  const mag = 10 ** Math.floor(Math.log10(paso0));
  const paso = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((p) => p >= paso0) || paso0;
  const tope = Math.ceil(max / paso) * paso;
  const marcas = [];
  for (let v = 0; v <= tope + 1e-9; v += paso) marcas.push(Math.round(v * 100) / 100);
  return { tope, marcas };
}

export function Lineas({ etiquetas, series, alto = 220, unidad = "" }: {
  etiquetas: string[]; series: Serie[]; alto?: number; unidad?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [i, setI] = useState<number | null>(null);
  const [ancho, setAncho] = useState(640);
  useEffect(() => {
    // El SVG se dibuja al ancho real del contenedor para que el texto no se escale
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setAncho(Math.max(280, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const m = { izq: 36, der: 64, arr: 12, aba: 26 };
  const max = Math.max(1, ...series.flatMap((s) => s.valores.map((v) => v ?? 0)));
  const { tope, marcas } = escalaBonita(max);
  const n = etiquetas.length;
  const x = (k: number) => m.izq + (n <= 1 ? 0 : (k / (n - 1)) * (ancho - m.izq - m.der));
  const y = (v: number) => m.arr + (1 - v / tope) * (alto - m.arr - m.aba);
  const cadaN = Math.max(1, Math.ceil(n / Math.max(3, Math.floor(ancho / 90))));
  // Etiquetas directas al final de cada línea, separadas si se enciman
  const finales = series.map((s) => ({ s, y: s.valores[n - 1] == null ? null : y(s.valores[n - 1] as number) }))
    .filter((f) => f.y != null).sort((a, b) => (a.y as number) - (b.y as number));
  for (let k = 1; k < finales.length; k++) {
    if ((finales[k].y as number) - (finales[k - 1].y as number) < 14) finales[k].y = (finales[k - 1].y as number) + 14;
  }

  const mover = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * ancho;
    const k = Math.round(((px - m.izq) / (ancho - m.izq - m.der)) * (n - 1));
    setI(Math.max(0, Math.min(n - 1, k)));
  };

  return (
    <div ref={ref} className="relative">
      <svg viewBox={`0 0 ${ancho} ${alto}`} className="w-full touch-none" role="img"
        aria-label={`Gráfica de líneas: ${series.map((s) => s.nombre).join(", ")}`}
        onPointerMove={mover} onPointerLeave={() => setI(null)}>
        {marcas.map((v) => (
          <g key={v}>
            <line x1={m.izq} x2={ancho - m.der} y1={y(v)} y2={y(v)} stroke={REJILLA} strokeWidth={1} />
            <text x={m.izq - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill={TEXTO_2}>{v}</text>
          </g>
        ))}
        {etiquetas.map((e, k) => (k % cadaN === 0 || k === n - 1) && (
          <text key={e} x={x(k)} y={alto - 8} textAnchor="middle" fontSize={11} fill={TEXTO_2}>{e}</text>
        ))}
        {i !== null && <line x1={x(i)} x2={x(i)} y1={m.arr} y2={alto - m.aba} stroke={TINTA} strokeOpacity={0.35} />}
        {series.map((s) => {
          // Un tramo por cada racha de valores; los meses sin dato dejan un hueco visible
          const tramos: string[][] = [[]];
          s.valores.forEach((v, k) => {
            if (v == null) { if (tramos[tramos.length - 1].length) tramos.push([]); }
            else tramos[tramos.length - 1].push(`${x(k)},${y(v)}`);
          });
          const ultimo = s.valores.length - 1;
          return (
            <g key={s.nombre}>
              {tramos.filter((t) => t.length).map((t, k) => (
                <polyline key={k} points={t.join(" ")} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              ))}
              {finales.find((f) => f.s === s) && (
                <text x={x(ultimo) + 8} y={(finales.find((f) => f.s === s)!.y as number) + 4} fontSize={11} fill={TINTA} fontWeight={600}>
                  {s.nombre}
                </text>
              )}
              {i !== null && s.valores[i] != null && (
                <circle cx={x(i)} cy={y(s.valores[i] as number)} r={4.5} fill={s.color} stroke={SUPERFICIE} strokeWidth={2} />
              )}
            </g>
          );
        })}
      </svg>
      {i !== null && (
        <Tooltip x={x(i)} y={8} ancho={ancho}>
          <div className="font-semibold">{etiquetas[i]}</div>
          {series.map((s) => (
            <div key={s.nombre} className="flex items-center gap-1.5">
              <i className="inline-block h-2 w-3 rounded-sm" style={{ background: s.color }} />
              {s.nombre}: <b>{s.valores[i] ?? "—"}</b> {unidad}
            </div>
          ))}
        </Tooltip>
      )}
    </div>
  );
}

function mezcla(hex: string, t: number) {
  // Interpola de la superficie al color de la serie (rampa de un solo tono, claro -> oscuro)
  const a = [0xf3, 0xf1, 0xec];
  const b = [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16));
  return `rgb(${a.map((v, k) => Math.round(v + (b[k] - v) * t)).join(",")})`;
}

export function MapaCalor({ matriz, color, titulo }: { matriz: number[][]; color: string; titulo: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [sel, setSel] = useState<[number, number] | null>(null);
  const dias = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"];
  const max = Math.max(1, ...matriz.flat());
  const celda = 22, izq = 34, arr = 4, ancho = izq + 24 * celda + 2, alto = arr + 7 * celda + 20;
  return (
    <div ref={ref} className="relative">
      <svg viewBox={`0 0 ${ancho} ${alto}`} className="w-full" role="img" aria-label={`Mapa de calor día y hora: ${titulo}`}
        onPointerLeave={() => setSel(null)}>
        {matriz.map((fila, d) => (
          <g key={d}>
            <text x={izq - 6} y={arr + d * celda + celda / 2 + 4} textAnchor="end" fontSize={10} fill={TEXTO_2}>{dias[d]}</text>
            {fila.map((v, h) => (
              <rect key={h} x={izq + h * celda + 1} y={arr + d * celda + 1} width={celda - 2} height={celda - 2} rx={3}
                fill={v === 0 ? "#f3f1ec" : mezcla(color, 0.15 + 0.85 * (v / max))}
                stroke={sel && sel[0] === d && sel[1] === h ? TINTA : "none"} strokeWidth={1.5}
                onPointerEnter={() => setSel([d, h])} />
            ))}
          </g>
        ))}
        {[0, 6, 12, 18, 23].map((h) => (
          <text key={h} x={izq + h * celda + celda / 2} y={alto - 4} textAnchor="middle" fontSize={10} fill={TEXTO_2}>
            {String(h).padStart(2, "0")}
          </text>
        ))}
      </svg>
      {sel && (
        <Tooltip x={((izq + sel[1] * celda) / ancho) * (ref.current?.clientWidth || ancho)}
          y={((arr + sel[0] * celda) / alto) * (ref.current?.clientHeight || alto) - 36} ancho={ref.current?.clientWidth || ancho}>
          {dias[sel[0]]} {String(sel[1]).padStart(2, "0")}:00 — <b>{matriz[sel[0]][sel[1]]}</b> incidentes
        </Tooltip>
      )}
      <div className="mt-1 flex items-center gap-2 text-[11px] text-tinta/60">
        0
        <span className="inline-block h-2 w-24 rounded" style={{ background: `linear-gradient(90deg, ${mezcla(color, 0.15)}, ${color})` }} />
        {max} incidentes
      </div>
    </div>
  );
}

export function BarraNiveles({ partes }: { partes: { nombre: string; valor: number; color: string; textura?: boolean }[] }) {
  const total = partes.reduce((a, p) => a + p.valor, 0) || 1;
  const ids = useMemo(() => Math.random().toString(36).slice(2), []);
  return (
    <div>
      <svg viewBox="0 0 300 14" className="w-full" preserveAspectRatio="none" role="img"
        aria-label={partes.map((p) => `${p.nombre}: ${p.valor}`).join(", ")}>
        <defs>
          <pattern id={`t${ids}`} width="4" height="4" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="4" height="4" fill="#FBF8F1" />
            <line x1="0" y1="0" x2="0" y2="4" stroke="#9AA3B2" strokeWidth="1.6" />
          </pattern>
        </defs>
        {(() => {
          let x = 0;
          return partes.map((p) => {
            const w = (p.valor / total) * 300;
            const r = <rect key={p.nombre} x={x + 1} y={0} width={Math.max(0, w - 2)} height={14} rx={3}
              fill={p.textura ? `url(#t${ids})` : p.color} />;
            x += w;
            return r;
          });
        })()}
      </svg>
      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-tinta/70">
        {partes.map((p) => (
          <span key={p.nombre} className="flex items-center gap-1">
            <i className="inline-block h-2.5 w-2.5 rounded-sm ring-1 ring-tinta/20" style={{ background: p.textura ? "#e4e1d8" : p.color }} />
            {p.nombre}: <b className="text-tinta">{p.valor}</b>
          </span>
        ))}
      </div>
    </div>
  );
}
