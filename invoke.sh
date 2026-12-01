#!/usr/bin/env bash
# Llama a la Lambda desplegada con texto. Uso: ./invoke.sh "tu pregunta"
# (Las fotos no pasan por aquí: se suben a s3://<bucket>/hojas/ y la notificación despierta la Lambda.)
set -euo pipefail
PROMPT="${*:-What time is it in UTC?}"
PAYLOAD=$(python3 -c 'import json,sys; print(json.dumps({"prompt": sys.argv[1]}))' "$PROMPT")
aws lambda invoke --function-name agent-dash --region us-east-1 \
  --cli-binary-format raw-in-base64-out --payload "$PAYLOAD" /tmp/agent-dash-out.json >/dev/null
python3 -c 'import json; r=json.load(open("/tmp/agent-dash-out.json")); print(json.dumps(json.loads(r["body"]) if "body" in r else r, indent=2, ensure_ascii=False))'
