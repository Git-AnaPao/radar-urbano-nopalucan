"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { COLOR_CATEGORIA, LatLon, NIVELES, NOMBRE_FUENTE, etiqueta, haceCuanto } from "@/components/util";

const MapaSeleccion = dynamic(() => import("@/components/MapaSeleccion"), {
  ssr: false, loading: () => <div className="h-64 rounded-xl bg-tinta/5" />,
});

const TIPOS: Record<string, string[]> = {
  delito: ["asalto_transeunte", "robo_vehiculo", "robo_motocicleta", "asalto_transporte", "robo_negocio", "robo_casa", "otro"],
  vial: ["choque", "volcadura", "atropellamiento", "choque_moto", "choque_tren", "salida_de_camino", "otro"],
};
const REDES = ["Facebook", "X", "Instagram", "TikTok", "WhatsApp", "Otra"];
const CENTRO: LatLon = [19.2225, -97.8215];
const VACIO = { red: "Facebook", nombre_fuente: "", url: "", publicado_en: "", texto: "" };

async function llamar(ruta: string, token: string, cuerpo?: object) {
  const r = await fetch(`/api/${ruta}`, {
    method: cuerpo ? "POST" : "GET",
    headers: { "content-type": "application/json", "x-admin-token": token },
    body: cuerpo ? JSON.stringify(cuerpo) : undefined,
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    const det = Array.isArray(d.detail) ? d.detail.map((x: any) => x.msg).join("; ") : d.detail;
    throw new Error(det || "No se pudo completar la solicitud.");
  }
  return d;
}

function Campo({ etiqueta: e, children }: { etiqueta: string; children: React.ReactNode }) {
  return <label className="block text-xs font-semibold">{e}<div className="mt-1 font-normal">{children}</div></label>;
}
const entrada = "w-full rounded-lg border border-tinta/20 bg-white px-2.5 py-2 text-sm";

function Captura({ token }: { token: string }) {
  const [f, setF] = useState(VACIO);
  const [vista, setVista] = useState<any>(null);
  const [ajuste, setAjuste] = useState<{ categoria?: string; tipo?: string; punto?: LatLon | null; hora?: number | null }>({});
  const [estado, setEstado] = useState<{ cargando: boolean; error: string; ok: string }>({ cargando: false, error: "", ok: "" });

  const cuerpo = (confirmar: boolean) => ({
    texto: f.texto, nombre_fuente: f.nombre_fuente, red: f.red, url: f.url || null,
    publicado_en: f.publicado_en ? new Date(f.publicado_en).toISOString() : null,
    categoria: ajuste.categoria ?? null, tipo: ajuste.tipo ?? null,
    lat: ajuste.punto ? ajuste.punto[0] : null, lon: ajuste.punto ? ajuste.punto[1] : null,
    hora: ajuste.hora ?? null, confirmar,
  });

  const analizar = async () => {
    setEstado({ cargando: true, error: "", ok: "" });
    try {
      const v = await llamar("admin/captura", token, cuerpo(false));
      setVista(v);
      setAjuste({ categoria: v.categoria ?? undefined, tipo: v.tipo ?? undefined,
                  punto: v.lat != null ? [v.lat, v.lon] : null, hora: v.hora });
      setEstado({ cargando: false, error: "", ok: "" });
    } catch (e: any) { setEstado({ cargando: false, error: e.message, ok: "" }); }
  };

  const registrar = async () => {
    setEstado({ cargando: true, error: "", ok: "" });
    try {
      const r = await llamar("admin/captura", token, cuerpo(true));
      const texto = r.resultado === "corroborado"
        ? `Se sumó como fuente a un incidente que ya existía: ahora tiene ${r.n_fuentes} fuentes y nivel ${r.nivel_confianza}.`
        : `Registrado como incidente nuevo con nivel ${r.nivel_confianza} (${NIVELES[r.nivel_confianza - 1].nombre}).`;
      setF(VACIO); setVista(null); setAjuste({});
      setEstado({ cargando: false, error: "", ok: texto });
    } catch (e: any) { setEstado({ cargando: false, error: e.message, ok: "" }); }
  };

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <div className="space-y-3">
        <p className="text-sm text-tinta/70">
          Copia el texto de una publicación de una página local (por ejemplo, de noticias de Nopalucan en Facebook) y pégalo
          aquí. No copies fotos ni nombres de personas: solo el texto del hecho, la página y el enlace.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <Campo etiqueta="Red social">
            <select className={entrada} value={f.red} onChange={(e) => setF({ ...f, red: e.target.value })}>
              {REDES.map((r) => <option key={r}>{r}</option>)}
            </select>
          </Campo>
          <Campo etiqueta="Página o perfil *">
            <input className={entrada} value={f.nombre_fuente} placeholder="Noticias Nopalucan"
              onChange={(e) => setF({ ...f, nombre_fuente: e.target.value })} />
          </Campo>
        </div>
        <Campo etiqueta="Enlace a la publicación">
          <input className={entrada} value={f.url} placeholder="https://www.facebook.com/..."
            onChange={(e) => setF({ ...f, url: e.target.value })} />
        </Campo>
        <Campo etiqueta="Fecha y hora de la publicación (vacío = ahora)">
          <input type="datetime-local" className={entrada} value={f.publicado_en}
            onChange={(e) => setF({ ...f, publicado_en: e.target.value })} />
        </Campo>
        <Campo etiqueta="Texto de la publicación *">
          <textarea className={entrada} rows={6} value={f.texto} maxLength={5000}
            placeholder="Asaltan a pasajeros de una combi en la carretera Amozoc-Oriental, a la altura de Ixtiyucan, alrededor de las 21:00 horas..."
            onChange={(e) => { setF({ ...f, texto: e.target.value }); setVista(null); }} />
        </Campo>
        <button className="boton-primario" disabled={estado.cargando || f.texto.length < 10 || f.nombre_fuente.length < 2} onClick={analizar}>
          {estado.cargando && !vista ? "Analizando…" : "Analizar publicación"}
        </button>
        {estado.ok && <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900">{estado.ok}</p>}
        {estado.error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{estado.error}</p>}
      </div>

      <div className="space-y-3">
        {!vista ? (
          <p className="rounded-xl bg-tinta/5 px-4 py-10 text-center text-sm text-tinta/60">
            Aquí verás lo que detectó el sistema (categoría, tipo, lugar y hora) para revisarlo antes de registrar.
          </p>
        ) : (
          <>
            <p className="text-xs text-tinta/60">
              Detección automática: <b>{vista.clasificacion_automatica.categoria}</b> (confianza {Math.round(100 * vista.clasificacion_automatica.confianza)} %)
              {vista.lugar_detectado ? <> · lugar: <b>{vista.lugar_detectado}</b></> : null}
            </p>
            {vista.advertencias.map((a: string) => (
              <p key={a} className="rounded-lg bg-ambar/20 px-3 py-1.5 text-xs">{a}</p>
            ))}
            <div className="grid grid-cols-3 gap-3">
              <Campo etiqueta="Categoría">
                <select className={entrada} value={ajuste.categoria ?? ""}
                  onChange={(e) => setAjuste({ ...ajuste, categoria: e.target.value || undefined, tipo: undefined })}>
                  <option value="">— elegir —</option>
                  <option value="delito">Inseguridad</option>
                  <option value="vial">Vial</option>
                </select>
              </Campo>
              <Campo etiqueta="Tipo">
                <select className={entrada} value={ajuste.tipo ?? ""} disabled={!ajuste.categoria}
                  onChange={(e) => setAjuste({ ...ajuste, tipo: e.target.value || undefined })}>
                  <option value="">— elegir —</option>
                  {(TIPOS[ajuste.categoria ?? ""] || []).map((t) => <option key={t} value={t}>{etiqueta(t)}</option>)}
                </select>
              </Campo>
              <Campo etiqueta="Hora del hecho">
                <select className={entrada} value={ajuste.hora ?? ""}
                  onChange={(e) => setAjuste({ ...ajuste, hora: e.target.value === "" ? null : Number(e.target.value) })}>
                  <option value="">Sin dato</option>
                  {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}
                </select>
              </Campo>
            </div>
            <div>
              <div className="mb-1 text-xs font-semibold">Lugar: toca el mapa para corregirlo</div>
              <MapaSeleccion punto={ajuste.punto ?? null} centro={CENTRO} onPunto={(p) => setAjuste({ ...ajuste, punto: p })} />
            </div>
            <button className="boton-primario w-full" disabled={estado.cargando || !ajuste.categoria || !ajuste.tipo || !ajuste.punto}
              onClick={registrar}>
              {estado.cargando ? "Registrando…" : "Registrar en el mapa (nivel 3: sin verificar)"}
            </button>
            <p className="text-[11px] text-tinta/60">
              Sube a nivel 2 si otra fuente reporta el mismo hecho, y a nivel 1 si lo verificas en la pestaña Moderar.
            </p>
          </>
        )}
      </div>
    </div>
  );
}

function Moderar({ token }: { token: string }) {
  const [estadoFiltro, setEstadoFiltro] = useState("publicado");
  const [nivelFiltro, setNivelFiltro] = useState("3");
  const [lista, setLista] = useState<any[] | null>(null);
  const [error, setError] = useState("");

  const cargar = useCallback(() => {
    llamar(`admin/incidentes?estado=${estadoFiltro}&niveles=${nivelFiltro}`, token)
      .then(setLista).catch((e) => setError(e.message));
  }, [estadoFiltro, nivelFiltro, token]);
  useEffect(() => { cargar(); }, [cargar]);

  const accion = async (id: number, a: string) => {
    try { await llamar(`admin/incidentes/${id}/${a}`, token, {}); cargar(); }
    catch (e: any) { setError(e.message); }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-3">
        <Campo etiqueta="Estado">
          <select className={entrada} value={estadoFiltro} onChange={(e) => setEstadoFiltro(e.target.value)}>
            <option value="pendiente">Pendientes</option><option value="publicado">Publicados</option><option value="rechazado">Rechazados</option>
          </select>
        </Campo>
        <Campo etiqueta="Nivel de confianza">
          <select className={entrada} value={nivelFiltro} onChange={(e) => setNivelFiltro(e.target.value)}>
            <option value="3">3 · Sin verificar</option><option value="2">2 · Medio o varias fuentes</option>
            <option value="1">1 · Oficial o verificado</option><option value="1,2,3">Todos</option>
          </select>
        </Campo>
      </div>
      {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {lista?.length === 0 && <p className="text-sm text-tinta/60">No hay incidentes con estos filtros.</p>}
      {lista?.map((i) => (
        <article key={i.id} className="rounded-xl border border-tinta/10 bg-white/80 p-3">
          <div className="flex flex-wrap items-center gap-2 text-xs font-semibold">
            <i className="h-2.5 w-2.5 rounded-full" style={{ background: COLOR_CATEGORIA[i.categoria] }} />
            {etiqueta(i.tipo)} · nivel {i.nivel_confianza} · {i.n_fuentes} {i.n_fuentes === 1 ? "fuente" : "fuentes"}
            <span className="font-normal text-tinta/60">· {haceCuanto(i.ocurrido_en)}</span>
          </div>
          <p className="mt-1 text-sm">{i.titulo}</p>
          {i.descripcion && i.descripcion !== i.titulo && <p className="mt-1 line-clamp-3 text-xs text-tinta/70">{i.descripcion}</p>}
          <ul className="mt-1 text-xs text-tinta/70">
            {i.fuentes.map((f: any, k: number) => (
              <li key={k}>{NOMBRE_FUENTE[f.tipo_fuente] || f.tipo_fuente}{f.nombre ? ` · ${f.nombre}` : ""}
                {f.url ? <> · <a className="underline" href={f.url} target="_blank" rel="noreferrer">ver</a></> : null}</li>
            ))}
          </ul>
          <div className="mt-2 flex flex-wrap gap-2">
            {!i.verificado && <button className="boton-primario !py-1 text-xs" onClick={() => accion(i.id, "verificar")}>Verificar (nivel 1)</button>}
            {i.estado !== "publicado" && <button className="boton-suave !py-1 text-xs" onClick={() => accion(i.id, "publicar")}>Publicar</button>}
            {i.estado !== "rechazado" && <button className="boton-suave !py-1 text-xs" onClick={() => accion(i.id, "rechazar")}>Rechazar</button>}
            {i.lat != null && <Link className="self-center text-xs underline" href={`/?lat=${i.lat}&lon=${i.lon}`}>Ver en el mapa</Link>}
          </div>
        </article>
      ))}
    </div>
  );
}

export default function Admin() {
  const [token, setToken] = useState("");
  const [valido, setValido] = useState(false);
  const [error, setError] = useState("");
  const [pestana, setPestana] = useState<"captura" | "moderar">("captura");

  const entrar = async (t: string) => {
    try {
      await llamar("admin/incidentes?estado=pendiente&limite=1", t);
      sessionStorage.setItem("radar_token", t);
      setToken(t); setValido(true); setError("");
    } catch (e: any) { setError(e.message); setValido(false); }
  };
  useEffect(() => {
    try {
      const t = sessionStorage.getItem("radar_token");
      if (t) entrar(t);
    } catch { /* el navegador no permite sessionStorage */ }
  }, []);

  return (
    <main className="mx-auto max-w-6xl space-y-4 px-3 py-4 md:px-6 md:py-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-tinta/60">Radar Urbano Nopalucan · Equipo</p>
          <h1 className="text-2xl font-bold tracking-tight">Captura y moderación</h1>
        </div>
        <nav className="flex gap-2"><Link href="/" className="boton-suave">Mapa</Link><Link href="/panel" className="boton-suave">Panel</Link></nav>
      </header>

      {!valido ? (
        <section className="tarjeta max-w-md space-y-3 p-5">
          <p className="text-sm text-tinta/70">Escribe el token de administración (variable RADAR_ADMIN_TOKEN del archivo .env).</p>
          <input type="password" className={entrada} value={token} onChange={(e) => setToken(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && entrar(token)} />
          <button className="boton-primario" onClick={() => entrar(token)} disabled={!token}>Entrar</button>
          {error && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        </section>
      ) : (
        <section className="tarjeta p-5">
          <div className="mb-4 flex w-fit rounded-lg bg-tinta/5 p-0.5">
            {([["captura", "Capturar publicación"], ["moderar", "Moderar"]] as const).map(([k, n]) => (
              <button key={k} onClick={() => setPestana(k)}
                className={`rounded-md px-3 py-1.5 text-sm font-semibold ${pestana === k ? "bg-white shadow" : "text-tinta/60"}`}>{n}</button>
            ))}
          </div>
          {pestana === "captura" ? <Captura token={token} /> : <Moderar token={token} />}
        </section>
      )}
    </main>
  );
}
