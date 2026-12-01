"""Entrada de Lambda.

Acepta (a) notificación de S3 (foto de una hoja en papel bajo hojas/), (b) invocación directa {"prompt": "..."}
y (c) Function URL (body JSON con "prompt"). El handler solo entrega la imagen o el texto: cuántas búsquedas
hacer y en qué orden lo decide el agente.
"""

import base64
import json
from pathlib import PurePosixPath
from urllib.parse import unquote_plus

from agent import MODEL, build_agent
from facturas import build_agent_facturas

MAX_BYTES = int(3.75 * 1024 * 1024)  # tope de Bedrock Converse por imagen
FORMATOS = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}
_s3 = None


class HojaInvalida(ValueError):
    pass


def _formato(nombre: str) -> str:
    ext = PurePosixPath(nombre).suffix.lower()
    if ext not in FORMATOS:
        raise HojaInvalida(f"Formato no soportado '{ext or nombre}': usa jpg, jpeg, png o webp")
    return FORMATOS[ext]


def _muy_grande(n: int) -> HojaInvalida:
    return HojaInvalida(f"La foto pesa {n / 1024 / 1024:.2f} MB y el máximo es 3.75 MB: tómala con menor resolución")


def _descargar(bucket: str, key: str) -> bytes:
    global _s3
    if _s3 is None:
        import boto3

        _s3 = boto3.client("s3")
    obj = _s3.get_object(Bucket=bucket, Key=key)
    if obj["ContentLength"] > MAX_BYTES:  # se revisa antes de leer el cuerpo
        raise _muy_grande(obj["ContentLength"])
    return obj["Body"].read()


def tipo_de(key: str) -> str:
    """facturas/ (o un archivo con 'factura' en el nombre) va al agente de facturas; lo demás, a brigadas."""
    return "facturas" if key.startswith("facturas/") or "factura" in PurePosixPath(key).name.lower() else "brigada"


def bloques_hoja(hoja: str, formato: str, datos: bytes, tipo: str = "brigada") -> list[dict]:
    """Mensaje para el agente: texto con el id del documento + la foto (ContentBlock de Strands, igual que Converse)."""
    if len(datos) > MAX_BYTES:
        raise _muy_grande(len(datos))
    texto = (f"Lista de facturas por pagar. lista = {hoja}\nLee la foto y revisa cada renglón antes de pagar."
             if tipo == "facturas" else
             f"Hoja de registro de la brigada. hoja = {hoja}\nLee la foto y revisa cada renglón contra los registros.")
    return [{"text": texto}, {"image": {"format": formato, "source": {"bytes": datos}}}]


def ejecutar(entrada, hoja: str | None = None, tipo: str = "brigada") -> dict:
    """Corre el agente que toca y arma el payload que va a CloudWatch y al que llama."""
    agente = build_agent_facturas(MODEL) if tipo == "facturas" else build_agent()
    result = agente(entrada)
    usage = result.metrics.accumulated_usage
    metricas = result.metrics.tool_metrics
    traza = [b["toolUse"]["name"] for m in agente.messages if m["role"] == "assistant"
             for b in m["content"] if "toolUse" in b]
    return {
        "hoja": hoja,
        "agente": tipo,
        "answer": str(result).strip(),
        "tools_used": list(metricas.keys()),
        "tool_calls": {nombre: m.call_count for nombre, m in metricas.items()},
        "tool_errors": {nombre: m.error_count for nombre, m in metricas.items() if m.error_count},
        "tool_trace": traza,
        "tokens": {"input": usage.get("inputTokens"), "output": usage.get("outputTokens")},
    }


def _prompt(event: dict) -> str:
    if "prompt" in event:
        return event["prompt"]
    body = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    return json.loads(body).get("prompt", "")


def _log(payload: dict) -> dict:
    print(json.dumps(payload, ensure_ascii=False))
    return payload


def handler(event, _context):
    registros = event.get("Records") or []
    if registros and "s3" in registros[0]:
        s3 = registros[0]["s3"]
        bucket, key = s3["bucket"]["name"], unquote_plus(s3["object"]["key"])
        tipo = tipo_de(key)
        try:
            entrada = bloques_hoja(key, _formato(key), _descargar(bucket, key), tipo)
        except HojaInvalida as e:
            return _log({"hoja": key, "agente": tipo, "error": str(e)})
        return _log(ejecutar(entrada, hoja=key, tipo=tipo))

    prompt = _prompt(event)
    if not prompt:
        return _log({"hoja": None, "error": "missing 'prompt'"})
    return _log(ejecutar(prompt))
