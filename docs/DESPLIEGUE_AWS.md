# Despliegue en AWS (EC2 + S3)

Resultado: la aplicación, el panel y la API en una URL pública. La base de datos queda en la
instancia y el Data Warehouse en S3.

```
Internet → Security Group (80/443) → EC2 Ubuntu → Caddy → web (Next.js) / api (FastAPI)
                                              └→ PostgreSQL+PostGIS · programador (ETL + ML)
                                              └→ S3 (rol IAM): crudo/ procesado/ modelos/
```

## 0. Requisitos

* Una cuenta de AWS. Una instancia `t3.small` (2 GB de RAM) y un bucket S3 pequeño cuestan unos
  pocos dólares al mes; revisa precios y créditos de AWS Educate o del Free Tier.
* El repositorio en GitHub (público, o privado con una llave de despliegue).

## 1. Crear el bucket S3 (Data Warehouse)

1. Consola de AWS → **S3** → **Create bucket**.
2. Nombre único, por ejemplo `radar-urbano-nopalucan-equipo3`. Elige la misma región que usarás para
   EC2 (por ejemplo `us-east-1`).
3. Deja activado **Block all public access** y el cifrado por defecto (SSE-S3).
4. Crear.

## 2. Crear el rol IAM para la instancia

1. **IAM** → **Policies** → **Create policy** → pestaña JSON. Pega `deploy/politica_iam_s3.json`
   cambiando `NOMBRE-DEL-BUCKET` por el tuyo. Nómbrala `RadarUrbanoS3`.
2. **IAM** → **Roles** → **Create role** → *AWS service* → *EC2* → adjunta `RadarUrbanoS3`. Nómbralo
   `RadarUrbanoEC2`.

Con esto la instancia escribe en S3 sin guardar claves de acceso en ningún archivo.

**AWS Academy (Learner Lab).** Las cuentas `voclabs` no pueden crear roles ni políticas
(`iam:CreateRole` no autorizado). Sáltate este paso y, al lanzar la instancia, elige el perfil que ya
trae el laboratorio: **IAM instance profile → `LabInstanceProfile`** (rol `LabRole`), que ya tiene
permiso sobre S3. `deploy/politica_iam_s3.json` queda como la política de mínimo privilegio que se
usaría en una cuenta normal. Ten en cuenta que en el Learner Lab la sesión dura unas 4 horas: al
terminar, la instancia se detiene y al encenderla cambia su IP pública (inicia el laboratorio antes
de la demostración).

## 3. Lanzar la instancia EC2

1. **EC2** → **Launch instance**.
2. Configura:
   * **AMI:** Ubuntu Server 24.04 LTS.
   * **Tipo:** `t3.small` como mínimo. Con `t3.micro` (1 GB) funciona gracias a la memoria de
     intercambio, pero la construcción tarda mucho.
   * **Key pair:** crea uno y guarda el `.pem`.
   * **Almacenamiento:** 20 GB gp3.
   * **Advanced details → IAM instance profile:** `RadarUrbanoEC2` (en AWS Academy: `LabInstanceProfile`).
3. **Security group** (crea `radar-urbano-sg`):

   | Tipo | Puerto | Origen | Para qué |
   |---|---|---|---|
   | SSH | 22 | **My IP** (solo la tuya) | Administración |
   | HTTP | 80 | 0.0.0.0/0 | Aplicación |
   | HTTPS | 443 | 0.0.0.0/0 | Aplicación con dominio |

   No abras 5432 (PostgreSQL), 8000 ni 3000: Caddy publica `/docs` y `/api` en el puerto 80.
4. **Elastic IPs** → *Allocate* → *Associate* con la instancia. Así la IP pública no cambia al
   reiniciar.

## 4. Instalar la aplicación

```bash
ssh -i mi-llave.pem ubuntu@<IP-ELÁSTICA>

sudo git clone https://github.com/<usuario>/radar-urbano-nopalucan.git /opt/radar-urbano
cd /opt/radar-urbano
sudo S3_BUCKET=radar-urbano-nopalucan-equipo3 AWS_REGION=us-east-1 bash deploy/instalar_ec2.sh
```

El script hace lo siguiente:

1. Instala Docker.
2. Crea 2 GB de memoria de intercambio.
3. Genera `.env` con contraseñas aleatorias (permisos 600).
4. Construye las imágenes.
5. Registra el servicio `radar-urbano` en systemd, para que arranque solo al reiniciar la instancia.

En el primer arranque la API:

1. Crea las tablas.
2. Descarga OpenStreetMap.
3. Entrena los modelos con los datos disponibles.

Después carga los datos oficiales (sección 7) y empieza a capturar publicaciones en `/admin`.

Espera 2–3 minutos y abre:

* `http://<IP-ELÁSTICA>/`: mapa.
* `http://<IP-ELÁSTICA>/panel`: panel de decisiones.
* `http://<IP-ELÁSTICA>/docs`: API (Swagger).

## 5. HTTPS con dominio (opcional, recomendado)

1. En tu proveedor de dominio crea un registro **A** que apunte a la IP elástica.
2. En la instancia:

   ```bash
   sudo sed -i 's/^DOMINIO=.*/DOMINIO=radar.midominio.com/' /opt/radar-urbano/.env
   sudo systemctl restart radar-urbano
   ```

Caddy obtiene el certificado solo. Con HTTPS funcionan la instalación como app y el botón "Usar mi
ubicación" en celulares.

## 6. Verificación

```bash
cd /opt/radar-urbano
C="docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml"
sudo $C ps                                     # todos los servicios "running" / "healthy"
curl -s localhost/salud                        # {"ok":true}
sudo $C exec api python -m pytest -q tests/test_unidad.py   # pruebas unitarias (no tocan la base de datos)
sudo $C exec api python -m radar dw-exportar   # copia tablas a S3
aws s3 ls s3://radar-urbano-nopalucan-equipo3/radar-urbano/ --recursive | head   # (si instalaste aws cli)
```

## 7. Operación

| Tarea | Comando (desde `/opt/radar-urbano`) |
|---|---|
| Ver logs de la API | `sudo $C logs -f api` |
| Cargar datos oficiales | copia los CSV a `datos_oficiales/` y ejecuta `sudo $C exec api python -m radar sesnsp /datos_oficiales` y `... radar atus /datos_oficiales` |
| Casos de todo Puebla para entrenar | `sudo $C exec api python -m radar estado-noticias`, luego `... estado-celdas` (la primera vez tarda más de una hora) |
| Reentrenar | `sudo $C exec api python -m radar modelos` |
| Capturar publicaciones y moderar | `http://<IP-o-dominio>/admin` con el token `RADAR_ADMIN_TOKEN` de `.env` (`sudo grep ADMIN .env`) |
| Actualizar el código | `sudo bash deploy/actualizar.sh` |
| Respaldar la base de datos | `sudo $C exec db pg_dump -U radar radar \| gzip > respaldo.sql.gz` |
| Detener / iniciar | `sudo systemctl stop radar-urbano` / `start` |

## 8. Problemas frecuentes

* **La página no abre:** revisa el Security Group (80) y `sudo $C ps`.
* **La API reinicia en bucle:** revisa `sudo $C logs api`. Si dice que no puede escribir en S3,
  revisa que el rol IAM esté asociado a la instancia y que la política tenga el nombre correcto del
  bucket.
* **Se queda sin memoria al construir:** usa `t3.small` o verifica la memoria de intercambio con
  `swapon --show`.
* **OpenStreetMap no responde:** el sistema usa una geografía aproximada. Repite más tarde con
  `sudo $C exec api python -m radar osm` y luego `... radar modelos`.
