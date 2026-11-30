export const DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"];
export const DIAS_CORTOS = ["L", "M", "X", "J", "V", "S", "D"];

export type Categoria = "todas" | "vial" | "delito";
export type Modo = "consulta" | "trayecto" | "reporte";
export type LatLon = [number, number];

export const RAMPA = [
  { desde: 75, color: "#7A0C1E", nombre: "Muy alto" },
  { desde: 50, color: "#D7301F", nombre: "Alto" },
  { desde: 25, color: "#F4A300", nombre: "Medio" },
  { desde: 1, color: "#F6D777", nombre: "Bajo" },
];
export const colorRiesgo = (score: number) => (RAMPA.find((r) => score >= r.desde) || { color: "#9AA3B2" }).color;
// Colores de categoría validados para daltonismo (protan/deutan/tritan) con el validador de paleta
export const COLOR_CATEGORIA: Record<string, string> = { vial: "#2a78d6", delito: "#d55181", infraestructura: "#5B6472" };

// Niveles de confianza: 1 relleno sólido, 2 relleno claro con borde, 3 hueco con borde punteado
export const NIVELES = [
  { n: 1, nombre: "Oficial o verificado", corto: "Oficial", descripcion: "Fuente oficial o confirmado por un moderador." },
  { n: 2, nombre: "Medio o varias fuentes", corto: "Medio / varias", descripcion: "Publicado por un medio, o reportado por 2 o más fuentes independientes." },
  { n: 3, nombre: "Sin verificar", corto: "Sin verificar", descripcion: "Una sola publicación de redes o un solo reporte ciudadano." },
];
export const NOMBRE_FUENTE: Record<string, string> = { oficial: "Oficial", medio: "Medio de comunicación", red_social: "Red social", reporte: "Reporte ciudadano" };
export const NOMBRE_CATEGORIA: Record<string, string> = { vial: "Vial", delito: "Inseguridad", infraestructura: "Infraestructura", todas: "Todo" };

export const etiqueta = (t: string) => {
  const s = (t || "").replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
};
export const hora2 = (h: number) => `${String(h).padStart(2, "0")}:00`;

export function haceCuanto(iso: string) {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (min < 60) return `hace ${min} min`;
  if (min < 48 * 60) return `hace ${Math.round(min / 60)} h`;
  return `hace ${Math.round(min / 1440)} días`;
}

export async function api<T = any>(ruta: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api/${ruta}`, init);
  const cuerpo = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof cuerpo.detail === "string" ? cuerpo.detail : "No se pudo completar la solicitud.");
  return cuerpo as T;
}
