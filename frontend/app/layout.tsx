import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Radar Urbano Nopalucan",
  description: "Mapa de riesgo vial y de seguridad por zona y horario en Nopalucan, Puebla.",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icono-192.png", apple: "/icono-192.png" },
};
export const viewport: Viewport = { themeColor: "#14213D", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es-MX">
      <body className="font-sans antialiased">{children}</body>
    </html>
  );
}
