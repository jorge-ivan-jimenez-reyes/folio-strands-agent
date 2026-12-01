#!/usr/bin/env bash
# Sube la foto al bucket; eso despierta al agente. Uso: ./subir.sh ruta/foto.jpg
# Archivos con "factura" en el nombre van a facturas/ (agente de facturas); el resto a hojas/ (brigadas).
set -euo pipefail
FOTO="${1:?Uso: ./subir.sh ruta/foto.jpg}"
[ -f "$FOTO" ] || { echo "No existe el archivo: $FOTO" >&2; exit 1; }
OUTPUTS="$(dirname "$0")/outputs.json"
[ -f "$OUTPUTS" ] || { echo "Falta outputs.json. Corre ./deploy.sh primero." >&2; exit 1; }
BUCKET=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["AgentDash"]["BucketName"])' "$OUTPUTS")
NOMBRE="$(basename "$FOTO")"
case "$(echo "$NOMBRE" | tr '[:upper:]' '[:lower:]')" in *factura*) PREFIJO=facturas ;; *) PREFIJO=hojas ;; esac
KEY="$PREFIJO/$NOMBRE"
aws s3 cp "$FOTO" "s3://$BUCKET/$KEY" --region us-east-1
echo "Subida: s3://$BUCKET/$KEY"
