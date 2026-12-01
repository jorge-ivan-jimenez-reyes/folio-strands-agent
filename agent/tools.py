"""Tools for the brigade agent. All patient data is fictitious (agent/data/pacientes.json).

The search tools are read-only and deterministic: the matcher scores, the model only explains.
guardar_resultado is the only write: one row per sheet line, in its own table (never the patient records).
"""

import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from strands import tool

from matching import UMBRAL_MISMA, UMBRAL_POSIBLE, comparar

PACIENTES = json.loads((Path(__file__).parent / "data" / "pacientes.json").read_text())["pacientes"]
POR_FOLIO = {p["folio"]: p for p in PACIENTES}


def _resumen(p: dict) -> dict:
    nombre = " ".join(x for x in (p["nombre"], p["apellidoPaterno"], p.get("apellidoMaterno")) if x)
    return {"folio": p["folio"], "nombre": nombre, "nacimiento": p.get("nacimiento"), "comunidad": p["comunidad"],
            "estudios": len(p["estudios"]), "anormales": sum(e["resultado"] == "anormal" for e in p["estudios"]),
            "pendientes": sum(e["resultado"] == "pendiente" for e in p["estudios"])}


@tool
def buscar_paciente(nombre: str, apellido_paterno: str, apellido_materno: str = "", edad: int | None = None,
                    nacimiento: str = "", comunidad: str = "") -> dict:
    """Search the brigade's records for a returning patient, even if her name is written differently
    (nicknames like Lupe/Chayo, abbreviations like Ma./Hdz, spelling errors like Vázquez/Basquez).
    Pass the fields exactly as written on the paper sheet; nacimiento as YYYY-MM-DD if known.
    Returns up to 5 candidates with score (0-1), reasons and a verdict:
    'misma persona' (>=0.95), 'posible, confirmar con la paciente' (>=0.82) or none."""
    q = {"nombre": nombre, "apellidoPaterno": apellido_paterno, "apellidoMaterno": apellido_materno or None,
         "edad": edad, "nacimiento": nacimiento or None, "comunidad": comunidad or None}
    hits = []
    for p in PACIENTES:
        puntaje, razones = comparar(q, p)
        if puntaje >= UMBRAL_POSIBLE - 0.12:
            veredicto = ("misma persona" if puntaje >= UMBRAL_MISMA
                         else "posible, confirmar con la paciente" if puntaje >= UMBRAL_POSIBLE else "poco probable")
            hits.append({**_resumen(p), "puntaje": round(puntaje, 2), "razones": razones, "veredicto": veredicto})
    hits.sort(key=lambda h: -h["puntaje"])
    return {"consulta": q, "candidatas": hits[:5], "datosFicticios": True}


@tool
def historial(folio: str) -> dict:
    """Full screening history (mammography, ultrasound, pap smear) of one patient by folio, e.g. JUX-001."""
    p = POR_FOLIO.get(folio.strip().upper())
    if not p:
        return {"error": f"No existe el folio {folio}"}
    return {**_resumen(p), "estudios": sorted(p["estudios"], key=lambda e: e["fecha"]), "datosFicticios": True}


@tool
def posibles_duplicados(comunidad: str = "") -> dict:
    """Find pairs of records that are probably the same woman registered twice (optionally in one community).
    Mother and daughter with the same name are kept apart by birth year."""
    lista = [p for p in PACIENTES if not comunidad or comunidad.lower() in p["comunidad"].lower()]
    pares = []
    for i, a in enumerate(lista):
        for b in lista[i + 1:]:
            puntaje, razones = comparar(a, b)
            if puntaje >= UMBRAL_POSIBLE:
                pares.append({"a": _resumen(a), "b": _resumen(b), "puntaje": round(puntaje, 2), "razones": razones})
    pares.sort(key=lambda x: -x["puntaje"])
    return {"pares": pares, "total": len(pares), "datosFicticios": True}


@tool
def seguimiento_pendiente(comunidad: str = "") -> dict:
    """Patients with an abnormal result or a pending study (lab not back yet), oldest first.
    Use it to plan who the brigade must find on its next visit."""
    out = []
    for p in PACIENTES:
        if comunidad and comunidad.lower() not in p["comunidad"].lower():
            continue
        for e in p["estudios"]:
            if e["resultado"] in ("anormal", "pendiente"):
                dias = (date.today() - date.fromisoformat(e["fecha"][:10])).days
                out.append({**_resumen(p), "estudio": e["tipo"], "fecha": e["fecha"], "resultado": e["resultado"],
                            "diasDesde": dias, "nota": e.get("nota", "")})
    out.sort(key=lambda x: (x["resultado"] != "anormal", -x["diasDesde"]))
    return {"pendientes": out, "total": len(out), "datosFicticios": True}


RESULTADOS_LOCAL = Path(__file__).resolve().parent.parent / "demo" / "resultados_local.jsonl"
_tabla = None


@tool
def guardar_resultado(hoja: str, renglon: int, nombre_leido: str, veredicto: str, aviso: str,
                      folio_candidato: str = "", score: float = 0.0, prioridad: str = "normal") -> dict:
    """Save the outcome for ONE line of a paper sheet. Call it exactly once per line, after searching.
    hoja: the sheet id exactly as given in the user message. renglon: line number on the sheet (1, 2, 3...).
    nombre_leido: the full name exactly as written on the paper, uncorrected.
    veredicto: one of 'misma persona', 'posible', 'nueva', 'ilegible'.
    aviso: one short sentence for the nurse: what to do today (abnormal/pending result first, what to confirm,
    or which field could not be read).
    folio_candidato and score: the best candidate from buscar_paciente, if any; leave empty for 'nueva'.
    prioridad: 'urgente' if any matched folio has an ABNORMAL result, 'pendiente' if only pending results,
    otherwise 'normal'."""
    item = {"hoja": hoja, "renglon": int(renglon), "nombre_leido": nombre_leido, "veredicto": veredicto,
            "aviso": aviso, "folio_candidato": folio_candidato.strip().upper(), "score": round(float(score), 2),
            "prioridad": prioridad, "creado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    tabla = os.environ.get("TABLE_NAME")
    if tabla:
        global _tabla
        if _tabla is None:
            import boto3

            _tabla = boto3.resource("dynamodb").Table(tabla)
        _tabla.put_item(Item={**item, "score": Decimal(str(item["score"]))})
        return {"guardado": True, "destino": f"dynamodb:{tabla}", "hoja": hoja, "renglon": item["renglon"]}
    RESULTADOS_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    with RESULTADOS_LOCAL.open("a", encoding="utf-8") as f:
        f.write(json.dumps(item, ensure_ascii=False) + "\n")
    return {"guardado": True, "destino": str(RESULTADOS_LOCAL), "hoja": hoja, "renglon": item["renglon"]}


AVISOS_LOCAL = RESULTADOS_LOCAL.parent / "avisos_local.jsonl"
_sns = None


@tool
def avisar_coordinadora(hoja: str, asunto: str, mensaje: str, folios: list[str]) -> dict:
    """Email the brigade coordinator about urgent lines of a sheet. Call it at most once per sheet, after all
    guardar_resultado calls, and only if at least one line matched a patient with an ABNORMAL result
    (pending-only results do not trigger an email).
    asunto: short subject, e.g. 'Brigada San Martín Peras: 1 resultado anormal sin seguimiento'.
    mensaje: plain text, one line per urgent woman: name as written, folio(s), the abnormal result and date,
    and what to do today. folios: the folios mentioned."""
    aviso = {"hoja": hoja, "asunto": asunto[:100], "mensaje": mensaje, "folios": folios,
             "creado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    topic = os.environ.get("TOPIC_ARN")
    if topic:
        global _sns
        if _sns is None:
            import boto3

            _sns = boto3.client("sns")
        cuerpo = f"{mensaje}\n\nSheet: {hoja}\nFictitious data (demo)."
        r = _sns.publish(TopicArn=topic, Subject=aviso["asunto"], Message=cuerpo)
        return {"enviado": True, "destino": "sns-email", "messageId": r["MessageId"]}
    with AVISOS_LOCAL.open("a", encoding="utf-8") as f:
        f.write(json.dumps(aviso, ensure_ascii=False) + "\n")
    return {"enviado": True, "destino": str(AVISOS_LOCAL)}


TOOLS = [buscar_paciente, historial, posibles_duplicados, seguimiento_pendiente, guardar_resultado,
         avisar_coordinadora]
