#!/usr/bin/env bash
# Descarga la última versión del repositorio y reconstruye los servicios.
#   sudo bash /opt/radar-urbano/deploy/actualizar.sh
set -euo pipefail
cd /opt/radar-urbano
git pull --ff-only
docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml up -d --build --remove-orphans
docker image prune -f
