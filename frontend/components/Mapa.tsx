"use client";
import "leaflet/dist/leaflet.css";
import { AttributionControl, CircleMarker, GeoJSON, MapContainer, Polyline, Popup, TileLayer, useMap, useMapEvents, ZoomControl } from "react-leaflet";
import { useEffect } from "react";
import { COLOR_CATEGORIA, LatLon, NIVELES, NOMBRE_FUENTE, colorRiesgo, etiqueta, haceCuanto } from "./util";

type Props = {
  centro: LatLon;
  zonas: any | null;
  claveZonas: string;
  puntosNegros: any | null;
  alertas: any | null;
  limite: any | null;
  capas: { riesgo: boolean; negros: boolean; alertas: boolean };
  niveles: number[];
  seleccion: LatLon | null;
  trayecto: LatLon[];
  celdasRuta: any | null;
  puntoReporte: LatLon | null;
  volarA: LatLon | null;
  onClick: (lat: number, lon: number) => void;
};

function Clics({ onClick }: { onClick: Props["onClick"] }) {
  useMapEvents({ click: (e) => onClick(e.latlng.lat, e.latlng.lng) });
  return null;
}

function Volar({ a }: { a: LatLon | null }) {
  const mapa = useMap();
  useEffect(() => {
    if (a) mapa.flyTo(a, Math.max(mapa.getZoom(), 16), { duration: 0.6 });
  }, [a, mapa]);
  return null;
}

export default function Mapa(p: Props) {
  return (
    <MapContainer center={p.centro} zoom={13} minZoom={11} maxZoom={18} preferCanvas zoomControl={false}
      attributionControl={false} className="z-0">
      <AttributionControl position="topright" prefix={false} />
      <ZoomControl position="topright" />
      <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19}
        attribution='&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' />
      <Clics onClick={p.onClick} />
      <Volar a={p.volarA} />

      {p.limite?.features?.length > 0 && (
        <GeoJSON data={p.limite} interactive={false}
          style={{ color: "#14213D", weight: 2, dashArray: "6 6", fill: false, opacity: 0.6 }} />
      )}

      {p.capas.riesgo && p.zonas && (
        <GeoJSON key={p.claveZonas} data={p.zonas} interactive={false}
          style={(f: any) => {
            const s = f.properties.score;
            return { stroke: s >= 50, color: colorRiesgo(s), weight: 1, opacity: 0.8,
                     fillColor: colorRiesgo(s), fillOpacity: 0.28 + 0.34 * (s / 100) };
          }} />
      )}

      {p.capas.negros && p.puntosNegros && (
        <GeoJSON key={`negros-${p.puntosNegros.features.length}-${p.puntosNegros.features[0]?.properties.id ?? 0}`}
          data={p.puntosNegros} interactive={false}
          style={(f: any) => ({ color: COLOR_CATEGORIA[f.properties.categoria], weight: 2.5, dashArray: "2 5",
                                 lineCap: "round", fillColor: "#14213D", fillOpacity: 0.12 })} />
      )}

      {p.celdasRuta && (
        <GeoJSON key={`ruta-${p.celdasRuta.features.length}-${p.claveZonas}`} data={p.celdasRuta} interactive={false}
          style={(f: any) => ({ color: "#14213D", weight: 1.5, fillColor: colorRiesgo(f.properties.score),
                                 fillOpacity: f.properties.score ? 0.55 : 0.08 })} />
      )}
      {p.trayecto.length > 0 && (
        <>
          <Polyline positions={p.trayecto} pathOptions={{ color: "#14213D", weight: 4, opacity: 0.9 }} />
          {p.trayecto.map((pt, i) => (
            <CircleMarker key={i} center={pt} radius={6} interactive={false}
              pathOptions={{ color: "#14213D", weight: 2, fillColor: "#FBF8F1", fillOpacity: 1 }} />
          ))}
        </>
      )}

      {p.capas.alertas && p.alertas?.features
        .filter((f: any) => f.geometry && p.niveles.includes(f.properties.nivel_confianza))
        .map((f: any) => {
        const a = f.properties;
        const [lon, lat] = f.geometry.coordinates;
        const color = COLOR_CATEGORIA[a.categoria];
        const estilo = a.nivel_confianza === 1
          ? { color: "#FBF8F1", weight: 2.5, fillColor: color, fillOpacity: 1 }
          : a.nivel_confianza === 2
            ? { color, weight: 2.5, fillColor: color, fillOpacity: 0.45 }
            : { color, weight: 2.5, dashArray: "3 3", fillColor: "#FBF8F1", fillOpacity: 0.95 };
        const nivel = NIVELES[a.nivel_confianza - 1];
        return (
          <CircleMarker key={a.id} center={[lat, lon]} radius={8} bubblingMouseEvents={false} pathOptions={estilo}>
            <Popup>
              <strong>{a.titulo || etiqueta(a.tipo)}</strong>
              <br />
              {etiqueta(a.tipo)} · {haceCuanto(a.ocurrido_en)}
              {a.lugar_texto && a.fuente !== "reporte" ? <><br />{a.lugar_texto}</> : null}
              <br />
              <b>Nivel {a.nivel_confianza}: {nivel.nombre}</b> ({a.n_fuentes} {a.n_fuentes === 1 ? "fuente" : "fuentes"})
              <br />
              <span>{[...new Set(a.fuentes.map((x: any) => NOMBRE_FUENTE[x.tipo] || x.tipo))].join(", ")}</span>
              {a.url ? <><br /><a href={a.url} target="_blank" rel="noreferrer">Abrir nota</a></> : null}
            </Popup>
          </CircleMarker>
        );
      })}

      {p.seleccion && (
        <CircleMarker center={p.seleccion} radius={9} interactive={false}
          pathOptions={{ color: "#14213D", weight: 3, fillColor: "#F4A300", fillOpacity: 1 }} />
      )}
      {p.puntoReporte && (
        <CircleMarker center={p.puntoReporte} radius={10} interactive={false}
          pathOptions={{ color: "#FBF8F1", weight: 3, fillColor: "#D7301F", fillOpacity: 1 }} />
      )}
    </MapContainer>
  );
}
