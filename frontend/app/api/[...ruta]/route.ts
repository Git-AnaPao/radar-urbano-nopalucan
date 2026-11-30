// Reenvía /api/* al backend FastAPI. Así el navegador usa un solo origen
// (útil al abrir la app desde un celular en la misma red).
import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
const API = process.env.API_URL || "http://localhost:8000";

async function reenviar(req: NextRequest, ruta: string[]) {
  const url = `${API}/api/${ruta.join("/")}${req.nextUrl.search}`;
  try {
    const r = await fetch(url, {
      method: req.method,
      headers: {
        "content-type": req.headers.get("content-type") || "application/json",
        "x-admin-token": req.headers.get("x-admin-token") || "",
        "x-forwarded-for": req.headers.get("x-forwarded-for") || req.ip || "",
      },
      body: req.method === "GET" ? undefined : await req.text(),
      cache: "no-store",
    });
    return new Response(await r.text(), {
      status: r.status,
      headers: { "content-type": r.headers.get("content-type") || "application/json" },
    });
  } catch {
    return Response.json({ detail: "No se pudo conectar con el servidor de datos." }, { status: 502 });
  }
}

export async function GET(req: NextRequest, { params }: { params: { ruta: string[] } }) {
  return reenviar(req, params.ruta);
}
export async function POST(req: NextRequest, { params }: { params: { ruta: string[] } }) {
  return reenviar(req, params.ruta);
}
