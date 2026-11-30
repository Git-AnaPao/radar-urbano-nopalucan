"use client";
// Mapa pequeño para marcar un punto (captura de publicaciones)
import "leaflet/dist/leaflet.css";
import { useEffect } from "react";
import { CircleMarker, MapContainer, TileLayer, useMap, useMapEvents } from "react-leaflet";
import { LatLon } from "./util";

function Clic({ onPunto }: { onPunto: (p: LatLon) => void }) {
  useMapEvents({ click: (e) => onPunto([e.latlng.lat, e.latlng.lng]) });
  return null;
}

function Centrar({ punto }: { punto: LatLon | null }) {
  const mapa = useMap();
  useEffect(() => {
    if (punto) mapa.setView(punto, Math.max(mapa.getZoom(), 14));
  }, [punto, mapa]);
  return null;
}

export default function MapaSeleccion({ punto, centro, onPunto }: { punto: LatLon | null; centro: LatLon; onPunto: (p: LatLon) => void }) {
  return (
    <div className="h-64 w-full overflow-hidden rounded-xl ring-1 ring-tinta/10">
    <MapContainer center={punto ?? centro} zoom={13} scrollWheelZoom>
      <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        attribution='&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' />
      <Clic onPunto={onPunto} />
      <Centrar punto={punto} />
      {punto && <CircleMarker center={punto} radius={9} pathOptions={{ color: "#FBF8F1", weight: 3, fillColor: "#D7301F", fillOpacity: 1 }} />}
    </MapContainer>
    </div>
  );
}
