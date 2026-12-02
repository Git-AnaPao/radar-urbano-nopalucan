#!/usr/bin/env bash
# Instala Radar Urbano en una instancia AWS EC2 con Ubuntu 22.04/24.04.
# Uso (dentro de la instancia, con el repositorio ya en /opt/radar-urbano):
#   sudo bash /opt/radar-urbano/deploy/instalar_ec2.sh
# Variables opcionales: S3_BUCKET, AWS_REGION, DOMINIO
set -euo pipefail

DIR=/opt/radar-urbano
cd "$DIR"

echo "==> 1/6 Paquetes del sistema"
apt-get update -y
apt-get install -y ca-certificates curl git openssl

echo "==> 2/6 Docker y Docker Compose"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker
usermod -aG docker ubuntu || true

echo "==> 3/6 Memoria de intercambio (2 GB) para compilar con instancias pequeñas"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> 4/6 Variables de entorno (.env)"
if [ ! -f .env ]; then
  cat > .env <<ENV
POSTGRES_PASSWORD=$(openssl rand -hex 16)
RADAR_ADMIN_TOKEN=$(openssl rand -hex 24)
RADAR_SAL_PRIVACIDAD=$(openssl rand -hex 24)
RADAR_MODERAR_REPORTES=false
RADAR_DW_BACKEND=${S3_BUCKET:+s3}
RADAR_S3_BUCKET=${S3_BUCKET:-}
RADAR_S3_PREFIJO=radar-urbano
AWS_REGION=${AWS_REGION:-us-east-1}
DOMINIO=${DOMINIO:-:80}
RADAR_CORS_ORIGENES=*
ENV
  # Sin bucket, el Data Warehouse queda en un volumen local
  sed -i 's/^RADAR_DW_BACKEND=$/RADAR_DW_BACKEND=local/' .env
  chmod 600 .env
  echo "   .env creado con contraseñas aleatorias (solo lo puede leer root)."
else
  echo "   .env ya existe; no se modifica."
fi

echo "==> 5/6 Construcción de imágenes (puede tardar 10-20 min en una t3.small)"
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml build

echo "==> 6/6 Servicio systemd"
cp deploy/radar-urbano.service /etc/systemd/system/radar-urbano.service
systemctl daemon-reload
systemctl enable --now radar-urbano

IP=$(curl -s -H "X-aws-ec2-metadata-token: $(curl -s -X PUT http://169.254.169.254/latest/api/token \
      -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')" http://169.254.169.254/latest/meta-data/public-ipv4 || true)
echo
echo "Listo. En 1-2 minutos estará disponible en:"
echo "   Aplicación:  http://${DOMINIO:-$IP}/"
echo "   Panel:       http://${DOMINIO:-$IP}/panel"
echo "   API (docs):  http://${DOMINIO:-$IP}/docs"
echo "Estado:  sudo docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml ps"
echo "Logs:    sudo docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml logs -f api"
