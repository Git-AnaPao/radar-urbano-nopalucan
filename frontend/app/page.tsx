"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Categoria, COLOR_CATEGORIA, DIAS, DIAS_CORTOS, LatLon, NIVELES, NOMBRE_CATEGORIA, NOMBRE_FUENTE, RAMPA, api, colorRiesgo, etiqueta,
  haceCuanto, hora2,
} from "@/components/util";

const Mapa = dynamic(() => import("@/components/Mapa"), {
  ssr: false,
  loading: () => <div className="grid h-full place-items-center text-sm text-tinta/60">Cargando mapa…</div>,
});

type Vista = "punto" | "trayecto" | "reporte" | "alertas" | "datos";
const VISTAS: { id: Vista; nombre: string }[] = [
  { id: "punto", nombre: "Punto" },
  { id: "trayecto", nombre: "Trayecto" },
  { id: "reporte", nombre: "Reportar" },
  { id: "alertas", nombre: "Alertas" },
  { id: "datos", nombre: "Datos" },
];

function Indice({ score, nivel }: { score: number; nivel: string }) {
  return (
    <div className="flex items-center gap-3">
      <div className="grid h-16 w-16 shrink-0 place-items-center rounded-2xl font-mono text-2xl font-bold"
        style={{ background: colorRiesgo(score), color: score > 0 && score < 50 ? "#14213D" : "#fff" }}>
        {score}
      </div>
      <div>
        <div className="text-xs uppercase tracking-wide text-tinta/60">Índice de riesgo (0–100)</div>
        <div className="text-lg font-semibold leading-tight">{etiqueta(nivel)}</div>
      </div>
    </div>
  );
}

function SimboloNivel({ n, color }: { n: number; color: string }) {
  const estilo = n === 1 ? { background: color, border: "2px solid #FBF8F1", boxShadow: `0 0 0 1px ${color}` }
    : n === 2 ? { background: `${color}73`, border: `2px solid ${color}` }
    : { background: "#FBF8F1", border: `2px dashed ${color}` };
  return <i aria-hidden className="inline-block h-3.5 w-3.5 shrink-0 rounded-full" style={estilo} />;
}

function FiltroNiveles({ niveles, setNiveles }: { niveles: number[]; setNiveles: (f: (n: number[]) => number[]) => void }) {
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Niveles de confianza">
      {NIVELES.map((n) => {
        const activo = niveles.includes(n.n);
        return (
          <button key={n.n} aria-pressed={activo} title={n.descripcion}
            onClick={() => setNiveles((v) => (activo ? v.filter((x) => x !== n.n) : [...v, n.n].sort()))}
            className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${activo ? "border-tinta bg-tinta text-papel" : "border-tinta/20 text-tinta/60"}`}>
            <SimboloNivel n={n.n} color={activo ? "#F4A300" : "#9AA3B2"} />
            {n.n}. {n.corto}
          </button>
        );
      })}
    </div>
  );
}

export default function Pagina() {
  const [estado, setEstado] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [dia, setDia] = useState(0);
  const [hora, setHora] = useState(12);
  const [listo, setListo] = useState(false);
  const [categoria, setCategoria] = useState<Categoria>("delito");   // inseguridad: eje principal
  const [capas, setCapas] = useState({ riesgo: true, negros: true, alertas: true });
  const [niveles, setNiveles] = useState<number[]>([1, 2, 3]);
  const [zonas, setZonas] = useState<any>(null);
  const [negros, setNegros] = useState<any>(null);
  const [alertas, setAlertas] = useState<any>(null);
  const [limite, setLimite] = useState<any>(null);
  const [vista, setVista] = useState<Vista>("punto");
  const [abierto, setAbierto] = useState(false);
  const [reproduciendo, setReproduciendo] = useState(false);
  const [seleccion, setSeleccion] = useState<LatLon | null>(null);
  const [consulta, setConsulta] = useState<any>(null);
  const [trayecto, setTrayecto] = useState<LatLon[]>([]);
  const [ruta, setRuta] = useState<any>(null);
  const [volarA, setVolarA] = useState<LatLon | null>(null);
  const [rep, setRep] = useState({ tipo: "", descripcion: "", punto: null as LatLon | null, enviando: false, mensaje: "", ok: false });
  const cache = useRef(new Map<string, any>());

  const cargarAlertas = useCallback(() => api("alertas").then(setAlertas).catch(() => {}), []);

  // Carga inicial
  useEffect(() => {
    const ahora = new Date();
    const q = new URLSearchParams(window.location.search);
    setDia(q.has("dia") ? Number(q.get("dia")) : (ahora.getDay() + 6) % 7);
    setHora(q.has("hora") ? Number(q.get("hora")) : ahora.getHours());
    if (q.has("lat") && q.has("lon")) {
      const p: LatLon = [Number(q.get("lat")), Number(q.get("lon"))];
      setSeleccion(p);
      setVolarA(p);
      setAbierto(true);
      if (q.get("categoria") === "vial" || q.get("categoria") === "delito") setCategoria(q.get("categoria") as Categoria);
    }
    setListo(true);
    api("estado").then(setEstado).catch((e) => setError(e.message));
    api("limite").then(setLimite).catch(() => {});
    cargarAlertas();
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
  }, [cargarAlertas]);

  useEffect(() => {
    api(`puntos-negros?categoria=${categoria}`).then(setNegros).catch(() => {});
  }, [categoria]);

  // Capa de riesgo para el día y la hora elegidos (con caché para que el control deslizante sea fluido)
  const clave = `${categoria}-${dia}-${hora}`;
  useEffect(() => {
    if (!listo) return;
    const guardado = cache.current.get(clave);
    if (guardado) return setZonas(guardado);
    let vigente = true;
    api(`zonas-riesgo?categoria=${categoria}&dia=${dia}&hora=${hora}`)
      .then((z) => {
        cache.current.set(clave, z);
        if (vigente) setZonas(z);
      })
      .catch((e) => setError(e.message));
    return () => { vigente = false; };
  }, [clave, listo, categoria, dia, hora]);

  // La consulta abierta se actualiza al mover la hora
  useEffect(() => {
    if (!seleccion) return;
    api(`predecir-punto?lat=${seleccion[0]}&lon=${seleccion[1]}&dia=${dia}&hora=${hora}`)
      .then(setConsulta)
      .catch((e) => setConsulta({ error: e.message }));
  }, [seleccion, dia, hora]);

  const evaluarRuta = useCallback((puntos: LatLon[], d: number, h: number) => {
    api("predecir-ruta", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ puntos, dia: d, hora: h }),
    }).then(setRuta).catch((e) => setRuta({ error: e.message }));
  }, []);
  useEffect(() => {
    if (trayecto.length >= 2) evaluarRuta(trayecto, dia, hora);
    else setRuta(null);
  }, [trayecto, dia, hora, evaluarRuta]);

  useEffect(() => {
    if (!reproduciendo) return;
    const t = setInterval(() => setHora((h) => (h + 1) % 24), 900);
    return () => clearInterval(t);
  }, [reproduciendo]);

  const alClic = (lat: number, lon: number) => {
    if (vista === "trayecto") setTrayecto((t) => (t.length >= 12 ? t : [...t, [lat, lon]]));
    else if (vista === "reporte") setRep((r) => ({ ...r, punto: [lat, lon], mensaje: "" }));
    else {
      setSeleccion([lat, lon]);
      setVista("punto");
      setAbierto(true);
    }
  };

  const usarGPS = () => {
    if (!navigator.geolocation) return setRep((r) => ({ ...r, mensaje: "Tu navegador no permite obtener la ubicación." }));
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const p: LatLon = [pos.coords.latitude, pos.coords.longitude];
        setRep((r) => ({ ...r, punto: p, mensaje: "" }));
        setVolarA(p);
      },
      () => setRep((r) => ({ ...r, mensaje: "No se pudo obtener tu ubicación. Toca el mapa para marcar el punto." })),
      { enableHighAccuracy: true, timeout: 10000 }
    );
  };

  const enviarReporte = async () => {
    if (!rep.tipo || !rep.punto) return;
    setRep((r) => ({ ...r, enviando: true, mensaje: "" }));
    try {
      const res = await api("reportes", {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ tipo: rep.tipo, lat: rep.punto[0], lon: rep.punto[1], descripcion: rep.descripcion }),
      });
      setRep({ tipo: "", descripcion: "", punto: null, enviando: false, ok: true, mensaje: res.mensaje });
      cargarAlertas();
    } catch (e: any) {
      setRep((r) => ({ ...r, enviando: false, ok: false, mensaje: e.message }));
    }
  };

  const centro: LatLon = estado?.centro ?? [19.2225, -97.8215];
  const nAlertas = alertas?.features.length ?? 0;
  const tiposReporte: Record<string, string> = estado?.tipos_reporte ?? {};

  return (
    <main className="relative h-[100dvh] w-full overflow-hidden">
      <div className="absolute inset-0">
        <Mapa centro={centro} zonas={zonas} claveZonas={clave} puntosNegros={negros} alertas={alertas} limite={limite}
          capas={capas} niveles={niveles} seleccion={vista === "punto" ? seleccion : null} trayecto={vista === "trayecto" ? trayecto : []}
          celdasRuta={vista === "trayecto" && ruta?.celdas ? ruta.celdas : null}
          puntoReporte={vista === "reporte" ? rep.punto : null} volarA={volarA} onClick={alClic} />
      </div>

      <section className="tarjeta absolute inset-x-2 bottom-2 z-[1000] flex max-h-[64dvh] flex-col overflow-hidden md:inset-x-auto md:bottom-3 md:left-3 md:top-3 md:max-h-none md:w-[380px]">
        {estado && !estado.geografia?.celdas && (
          <p className="bg-ambar px-4 py-1.5 text-center text-xs font-semibold text-tinta">
            Falta descargar el mapa base de OpenStreetMap (comando: python -m radar osm).
          </p>
        )}
        {estado?.geografia?.celdas > 0 && estado.incidentes.total < 30 && (
          <p className="bg-tinta/5 px-4 py-1.5 text-center text-[11px] text-tinta/80">
            Aún hay pocos incidentes registrados ({estado.incidentes.total}). Una zona sin color significa «sin registros», no «segura».
          </p>
        )}

        {/* Siempre visible: título, día, hora y categoría */}
        <div className="space-y-2.5 px-4 pb-3 pt-3">
          <div className="flex items-baseline justify-between">
            <h1 className="text-base font-bold tracking-tight">
              Radar Urbano <span className="font-normal text-tinta/60">Nopalucan</span>
            </h1>
            <div className="flex items-center gap-3">
              <Link href="/panel" className="rounded-lg bg-tinta/5 px-2.5 py-1 text-xs font-semibold hover:bg-tinta/10">
                Panel de decisiones
              </Link>
              <button className="text-xs font-semibold text-tinta/70 underline md:hidden" onClick={() => setAbierto(!abierto)}
                aria-expanded={abierto}>
                {abierto ? "Ocultar" : "Abrir"}
              </button>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <button className="boton-primario h-11 w-11 shrink-0 !p-0 text-base" onClick={() => setReproduciendo(!reproduciendo)}
              aria-label={reproduciendo ? "Pausar recorrido de horas" : "Recorrer las 24 horas"}>
              {reproduciendo ? "❚❚" : "▶"}
            </button>
            <div className="min-w-0 flex-1">
              <div className="flex items-baseline justify-between">
                <span className="font-mono text-2xl font-bold leading-none">{hora2(hora)}</span>
                <span className="text-sm text-tinta/70">{DIAS[dia]}</span>
              </div>
              <input className="hora" type="range" min={0} max={23} step={1} value={hora} aria-label="Hora del día"
                onChange={(e) => { setReproduciendo(false); setHora(Number(e.target.value)); }} />
            </div>
          </div>

          <div className="flex justify-between" role="group" aria-label="Día de la semana">
            {DIAS_CORTOS.map((d, i) => (
              <button key={i} onClick={() => setDia(i)} aria-label={DIAS[i]} aria-pressed={dia === i}
                className={`h-8 w-10 rounded-full text-xs font-bold ${dia === i ? "bg-tinta text-papel" : "bg-tinta/5 hover:bg-tinta/10"}`}>
                {d}
              </button>
            ))}
          </div>

          <div className="flex items-center justify-between gap-2">
            <div className="flex rounded-lg bg-tinta/5 p-0.5" role="group" aria-label="Tipo de riesgo">
              {(["delito", "vial", "todas"] as Categoria[]).map((c) => (
                <button key={c} onClick={() => setCategoria(c)} aria-pressed={categoria === c}
                  className={`rounded-md px-2.5 py-1 text-xs font-semibold ${categoria === c ? "bg-white shadow" : "text-tinta/60"}`}>
                  {NOMBRE_CATEGORIA[c]}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1 whitespace-nowrap text-[11px] text-tinta/70" aria-label="Escala de riesgo: de bajo a muy alto">
              Bajo
              {[...RAMPA].reverse().map((r) => (
                <i key={r.nombre} title={r.nombre} className="inline-block h-3 w-3.5 rounded-sm" style={{ background: r.color }} />
              ))}
              Muy alto
            </div>
          </div>
          {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800">{error}</p>}
        </div>

        {/* Panel desplegable */}
        <div className={`${abierto ? "flex" : "hidden"} min-h-0 flex-1 flex-col border-t border-tinta/10 md:flex`}>
          <nav className="flex gap-1 px-3 pt-2" aria-label="Secciones">
            {VISTAS.map((v) => (
              <button key={v.id} onClick={() => setVista(v.id)} aria-current={vista === v.id}
                className={`flex-1 rounded-lg px-1 py-1.5 text-xs font-semibold ${vista === v.id ? "bg-tinta text-papel" : "text-tinta/70 hover:bg-tinta/5"}`}>
                {v.nombre}
                {v.id === "alertas" && nAlertas > 0 ? ` (${nAlertas})` : ""}
              </button>
            ))}
          </nav>

          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3 text-sm">
            {vista === "punto" && (
              <>
                {!consulta && <p className="text-tinta/70">Toca cualquier punto del mapa para saber qué tan riesgoso es a las {hora2(hora)} del {DIAS[dia].toLowerCase()}.</p>}
                {consulta?.error && <p className="text-red-800">{consulta.error}</p>}
                {consulta && !consulta.error && (
                  <>
                    <Indice score={consulta.score} nivel={consulta.nivel} />
                    <p className="text-xs text-tinta/70">
                      {consulta.contexto?.localidad ? `${consulta.contexto.localidad} · ` : ""}
                      {!consulta.en_cuadricula ? "fuera de la zona analizada" : consulta.contexto.tipo_vialidad === "sin_via" ? "sin vialidades registradas en esta zona" : `vialidad: ${consulta.contexto.tipo_vialidad}`}
                      {consulta.contexto?.cruce_ferroviario ? " · cruce ferroviario" : ""}
                    </p>
                    <div className="grid grid-cols-2 gap-2">
                      {(["vial", "delito"] as const).map((c) => (
                        <div key={c} className="rounded-xl bg-tinta/5 px-3 py-2">
                          <div className="text-xs text-tinta/60">Riesgo {NOMBRE_CATEGORIA[c].toLowerCase()}</div>
                          <div className="font-mono text-xl font-bold" style={{ color: COLOR_CATEGORIA[c] }}>{consulta.detalle[c]}</div>
                        </div>
                      ))}
                    </div>
                    <div>
                      <div className="mb-1 text-xs text-tinta/60">Riesgo por hora este día (toca una barra)</div>
                      <div className="flex h-16 items-end gap-[2px]">
                        {consulta.riesgo_por_hora.map((s: number, h: number) => (
                          <button key={h} onClick={() => setHora(h)} title={`${hora2(h)}: ${s}`} aria-label={`${hora2(h)}, índice ${s}`}
                            className={`flex-1 rounded-t ${h === hora ? "ring-2 ring-tinta" : ""}`}
                            style={{ height: `${Math.max(6, s)}%`, background: colorRiesgo(s) }} />
                        ))}
                      </div>
                      <div className="flex justify-between font-mono text-[10px] text-tinta/50"><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>
                    </div>
                    {consulta.puntos_negros_cercanos.length > 0 && (
                      <div className="rounded-xl border border-tinta/15 px-3 py-2">
                        <div className="text-xs font-bold uppercase tracking-wide">Punto negro cercano</div>
                        {consulta.puntos_negros_cercanos.map((n: any, i: number) => (
                          <p key={i} className="mt-1 text-xs">
                            <b style={{ color: COLOR_CATEGORIA[n.categoria] }}>{NOMBRE_CATEGORIA[n.categoria]}:</b> {n.n_incidentes} incidentes,
                            sobre todo {etiqueta(n.tipo_frecuente).toLowerCase()}
                            {n.hora_pico != null ? `, con más frecuencia hacia las ${hora2(n.hora_pico)}` : ""}.
                          </p>
                        ))}
                      </div>
                    )}
                    {consulta.alertas_recientes_500m.length > 0 && (
                      <div>
                        <div className="text-xs font-bold uppercase tracking-wide">Alertas recientes a menos de 500 m</div>
                        {consulta.alertas_recientes_500m.map((a: any, i: number) => (
                          <p key={i} className="mt-1 text-xs">{a.titulo || etiqueta(a.tipo)} · {haceCuanto(a.ocurrido_en)}</p>
                        ))}
                      </div>
                    )}
                    <p className="text-[11px] leading-snug text-tinta/60">{consulta.aviso}</p>
                  </>
                )}
              </>
            )}

            {vista === "trayecto" && (
              <>
                <p className="text-tinta/70">Toca el mapa para marcar los puntos de tu recorrido (origen, pasos intermedios y destino). El trazo es en línea recta entre puntos.</p>
                <div className="flex gap-2">
                  <button className="boton-suave" disabled={!trayecto.length} onClick={() => setTrayecto((t) => t.slice(0, -1))}>Quitar último</button>
                  <button className="boton-suave" disabled={!trayecto.length} onClick={() => setTrayecto([])}>Borrar trayecto</button>
                </div>
                {ruta?.error && <p className="text-red-800">{ruta.error}</p>}
                {ruta && !ruta.error && (
                  <>
                    <Indice score={ruta.score_maximo} nivel={ruta.nivel} />
                    <ul className="space-y-1 text-xs">
                      <li>Índice más alto del recorrido: <b>{ruta.score_maximo}</b> (promedio {ruta.score_promedio}) a las {hora2(hora)}.</li>
                      <li><b>{ruta.celdas_riesgo_alto}</b> de {ruta.celdas_recorridas} zonas cruzadas tienen riesgo alto o muy alto.</li>
                      <li>Tramo más riesgoso: vial {ruta.tramo_mas_riesgoso.vial}, delito {ruta.tramo_mas_riesgoso.delito}.</li>
                    </ul>
                    <p className="text-[11px] text-tinta/60">Mueve la hora para comparar el mismo recorrido en otro horario.</p>
                  </>
                )}
              </>
            )}

            {vista === "reporte" && (
              <>
                <p className="text-tinta/70">Marca el lugar en el mapa o usa tu ubicación, elige el tipo y envía. No se guarda tu nombre ni tu teléfono.</p>
                <button className="boton-suave w-full" onClick={usarGPS}>Usar mi ubicación actual</button>
                <p className="text-xs">{rep.punto ? `Punto marcado: ${rep.punto[0].toFixed(5)}, ${rep.punto[1].toFixed(5)}` : "Aún no has marcado un punto."}</p>
                <div className="grid grid-cols-2 gap-1.5">
                  {Object.keys(tiposReporte).map((t) => (
                    <button key={t} onClick={() => setRep((r) => ({ ...r, tipo: t }))} aria-pressed={rep.tipo === t}
                      className={`rounded-lg border px-2 py-2 text-left text-xs font-semibold ${rep.tipo === t ? "border-tinta bg-tinta text-papel" : "border-tinta/15 hover:bg-tinta/5"}`}>
                      {etiqueta(t)}
                    </button>
                  ))}
                </div>
                <label className="block text-xs font-semibold">
                  Descripción (opcional)
                  <textarea className="mt-1 w-full rounded-lg border border-tinta/20 bg-white p-2 text-sm font-normal" rows={2} maxLength={500}
                    value={rep.descripcion} onChange={(e) => setRep((r) => ({ ...r, descripcion: e.target.value }))} />
                </label>
                <button className="boton-primario w-full" disabled={!rep.tipo || !rep.punto || rep.enviando} onClick={enviarReporte}>
                  {rep.enviando ? "Enviando…" : "Enviar reporte"}
                </button>
                {rep.mensaje && <p className={`rounded-lg px-3 py-2 text-xs ${rep.ok ? "bg-emerald-50 text-emerald-900" : "bg-red-50 text-red-800"}`}>{rep.mensaje}</p>}
                <p className="text-[11px] text-tinta/60">En una emergencia llama al 911. Este formulario no avisa a las autoridades. Tu reporte aparece como «sin verificar» hasta que otra fuente lo confirme. <Link href="/privacidad" className="underline">Aviso de privacidad</Link>.</p>
              </>
            )}

            {vista === "alertas" && (
              <>
                <p className="text-xs text-tinta/60">Incidentes de las últimas {alertas?.horas ?? 48} horas. Filtra por nivel de confianza (también se aplica al mapa):</p>
                <FiltroNiveles niveles={niveles} setNiveles={setNiveles} />
                {nAlertas === 0 && <p className="text-tinta/70">Sin alertas recientes.</p>}
                {alertas?.features.filter((f: any) => niveles.includes(f.properties.nivel_confianza)).map((f: any) => {
                  const a = f.properties;
                  return (
                    <article key={a.id} className="rounded-xl border border-tinta/10 bg-white/70 px-3 py-2">
                      <div className="flex items-center gap-2 text-[11px] font-semibold">
                        <i className="h-2.5 w-2.5 rounded-full" style={{ background: COLOR_CATEGORIA[a.categoria] }} />
                        {NOMBRE_CATEGORIA[a.categoria]} · {etiqueta(a.tipo)}
                        <span className="ml-auto font-normal text-tinta/60">{haceCuanto(a.ocurrido_en)}</span>
                      </div>
                      <p className="mt-1 text-sm leading-snug">{a.titulo}</p>
                      <p className="mt-1 flex items-center gap-1.5 text-[11px] font-semibold">
                        <SimboloNivel n={a.nivel_confianza} color={COLOR_CATEGORIA[a.categoria]} />
                        Nivel {a.nivel_confianza}: {NIVELES[a.nivel_confianza - 1].nombre}
                        <span className="font-normal text-tinta/60">· {[...new Set(a.fuentes.map((x: any) => NOMBRE_FUENTE[x.tipo] || x.tipo))].join(", ")}</span>
                      </p>
                      <div className="mt-1 flex gap-3 text-xs">
                        {f.geometry
                          ? <button className="font-semibold underline" onClick={() => setVolarA([f.geometry.coordinates[1], f.geometry.coordinates[0]])}>Ver en el mapa</button>
                          : <span className="text-tinta/60">Sin ubicación precisa</span>}
                        {a.url && <a className="underline" href={a.url} target="_blank" rel="noreferrer">Abrir nota</a>}
                        <span className="ml-auto text-tinta/60">{a.n_fuentes} {a.n_fuentes === 1 ? "fuente" : "fuentes"}</span>
                      </div>
                    </article>
                  );
                })}
              </>
            )}

            {vista === "datos" && (
              <>
                <div className="space-y-1.5">
                  <div className="text-xs font-bold uppercase tracking-wide">Capas del mapa</div>
                  {([["riesgo", "Riesgo por zona y hora"], ["negros", "Puntos negros (contorno punteado)"], ["alertas", "Alertas recientes"]] as const).map(([k, n]) => (
                    <label key={k} className="flex items-center gap-2">
                      <input type="checkbox" className="h-4 w-4 accent-[#14213D]" checked={capas[k]} onChange={() => setCapas((c) => ({ ...c, [k]: !c[k] }))} />
                      {n}
                    </label>
                  ))}
                  <p className="text-xs text-tinta/60">
                    Contornos: <b style={{ color: COLOR_CATEGORIA.vial }}>vial</b> y <b style={{ color: COLOR_CATEGORIA.delito }}>delito</b>.
                  </p>
                </div>
                <div className="space-y-1.5">
                  <div className="text-xs font-bold uppercase tracking-wide">Niveles de confianza de los incidentes</div>
                  {NIVELES.map((n) => (
                    <p key={n.n} className="flex items-start gap-2 text-xs">
                      <SimboloNivel n={n.n} color={COLOR_CATEGORIA.vial} />
                      <span><b>{n.n}. {n.nombre}.</b> {n.descripcion}</span>
                    </p>
                  ))}
                  <p className="text-xs text-tinta/60">Los modelos aprenden solo de los niveles 1 y 2. El nivel 3 aparece como alerta, pero no cambia el índice de riesgo hasta que otra fuente lo confirma.</p>
                  <FiltroNiveles niveles={niveles} setNiveles={setNiveles} />
                </div>
                {estado && (
                  <>
                    <div>
                      <div className="text-xs font-bold uppercase tracking-wide">Incidentes con ubicación</div>
                      <p className="text-xs">{estado.incidentes.total} en total: {estado.incidentes.oficiales} de fuentes oficiales, {estado.incidentes.noticias} de medios y {estado.incidentes.reportes} de redes sociales y reportes ciudadanos.</p>
                      <p className="text-xs">Mapa base: {estado.geografia?.origen === "osm" ? "red vial real de OpenStreetMap" : "falta descargar OpenStreetMap (python -m radar osm)"} · {estado.geografia?.celdas ?? 0} hexágonos.</p>
                    </div>
                    <div>
                      <div className="text-xs font-bold uppercase tracking-wide">Modelos</div>
                      {estado.modelos.map((m: any) => (
                        <p key={m.categoria} className="mt-1 text-xs">
                          <b>{NOMBRE_CATEGORIA[m.categoria]}:</b> {m.algoritmo}, modo {m.modo}; {m.n_incidentes} incidentes ({m.n_con_hora} con hora).
                          {m.metricas_elegida?.roc_auc != null ? ` ROC-AUC en zonas no vistas: ${m.metricas_elegida.roc_auc.toFixed(2)}.` : ""} {m.variacion_horaria ? "" : "El índice no cambia con la hora por falta de datos con horario."}
                        </p>
                      ))}
                    </div>
                    {estado.datos_oficiales.length > 0 && (
                      <div>
                        <div className="text-xs font-bold uppercase tracking-wide">Datos oficiales cargados</div>
                        {estado.datos_oficiales.map((d: any) => (
                          <p key={d.fuente} className="text-xs">{d.fuente.toUpperCase()}: {d.total} registros, {d.desde}–{d.hasta} (totales del municipio, sin ubicación).</p>
                        ))}
                      </div>
                    )}
                  </>
                )}
                <p className="text-[11px] leading-snug text-tinta/60">
                  El índice compara zonas y horarios dentro del municipio; no es la probabilidad de sufrir un incidente. Una zona sin color
                  puede ser una zona sin registros, no necesariamente una zona segura. Las noticias reflejan lo que publican los medios.
                  Fuentes: OpenStreetMap, INEGI (ATUS), SESNSP, medios regionales y reportes ciudadanos.{" "}
                  <Link href="/privacidad" className="underline">Aviso de privacidad</Link> · <Link href="/panel" className="underline">Panel de decisiones</Link> · <Link href="/admin" className="underline">Acceso del equipo</Link>
                </p>
              </>
            )}
          </div>
        </div>
      </section>
    </main>
  );
}
