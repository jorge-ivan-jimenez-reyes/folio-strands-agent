"""Página local de la demo. uv run ui/server.py  ->  http://localhost:8787

Sube la foto al mismo bucket de S3 que usa el stack (eso despierta al agente en Lambda) y lee el resultado de
DynamoDB y la traza de CloudWatch. Corre en tu Mac con tus credenciales de AWS; no expone nada público.
"""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import boto3

RAIZ = Path(__file__).resolve().parent.parent
OUT = json.loads((RAIZ / "outputs.json").read_text())["AgentDash"]
BUCKET = OUT["BucketName"]
TABLAS = {"brigada": (OUT["TableName"], "hoja"), "facturas": (OUT["FacturasTableName"], "lista")}
REGION = "us-east-1"
s3 = boto3.client("s3", region_name=REGION)
ddb = boto3.client("dynamodb", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)
LOG_GROUP = next(g["logGroupName"] for g in logs.describe_log_groups(logGroupNamePrefix="AgentDash-AgentLogs")["logGroups"])
# Tope de fotos por proceso (para cuando la página se abre al público un rato): cada foto invoca Bedrock.
MAX_SUBIDAS = int(__import__("os").environ.get("MAX_SUBIDAS", "0")) or None
subidas = 0
MUESTRAS = {"brigada": ["demo/hojas/hoja-san-martin-peras.jpg", "demo/hojas/hoja-metlatonoc.jpg"],
            "facturas": ["demo/otros-casos/facturas-pyme.jpg", "demo/otros-casos/facturas-cuaderno.jpg", "demo/otros-casos/factura-tornilleria-T118.jpg"]}


def _plano(item: dict) -> dict:
    return {k: (float(v["N"]) if "N" in v else v.get("S", v.get("BOOL"))) for k, v in item.items()}


def resultado(tipo: str, key: str) -> dict:
    tabla, pk = TABLAS[tipo]
    items = ddb.query(TableName=tabla, KeyConditionExpression=f"{pk} = :k",
                      ExpressionAttributeValues={":k": {"S": key}})["Items"]
    filas = sorted((_plano(i) for i in items), key=lambda r: r["renglon"])
    traza = None
    # FilterLogEvents puede devolver páginas vacías con nextToken: hay que recorrerlas todas.
    ev, token = [], None
    for _ in range(20):
        kw = {"nextToken": token} if token else {}
        r = logs.filter_log_events(logGroupName=LOG_GROUP, filterPattern=f'{{ $.hoja = "{key}" }}',
                                   startTime=int((time.time() - 3600) * 1000), **kw)
        ev += r.get("events", [])
        token = r.get("nextToken")
        if ev or not token:
            break
    if ev:
        traza = json.loads(ev[-1]["message"])
    return {"filas": filas, "listo": traza is not None, "traza": traza}


class H(BaseHTTPRequestHandler):
    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _archivo(self, ruta: Path, tipo: str):
        data = ruta.read_bytes()
        self.send_response(200)
        self.send_header("content-type", tipo)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self._archivo(Path(__file__).parent / "index.html", "text/html; charset=utf-8")
        if u.path == "/muestras":
            return self._json(MUESTRAS)
        if u.path.startswith("/demo/") and ".." not in u.path:
            f = RAIZ / u.path.lstrip("/")
            if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png"):
                return self._archivo(f, "image/jpeg" if f.suffix.lower() != ".png" else "image/png")
        if u.path == "/resultado" and q.get("tipo") in TABLAS and q.get("key"):
            return self._json(resultado(q["tipo"], q["key"]))
        self._json({"error": "no encontrado"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        tipo = parse_qs(u.query).get("tipo", [""])[0]
        if u.path != "/subir" or tipo not in TABLAS:
            return self._json({"error": "usa /subir?tipo=brigada|facturas"}, 400)
        global subidas
        if MAX_SUBIDAS and subidas >= MAX_SUBIDAS:
            return self._json({"error": "Demo limit reached for now. Watch the video or check the repo."}, 429)
        datos = self.rfile.read(int(self.headers.get("content-length", 0)))
        if not datos or len(datos) > int(3.75 * 1024 * 1024):
            return self._json({"error": "la foto debe pesar entre 1 byte y 3.75 MB"}, 400)
        ts = time.strftime("%Y%m%d-%H%M%S")
        key = f"hojas/hoja-{ts}.jpg" if tipo == "brigada" else f"facturas/facturas-{ts}.jpg"
        s3.put_object(Bucket=BUCKET, Key=key, Body=datos, ContentType="image/jpeg")
        subidas += 1
        self._json({"key": key, "tipo": tipo})


if __name__ == "__main__":
    import os

    # Solo tu Mac por defecto. LAN=1 la abre a tu red (para subir desde el celular): no lo uses en wifi público.
    host = "0.0.0.0" if os.environ.get("LAN") == "1" else "127.0.0.1"
    print(f"Demo en http://localhost:8787 (escuchando en {host})")
    ThreadingHTTPServer((host, 8787), H).serve_forever()
