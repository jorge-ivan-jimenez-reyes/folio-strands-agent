#!/usr/bin/env bash
# Despliega (o actualiza) el stack. Uso: AVISO_EMAIL=tu@correo ./deploy.sh   (MODEL_ID=... para cambiar modelo)
set -euo pipefail
cd "$(dirname "$0")/infra"
npx cdk deploy --require-approval never --outputs-file ../outputs.json
