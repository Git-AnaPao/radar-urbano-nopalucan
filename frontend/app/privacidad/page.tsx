import Link from "next/link";

export const metadata = { title: "Aviso de privacidad · Radar Urbano Nopalucan" };

export default function Privacidad() {
  return (
    <main className="mx-auto max-w-3xl space-y-4 px-4 py-8 text-sm leading-relaxed">
      <Link href="/" className="text-xs font-semibold underline">← Volver al mapa</Link>
      <h1 className="text-2xl font-bold">Aviso de privacidad simplificado</h1>
      <p className="text-xs text-tinta/60">
        Proyecto académico. Antes de publicar el sistema, el equipo responsable debe completar los datos marcados entre corchetes
        y validar este texto con un asesor.
      </p>

      <h2 className="pt-2 text-base font-bold">Responsable</h2>
      <p>[Nombre del equipo o institución responsable], [domicilio], contacto: [correo electrónico].</p>

      <h2 className="pt-2 text-base font-bold">Qué datos tratamos</h2>
      <ul className="list-disc space-y-1 pl-5">
        <li><b>Reportes ciudadanos:</b> tipo de incidente, ubicación marcada en el mapa (o la que entrega tu navegador si lo autorizas), descripción opcional y fecha y hora del envío.</li>
        <li><b>No pedimos</b> nombre, teléfono, correo ni cuenta. Te pedimos no escribir datos de personas (nombres, placas, teléfonos) en la descripción.</li>
        <li><b>Dirección IP:</b> se usa solo en memoria para limitar el número de reportes por hora. No se guarda. En la base de datos queda únicamente un resumen irreversible (hash con clave secreta) que sirve para saber si dos reportes vienen de la misma persona y no contarlos como fuentes independientes.</li>
        <li><b>Noticias:</b> se guardan titular, enlace, medio y fecha de notas públicas. No se copian fotografías.</li>
      </ul>

      <h2 className="pt-2 text-base font-bold">Para qué los usamos</h2>
      <p>
        Exclusivamente para mostrar en el mapa alertas e índices de riesgo vial y de seguridad por zona y horario, calcular indicadores
        agregados y mejorar los modelos. No se usan con fines comerciales, no se venden y no se usan para identificar personas.
      </p>

      <h2 className="pt-2 text-base font-bold">Con quién se comparten</h2>
      <p>
        Lo que se publica en el mapa es información agregada o el punto del incidente con su tipo. Los datos se alojan en servicios de
        nube (Amazon Web Services) con cifrado en reposo y acceso restringido al equipo responsable.
      </p>

      <h2 className="pt-2 text-base font-bold">Conservación</h2>
      <p>Los reportes se conservan [24 meses] para el análisis histórico y después se eliminan o se anonimizan por completo.</p>

      <h2 className="pt-2 text-base font-bold">Tus derechos</h2>
      <p>
        Puedes pedir el acceso, rectificación, cancelación u oposición (derechos ARCO) respecto de un reporte que hayas enviado escribiendo a
        [correo electrónico] e indicando el tipo, el lugar aproximado y la fecha del reporte.
      </p>

      <h2 className="pt-2 text-base font-bold">Marco legal</h2>
      <p>
        Ley Federal de Protección de Datos Personales en Posesión de los Particulares (DOF 20-03-2025). Si el sistema lo opera una
        autoridad municipal, aplica la Ley General de Protección de Datos Personales en Posesión de Sujetos Obligados.
      </p>

      <p className="rounded-lg bg-tinta/5 px-3 py-2 text-xs">
        Este sistema no sustituye a los servicios de emergencia. Ante una emergencia llama al 911.
      </p>
    </main>
  );
}
