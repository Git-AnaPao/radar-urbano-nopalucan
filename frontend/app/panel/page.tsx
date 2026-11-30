"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BarraNiveles, Lineas, MapaCalor } from "@/components/graficas";
import { COLOR_CATEGORIA, api, colorRiesgo, etiqueta, hora2 } from "@/components/util";

type Cat = "vial" | "delito";
const NOMBRE: Record<Cat, string> = { delito: "Inseguridad", vial: "Siniestralidad vial (complemento)" };
const ICONO: Record<string, string> = { hallazgo: "●", recomendacion: "➜", advertencia: "!" };
const ETIQUETA_NARRATIVA: Record<string, string> = { hallazgo: "Hallazgo", recomendacion: "Recomendación", advertencia: "Atención" };
const NOMBRE_METRICA: Record<string, string> = {
  roc_auc: "ROC-AUC", pr_auc: "PR-AUC", f1_top5: "F1 (5 % más alto)", precision_top5: "Precisión (5 %)",
  recall_top5: "Exhaustividad (5 %)", exactitud_top5: "Exactitud (5 %)", captura_top10: "Captura en 10 %",
};

const NOMBRE_OFICIAL: Record<string, string> = {
  sesnsp: "SESNSP · Nopalucan · carpetas de investigación del fuero común",
  atus: "ATUS-INEGI · Nopalucan · accidentes en zonas urbanas",
};

const f3 = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(3));
const pct = (v: number | null | undefined) => (v == null ? "—" : `${(100 * v).toFixed(0)} %`);

function Seccion({ titulo, pregunta, children }: { titulo: string; pregunta?: string; children: React.ReactNode }) {
  return (
    <section className="tarjeta p-5">
      <h2 className="text-lg font-bold tracking-tight">{titulo}</h2>
      {pregunta && <p className="mb-3 text-sm text-tinta/60">{pregunta}</p>}
      {children}
    </section>
  );
}

function Pestanas({ cat, setCat }: { cat: Cat; setCat: (c: Cat) => void }) {
  return (
    <div className="mb-3 flex w-fit rounded-lg bg-tinta/5 p-0.5" role="tablist">
      {(["delito", "vial"] as Cat[]).map((c) => (
        <button key={c} role="tab" aria-selected={cat === c} onClick={() => setCat(c)}
          className={`rounded-md px-3 py-1 text-xs font-semibold ${cat === c ? "bg-white shadow" : "text-tinta/60"}`}>
          {NOMBRE[c]}
        </button>
      ))}
    </div>
  );
}

function TablaModelo({ m }: { m: any }) {
  const nombres = Object.keys(m.variantes);
  const claves = ["roc_auc", "pr_auc", "f1_top5", "captura_top10"];
  const cv = m.validacion_cruzada || {};
  const b = m.busqueda_hiperparametros || {};
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <table className="w-full min-w-[620px] text-left text-xs">
          <thead className="text-tinta/60">
            <tr>
              <th className="py-1.5 pr-2 font-semibold">Variante</th>
              <th className="py-1.5 pr-2 text-right font-semibold">PR-AUC validación cruzada (5 pliegues)</th>
              {claves.map((k) => <th key={k} className="py-1.5 pr-2 text-right font-semibold">{NOMBRE_METRICA[k]} prueba</th>)}
            </tr>
          </thead>
          <tbody>
            {nombres.map((n) => {
              const elegida = n === m.elegida;
              return (
                <tr key={n} className={`border-t border-tinta/10 ${elegida ? "bg-ambar/15 font-semibold" : ""}`}>
                  <td className="py-1.5 pr-2">{n}{elegida ? " ✓ elegida" : ""}</td>
                  <td className="py-1.5 pr-2 text-right font-mono">
                    {cv[n] ? `${f3(cv[n].pr_auc_media)} ± ${f3(cv[n].pr_auc_desv)}` : "—"}
                  </td>
                  {claves.map((k) => (
                    <td key={k} className="py-1.5 pr-2 text-right font-mono">
                      {k === "captura_top10" ? pct(m.variantes[n][k]) : f3(m.variantes[n][k])}
                    </td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-tinta/70">
        {m.datos_prueba?.prevalencia_prueba != null &&
          <>Prueba: {m.datos_prueba.filas_prueba} combinaciones celda-hora en zonas que el modelo no vio, con {m.datos_prueba.positivos_prueba} positivas
            (prevalencia {(100 * m.datos_prueba.prevalencia_prueba).toFixed(2)} %; un modelo al azar tendría PR-AUC ≈ {f3(m.datos_prueba.prevalencia_prueba)}). </>}
        {b.pr_auc_cv_base_media != null &&
          <>Búsqueda de hiperparámetros ({b.combinaciones} combinaciones × {b.pliegues} pliegues): PR-AUC de XGBoost
            pasó de {f3(b.pr_auc_cv_base_media)} a {f3(b.pr_auc_cv_optimizado_media)}. </>}
      </p>
      {Object.keys(m.hiperparametros || {}).length > 0 && (
        <p className="font-mono text-[11px] text-tinta/60">Hiperparámetros elegidos: {JSON.stringify(m.hiperparametros)}</p>
      )}
    </div>
  );
}

export default function Panel() {
  const [d, setD] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [catZonas, setCatZonas] = useState<Cat>("delito");
  const [catModelo, setCatModelo] = useState<Cat>("delito");

  const [urlDocs, setUrlDocs] = useState("/docs");
  useEffect(() => {
    api("panel").then(setD).catch((e) => setError(e.message));
    // En desarrollo (puerto 3000) la API está en el 8000; en producción Caddy sirve /docs en el mismo dominio
    if (window.location.port === "3000") setUrlDocs(`${window.location.protocol}//${window.location.hostname}:8000/docs`);
  }, []);

  const tendencia = useMemo(() => {
    if (!d) return null;
    const meses = Array.from(new Set<string>(d.tendencia.map((t: any) => t.mes))).sort();
    const serie = (c: Cat) => meses.map((m) => d.tendencia.find((t: any) => t.mes === m && t.categoria === c)?.total ?? 0);
    return { meses, vial: serie("vial"), delito: serie("delito") };
  }, [d]);

  const oficiales = useMemo(() => {
    if (!d || !d.oficiales.length) return null;
    // Todos los meses del periodo, aunque falten datos, para que los huecos se vean
    const presentes = Array.from(new Set<string>(d.oficiales.map((t: any) => t.mes))).sort();
    const meses: string[] = [];
    let [a, m] = presentes[0].split("-").map(Number);
    const [af, mf] = presentes[presentes.length - 1].split("-").map(Number);
    while (a < af || (a === af && m <= mf)) {
      meses.push(`${a}-${String(m).padStart(2, "0")}`);
      m += 1;
      if (m > 12) { m = 1; a += 1; }
    }
    const fuentes = Array.from(new Set<string>(d.oficiales.map((t: any) => t.fuente)));
    return { meses, fuentes, valores: (f: string) => meses.map((m) => d.oficiales.find((t: any) => t.mes === m && t.fuente === f)?.total ?? null) };
  }, [d]);

  if (error) return <main className="p-8 text-red-800">{error}</main>;
  if (!d) return <main className="grid h-[100dvh] place-items-center text-sm text-tinta/60">Cargando panel…</main>;

  const kpi = (c: Cat) => d.kpis.find((k: any) => k.categoria === c) || { total: 0, nivel_1: 0, nivel_2: 0, nivel_3: 0, ultimas_48h: 0 };
  const modelo = (nombre: string) => d.modelos.find((m: any) => m.modelo === nombre);
  const hdb = (c: Cat) => modelo(`hdbscan-${c}`);
  const nlp = modelo("nlp-noticias");

  return (
    <main className="mx-auto max-w-6xl space-y-4 px-3 py-4 md:px-6 md:py-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-tinta/60">Radar Urbano Nopalucan · Panel de decisiones</p>
          <h1 className="text-2xl font-bold tracking-tight md:text-3xl">¿Dónde y cuándo prevenir la inseguridad en el municipio?</h1>
          <p className="text-sm text-tinta/60">
            Para el ayuntamiento y Seguridad Pública. Eje principal: inseguridad; complemento: siniestralidad vial. Actualizado {new Date(d.generado_en).toLocaleString("es-MX")}.
          </p>
        </div>
        <nav className="flex gap-2">
          <Link href="/" className="boton-primario">Abrir el mapa</Link>
          <a href={urlDocs} className="boton-suave">Documentación de la API</a>
        </nav>
      </header>



      <Seccion titulo="Lo que dicen los datos" pregunta="Resumen generado automáticamente a partir de los incidentes, los modelos y la auditoría de datos.">
        <ul className="grid gap-2 md:grid-cols-2">
          {d.narrativa.map((n: any, i: number) => (
            <li key={i} className={`flex gap-2.5 rounded-xl px-3 py-2.5 text-sm ${n.tipo === "advertencia" ? "bg-ambar/15" : n.tipo === "recomendacion" ? "bg-tinta text-papel" : "bg-tinta/5"}`}>
              <span aria-hidden className="mt-0.5 font-bold">{ICONO[n.tipo]}</span>
              <span><b>{ETIQUETA_NARRATIVA[n.tipo]}.</b> {n.texto}</span>
            </li>
          ))}
        </ul>
      </Seccion>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {(["delito", "vial"] as Cat[]).map((c) => {
          const k = kpi(c);
          return (
            <div key={c} className="tarjeta p-4 md:col-span-1">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-tinta/60">
                <i className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: COLOR_CATEGORIA[c] }} />
                {NOMBRE[c].replace(" (complemento)", "")} · últimos 12 meses
              </div>
              <div className="font-mono text-4xl font-bold">{k.total}</div>
              <div className="mb-2 text-xs text-tinta/60">{k.ultimas_48h} en las últimas 48 h</div>
              <BarraNiveles partes={[
                { nombre: "Oficial", valor: k.nivel_1, color: "#14213D" },
                { nombre: "Medio/varias", valor: k.nivel_2, color: "#6b7590" },
                { nombre: "Sin verificar", valor: k.nivel_3, color: "#c9ccd3", textura: true },
              ]} />
            </div>
          );
        })}
        <div className="tarjeta p-4">
          <div className="text-xs font-semibold text-tinta/60">SESNSP · cifra oficial {d.sesnsp?.ultimo_anio ?? ""}</div>
          <div className="font-mono text-4xl font-bold">{d.sesnsp?.ultimo_total ?? "—"}</div>
          <div className="text-xs text-tinta/60">
            {d.sesnsp?.tasa_100k != null
              ? `carpetas de investigación · ${Math.round(d.sesnsp.tasa_100k)} por 100 mil habitantes`
              : "Carga los CSV municipales del SESNSP para ver la cifra oficial"}
          </div>
        </div>
        <div className="tarjeta p-4">
          <div className="text-xs font-semibold text-tinta/60">Puntos negros detectados</div>
          <div className="font-mono text-4xl font-bold">{(d.puntos_negros.vial || 0) + (d.puntos_negros.delito || 0)}</div>
          <div className="text-xs text-tinta/60">{d.puntos_negros.delito || 0} de inseguridad · {d.puntos_negros.vial || 0} viales</div>
        </div>
        <div className="tarjeta p-4">
          <div className="text-xs font-semibold text-tinta/60">Datos descartados en la limpieza</div>
          <div className="font-mono text-4xl font-bold">
            {d.calidad_datos.filas_iniciales != null ? d.calidad_datos.filas_iniciales - d.calidad_datos.filas_finales : "—"}
          </div>
          <div className="text-xs text-tinta/60">de {d.calidad_datos.filas_iniciales ?? "—"} registros (nulos, fuera del municipio, fechas inválidas, duplicados)</div>
        </div>
      </div>

      <Seccion titulo="¿Cuándo ocurre?" pregunta="Incidentes con hora conocida (niveles de confianza 1 y 2), por día de la semana y hora. Pasa el cursor sobre una celda.">
        <div className="grid gap-6 md:grid-cols-2">
          {(["delito", "vial"] as Cat[]).map((c) => (
            <div key={c}>
              <h3 className="mb-1 text-sm font-semibold">{NOMBRE[c]}</h3>
              {d.calor[c].flat().some((v: number) => v > 0)
                ? <MapaCalor matriz={d.calor[c]} color={COLOR_CATEGORIA[c]} titulo={NOMBRE[c]} />
                : <p className="rounded-lg bg-tinta/5 px-3 py-6 text-center text-xs text-tinta/60">Aún no hay incidentes con hora conocida.</p>}
            </div>
          ))}
        </div>
      </Seccion>

      <Seccion titulo="¿Cómo evoluciona?" pregunta="Incidentes georreferenciados por mes (niveles 1 y 2).">
        {tendencia && tendencia.meses.length > 1 ? (
          <>
            <div className="mb-1 flex gap-4 text-xs">
              {(["delito", "vial"] as Cat[]).map((c) => (
                <span key={c} className="flex items-center gap-1.5"><i className="inline-block h-0.5 w-4" style={{ background: COLOR_CATEGORIA[c] }} />{NOMBRE[c]}</span>
              ))}
            </div>
            <Lineas etiquetas={tendencia.meses} unidad="incidentes" series={[
              { nombre: "Inseguridad", color: COLOR_CATEGORIA.delito, valores: tendencia.delito },
              { nombre: "Vial", color: COLOR_CATEGORIA.vial, valores: tendencia.vial },
            ]} />
          </>
        ) : <p className="text-sm text-tinta/60">Aún no hay suficientes meses con datos.</p>}
        {oficiales ? (
          <div className="mt-4 space-y-4">
            <div>
              <h3 className="text-sm font-semibold">Cifras oficiales (sin ubicación)</h3>
              <p className="text-xs text-tinta/60">Totales mensuales. Cada fuente va en su propia gráfica porque miden cosas distintas y a escalas distintas.</p>
            </div>
            {oficiales.fuentes.map((f) => (
              <div key={f}>
                <h4 className="mb-1 text-xs font-semibold">{NOMBRE_OFICIAL[f] || f}</h4>
                {f === "sesnsp" && oficiales.meses.some((m) => m >= "2026-01") && oficiales.meses.some((m) => m < "2026-01") && (
                  <p className="mb-1 text-[11px] text-tinta/60">
                    Desde enero de 2026 el SESNSP usa una nueva metodología (RNID) con más tipos de delito: el cambio de nivel en 2026 no debe leerse solo como aumento o disminución.
                    Los huecos en la línea son meses sin archivo municipal publicado.
                  </p>
                )}
                <Lineas etiquetas={oficiales.meses} unidad="registros" series={[
                  { nombre: f === "atus" ? "Accidentes" : "Delitos", color: f === "atus" ? COLOR_CATEGORIA.vial : COLOR_CATEGORIA.delito,
                    valores: oficiales.valores(f) },
                ]} />
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-3 rounded-lg bg-tinta/5 px-3 py-2 text-xs text-tinta/70">
            Aún no se cargan las cifras oficiales de SESNSP y ATUS-INEGI. Al cargarlas aparecerá aquí su tendencia mensual para contrastarla con los incidentes del mapa.
          </p>
        )}
      </Seccion>

      <Seccion titulo="¿Dónde intervenir primero?" pregunta="Las 10 zonas (hexágonos de ~350 m) con mayor índice de riesgo promedio en la semana, con una acción sugerida.">
        <Pestanas cat={catZonas} setCat={setCatZonas} />
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="text-xs text-tinta/60">
              <tr>
                <th className="py-1.5 pr-2">#</th><th className="pr-2">Localidad</th><th className="pr-2">Vialidad</th>
                <th className="pr-2 text-right">Índice medio</th><th className="pr-2 text-right">Hora pico</th>
                <th className="pr-2 text-right">Incidentes</th><th className="pr-2">Más frecuente</th><th className="pr-2">Acción sugerida</th><th />
              </tr>
            </thead>
            <tbody>
              {d.zonas_criticas[catZonas].length === 0 && (
                <tr><td colSpan={9} className="py-6 text-center text-sm text-tinta/60">
                  Todavía no hay zonas con índice de riesgo: faltan incidentes ubicados de esta categoría.
                </td></tr>
              )}
              {d.zonas_criticas[catZonas].map((z: any, i: number) => (
                <tr key={z.h3} className="border-t border-tinta/10 align-top">
                  <td className="py-2 pr-2 font-mono">{i + 1}</td>
                  <td className="py-2 pr-2">{z.localidad || "Sin localidad"}</td>
                  <td className="py-2 pr-2">{etiqueta(z.tipo_vialidad)}{z.cruce_ferroviario ? " · cruce ferroviario" : ""}</td>
                  <td className="py-2 pr-2 text-right">
                    <span className="inline-block min-w-[2.5rem] rounded px-1.5 py-0.5 text-center font-mono font-bold"
                      style={{ background: colorRiesgo(z.media), color: z.media >= 50 ? "#fff" : "#14213D" }}>{Math.round(z.media)}</span>
                  </td>
                  <td className="py-2 pr-2 text-right font-mono">{hora2(z.hora_pico)}</td>
                  <td className="py-2 pr-2 text-right font-mono">{z.incidentes}</td>
                  <td className="py-2 pr-2">{etiqueta(z.tipo_frecuente || "—")}</td>
                  <td className="py-2 pr-2 text-xs">{z.recomendacion}</td>
                  <td className="py-2">
                    <Link className="whitespace-nowrap text-xs font-semibold underline"
                      href={`/?lat=${z.lat}&lon=${z.lon}&hora=${z.hora_pico}&categoria=${catZonas}`}>Ver en mapa</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Seccion>

      <Seccion titulo="Indicadores de impacto social (SEAES)" pregunta="Criterio rector: Responsabilidad social. Criterio complementario: Innovación social.">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {d.indicadores_seaes.map((i: any) => (
            <div key={i.id} className="rounded-xl bg-tinta/5 p-3">
              <div className="text-xs font-semibold text-tinta/60">{i.id} · {i.nombre}</div>
              <div className="font-mono text-2xl font-bold">{i.valor ?? "sin datos"}</div>
              <div className="text-xs text-tinta/70">{i.unidad}{i.extra != null ? ` · ${i.extra} % corroborados` : ""}</div>
              <div className="mt-1 text-[11px] text-tinta/60">Meta: {i.meta}</div>
            </div>
          ))}
        </div>
      </Seccion>

      <Seccion titulo="Auditoría de sesgo por localidad" pregunta="¿Alguna localidad queda «invisible» porque los medios no la cubren? Una zona sin registros no es necesariamente una zona segura.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead className="text-xs text-tinta/60">
              <tr><th className="py-1.5 pr-2">Localidad</th><th className="pr-2 text-right">km de vías</th><th className="pr-2 text-right">Incidentes</th>
                <th className="pr-2 text-right">Por km</th><th className="pr-2 text-right">% de medios</th><th className="pr-2 text-right">Índice medio</th><th className="pr-2">Diagnóstico</th></tr>
            </thead>
            <tbody>
              {d.auditoria.map((a: any) => (
                <tr key={a.localidad} className="border-t border-tinta/10">
                  <td className="py-1.5 pr-2">{a.localidad}</td>
                  <td className="pr-2 text-right font-mono">{a.km_vias}</td>
                  <td className="pr-2 text-right font-mono">{a.incidentes}</td>
                  <td className="pr-2 text-right font-mono">{a.incidentes_por_km ?? "—"}</td>
                  <td className="pr-2 text-right font-mono">{a.pct_medios ?? "—"}</td>
                  <td className="pr-2 text-right font-mono">{a.indice_medio}</td>
                  <td className="pr-2 text-xs">{a.alerta_subregistro ? "⚠ Posible subregistro" : "Cobertura comparable"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Seccion>

      <Seccion titulo="¿Qué tan confiables son los modelos?" pregunta="Comparación de variantes. El conjunto de prueba son zonas que ningún modelo vio al entrenar.">
        <Pestanas cat={catModelo} setCat={setCatModelo} />
        {modelo(`riesgo-${catModelo}`) && Object.keys(modelo(`riesgo-${catModelo}`).variantes).length > 0
          ? <>
              <p className="mb-2 text-xs text-tinta/70">
                {modelo(`riesgo-${catModelo}`).notas}
                {" "}El modelo aprende con casos de todo Puebla y el índice del mapa se calcula solo para las zonas de Nopalucan.
              </p>
              <TablaModelo m={modelo(`riesgo-${catModelo}`)} />
            </>
          : (
            <p className="rounded-lg bg-tinta/5 px-3 py-3 text-sm text-tinta/70">
              {modelo(`riesgo-${catModelo}`)
                ? <>Modo actual: <b>{modelo(`riesgo-${catModelo}`).modo}</b> ({modelo(`riesgo-${catModelo}`).n_incidentes} incidentes de nivel 1 y 2). </>
                : null}
              Todavía no hay incidentes suficientes para entrenar y comparar modelos supervisados (se necesitan al menos 20
              con ubicación y al menos 8 en el periodo de prueba). Con menos datos el índice se calcula por densidad.
              {" "}{modelo(`riesgo-${catModelo}`)?.notas}
            </p>
          )}
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <div>
            <h3 className="text-sm font-semibold">Puntos negros (HDBSCAN): selección de min_cluster_size</h3>
            {hdb(catModelo) && (
              <table className="mt-1 w-full text-left text-xs">
                <thead className="text-tinta/60"><tr><th className="py-1">Valor</th><th className="text-right">Grupos compactos</th><th className="text-right">Ruido</th><th className="text-right">Silueta ↑</th><th className="text-right">Davies-Bouldin ↓</th></tr></thead>
                <tbody>
                  {Object.entries(hdb(catModelo).variantes).map(([n, v]: any) => (
                    <tr key={n} className={`border-t border-tinta/10 ${n === hdb(catModelo).elegida ? "bg-ambar/15 font-semibold" : ""}`}>
                      <td className="py-1">{n.replace("min_cluster_size=", "")}{n === hdb(catModelo).elegida ? " ✓" : ""}</td>
                      <td className="text-right font-mono">{v.grupos_compactos}</td>
                      <td className="text-right font-mono">{pct(v.ruido_pct)}</td>
                      <td className="text-right font-mono">{f3(v.silueta)}</td>
                      <td className="text-right font-mono">{f3(v.davies_bouldin)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div>
            <h3 className="text-sm font-semibold">Clasificador de noticias (validación cruzada, 5 pliegues)</h3>
            {nlp && (
              <>
                <table className="mt-1 w-full text-left text-xs">
                  <thead className="text-tinta/60"><tr><th className="py-1">Clase</th><th className="text-right">Precisión</th><th className="text-right">Exhaustividad</th><th className="text-right">F1</th></tr></thead>
                  <tbody>
                    {["vial", "delito", "irrelevante"].map((c) => nlp.validacion_cruzada[c] && (
                      <tr key={c} className="border-t border-tinta/10">
                        <td className="py-1">{etiqueta(c)}</td>
                        <td className="text-right font-mono">{f3(nlp.validacion_cruzada[c].precision)}</td>
                        <td className="text-right font-mono">{f3(nlp.validacion_cruzada[c].recall)}</td>
                        <td className="text-right font-mono">{f3(nlp.validacion_cruzada[c].f1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="mt-1 text-[11px] text-tinta/60">{nlp.notas}. Con titulares de plantilla el resultado es optimista; hay que etiquetar titulares reales.</p>
              </>
            )}
          </div>
        </div>
        <details className="mt-3 text-xs text-tinta/70">
          <summary className="cursor-pointer font-semibold">¿Cómo leer estas métricas?</summary>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            <li><b>ROC-AUC</b>: probabilidad de que una zona-hora con incidente reciba un índice mayor que una sin incidente (0.5 = azar).</li>
            <li><b>PR-AUC</b>: precisión promedio; es la métrica principal porque los incidentes son raros. Se compara contra la prevalencia.</li>
            <li><b>F1, precisión y exhaustividad (5 %)</b>: si se atiende el 5 % de zonas-hora con mayor índice, qué parte de las alertas es correcta y qué parte de los incidentes se cubre.</li>
            <li><b>Captura en 10 %</b>: porcentaje de incidentes que caen en el 10 % de zonas-hora con mayor índice.</li>
            <li><b>Silueta</b> (−1 a 1, mayor es mejor) y <b>Davies-Bouldin</b> (menor es mejor) miden qué tan separados y compactos son los puntos negros.</li>
          </ul>
        </details>
      </Seccion>

      <footer className="pb-6 text-center text-xs text-tinta/60">
        El índice compara zonas y horarios dentro del municipio; no es una probabilidad. Fuentes: OpenStreetMap, INEGI, SESNSP, medios regionales y reportes ciudadanos.{" "}
        <Link href="/privacidad" className="underline">Aviso de privacidad</Link>.
      </footer>
    </main>
  );
}
