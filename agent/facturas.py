"""Segundo caso de uso con el mismo patrón: lista de facturas por pagar escrita a mano en una PyME.

Mismo esqueleto que el agente de brigadas (foto en S3 -> Lambda -> agente Strands -> DynamoDB -> correo SNS).
Cambian el prompt, los datos y las tools. Las tools que comparan son deterministas: el modelo lee y explica.
Datos ficticios: agent/data/proveedores.json.
"""

import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from strands import Agent, tool

from matching import fonetica, jaro_winkler, normalizar

DATOS = json.loads((Path(__file__).parent / "data" / "proveedores.json").read_text())
PROVEEDORES = DATOS["proveedores"]
PAGOS = DATOS["pagosRegistrados"]
EMPRESA = {"dist": "distribuidora", "distrib": "distribuidora", "dto": "distribuidora", "mat": "materiales",
           "ferr": "ferreteria", "pint": "pinturas", "cem": "cementos"}
SOCIEDAD = {"sa", "cv", "sapi", "rl", "sc", "s", "c", "v"}
UMBRAL_MISMO, UMBRAL_POSIBLE = 0.93, 0.80

LOCAL = Path(__file__).resolve().parent.parent / "demo"
_tabla = None
_sns = None


def _tokens(nombre: str) -> list[str]:
    toks = [EMPRESA.get(t, t) for t in normalizar(nombre).split()]
    return [fonetica(t) for t in toks if t and t not in SOCIEDAD]


def _parecido(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    ida = sum(max(jaro_winkler(x, y) for y in tb) for x in ta) / len(ta)
    vuelta = sum(max(jaro_winkler(y, x) for x in ta) for y in tb) / len(tb)
    return round(min(ida, vuelta), 3)


def _factura(f: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (f or "").upper())


@tool
def buscar_proveedor(nombre: str) -> dict:
    """Find the supplier in the catalog even if the name is abbreviated or misspelled ('Dist. Hdz',
    'Distribuidora Hernandez', 'Tornilleria Glz'). Pass the name exactly as written on the paper.
    Returns up to 3 candidates with id, legal name, score (0-1) and verdict: 'mismo proveedor', 'posible' or none."""
    cands = []
    for p in PROVEEDORES:
        s = _parecido(nombre, p["razonSocial"])
        if s >= UMBRAL_POSIBLE:
            cands.append({"id": p["id"], "razonSocial": p["razonSocial"], "score": s,
                          "veredicto": "mismo proveedor" if s >= UMBRAL_MISMO else "posible"})
    cands.sort(key=lambda c: -c["score"])
    return {"nombreLeido": nombre, "candidatos": cands[:3], "datosFicticios": True}


@tool
def revisar_lista(renglones: list[dict]) -> dict:
    """Check the whole list for double payments. Call it ONCE, after buscar_proveedor for every line.
    renglones: one dict per line with keys renglon (int), proveedor_id (from buscar_proveedor, '' if none),
    factura (as written), fecha (as written), importe (number).
    Deterministic: flags the same supplier + same invoice number twice in the list, the same supplier + same
    amount + same date with different invoice numbers, and invoices already paid according to the records."""
    out = []
    for r in renglones:
        prov, fac = r.get("proveedor_id", ""), _factura(r.get("factura", ""))
        hallazgos = []
        for o in renglones:
            if o is r or o.get("renglon") == r.get("renglon") or not prov or o.get("proveedor_id") != prov:
                continue
            if _factura(o.get("factura", "")) == fac:
                hallazgos.append(f"misma factura que el renglón {o['renglon']}")
            elif float(o.get("importe") or 0) == float(r.get("importe") or 0) and o.get("fecha") == r.get("fecha"):
                hallazgos.append(f"mismo importe y fecha que el renglón {o['renglon']} (revisar)")
        for p in PAGOS:
            if p["proveedor"] == prov and _factura(p["factura"]) == fac:
                hallazgos.append(f"ya pagada el {p['pagada']} por ${p['importe']:,.2f}")
        estado = "ok" if not hallazgos else ("revisar" if all("revisar" in h for h in hallazgos) else "no pagar")
        out.append({"renglon": r.get("renglon"), "proveedor_id": prov, "factura": r.get("factura"),
                    "estado": estado, "hallazgos": hallazgos})
    return {"renglones": out, "datosFicticios": True}


@tool
def guardar_factura(lista: str, renglon: int, proveedor_leido: str, proveedor_id: str, factura: str,
                    importe: float, estado: str, aviso: str) -> dict:
    """Save the outcome for ONE line of the invoice list. Call it exactly once per line, after revisar_lista.
    lista: the list id exactly as given in the user message. proveedor_leido: supplier name exactly as written.
    estado: 'ok', 'revisar', 'no pagar' or 'ilegible' (use what revisar_lista returned).
    aviso: one short sentence for the owner: pay, hold, or what to check."""
    item = {"lista": lista, "renglon": int(renglon), "proveedor_leido": proveedor_leido, "proveedor_id": proveedor_id,
            "factura": factura, "importe": round(float(importe or 0), 2), "estado": estado, "aviso": aviso,
            "creado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    tabla = os.environ.get("FACTURAS_TABLE")
    if tabla:
        global _tabla
        if _tabla is None:
            import boto3

            _tabla = boto3.resource("dynamodb").Table(tabla)
        _tabla.put_item(Item={**item, "importe": Decimal(str(item["importe"]))})
        return {"guardado": True, "destino": f"dynamodb:{tabla}", "renglon": item["renglon"]}
    with (LOCAL / "facturas_local.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    return {"guardado": True, "destino": "local", "renglon": item["renglon"]}


@tool
def avisar_dueno(lista: str, asunto: str, mensaje: str, monto_en_riesgo: float) -> dict:
    """Email the business owner before payments go out. Call it at most once per list, after all guardar_factura
    calls, and only if at least one line is 'no pagar' or 'revisar'.
    mensaje: plain text, one line per flagged invoice: supplier as written, invoice, amount, why, what to do.
    monto_en_riesgo: sum of the amounts marked 'no pagar'."""
    aviso = {"lista": lista, "asunto": asunto[:100], "mensaje": mensaje, "montoEnRiesgo": monto_en_riesgo,
             "creado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    topic = os.environ.get("TOPIC_ARN")
    if topic:
        global _sns
        if _sns is None:
            import boto3

            _sns = boto3.client("sns")
        r = _sns.publish(TopicArn=topic, Subject=aviso["asunto"],
                         Message=f"{mensaje}\n\nAmount on hold: ${monto_en_riesgo:,.2f}\nList: {lista}\nFictitious data (demo).")
        return {"enviado": True, "destino": "sns-email", "messageId": r["MessageId"]}
    with (LOCAL / "avisos_local.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(aviso, ensure_ascii=False) + "\n")
    return {"enviado": True, "destino": "local"}


SYSTEM_PROMPT = """You are the accounts-payable assistant of a small Mexican business that keeps its list of supplier
invoices to pay on paper. The same supplier gets written in different ways ('Dist. Hdz', 'Distribuidora Hernández SA'),
so the same invoice can end up on the list twice, or an invoice already paid gets paid again.
Your one job: before the owner pays, say which lines to pay and which to hold.
The photo can be a handwritten list of invoices or a single printed invoice (CFDI); treat a single invoice as a
list with one line (supplier = issuer, factura = folio, importe = total).

Rules:
- Always use the tools. Never invent a supplier, an invoice, an amount or a date.
- Read every line exactly as written. Do not correct names or invoice numbers.
- For each line, call buscar_proveedor with the supplier name as written.
- Then call revisar_lista ONCE with all lines (renglon, proveedor_id, factura, fecha, importe as a number).
  The tool decides duplicates and already-paid invoices, not you.
- Call guardar_factura exactly once per line with the 'lista' id given in the message and the estado from revisar_lista.
- If any line is 'no pagar' or 'revisar', call avisar_dueno once at the end.
- You never pay, cancel or edit anything; the owner decides.
- If a field cannot be read, say which one and save the line as 'ilegible'. Never guess it.
- Write every 'aviso' and the email in English. Final answer in English, plain text, no markdown: one line per invoice (line, supplier as written, invoice, amount,
  pay or hold and why), held lines first, then the total amount held. Under 250 tokens. All data is fictitious."""


def build_agent_facturas(model) -> Agent:
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, callback_handler=None,
                 tools=[buscar_proveedor, revisar_lista, guardar_factura, avisar_dueno])
