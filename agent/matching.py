"""Recognize a returning patient even when her name was written differently.

Port of Expediente Rosa's matcher (Nerdearla Vibeathon CDMX, 21-nov-2026): Spanish nicknames and
abbreviations, common spelling errors (b/v, s/z/c, y/ll, silent h, j/g), Jaro-Winkler and birth year.
Deterministic on purpose: the model never decides who is the same person, this code scores it.
"""

import re
import unicodedata
from datetime import date

APODOS = {
    "ma": "maria", "mari": "maria", "lupe": "guadalupe", "lupita": "guadalupe", "chuy": "jesus", "chuya": "jesus",
    "lucha": "luz", "concha": "concepcion", "conchita": "concepcion", "chela": "graciela", "lola": "dolores",
    "paty": "patricia", "pati": "patricia", "vero": "veronica", "rosy": "rosa", "chayo": "rosario",
    "meche": "mercedes", "nena": "", "tona": "antonia", "cuca": "refugio", "cata": "catalina", "yola": "yolanda",
    "mague": "margarita",
}
ABREV = {"hdz": "hernandez", "glz": "gonzalez", "mtz": "martinez", "rdz": "rodriguez"}
PARTICULAS = {"de", "del", "la", "las", "los", "y"}
UMBRAL_POSIBLE = 0.82
UMBRAL_MISMA = 0.95


def normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFD", (texto or "").lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z.\s]", " ", t)
    out = []
    for p in t.split():
        p = p.rstrip(".")
        p = APODOS.get(p, p)
        p = ABREV.get(p, p)
        if p and p not in PARTICULAS:
            out.append(p)
    return " ".join(out)


def fonetica(w: str) -> str:
    w = re.sub(r"^h", "", w)
    w = w.replace("ll", "y").replace("v", "b").replace("z", "s")
    w = re.sub(r"c([ei])", r"s\1", w)
    w = re.sub(r"g([ei])", r"j\1", w)
    w = w.replace("qu", "k").replace("c", "k")
    return re.sub(r"(.)\1+", r"\1", w)


def jaro_winkler(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    rango = max(0, max(len(a), len(b)) // 2 - 1)
    ma, mb = [False] * len(a), [False] * len(b)
    m = 0
    for i, ch in enumerate(a):
        for j in range(max(0, i - rango), min(len(b), i + rango + 1)):
            if not mb[j] and ch == b[j]:
                ma[i] = mb[j] = True
                m += 1
                break
    if not m:
        return 0.0
    t = k = 0
    for i, ch in enumerate(a):
        if ma[i]:
            while not mb[k]:
                k += 1
            if ch != b[k]:
                t += 1
            k += 1
    jaro = (m / len(a) + m / len(b) + (m - t / 2) / m) / 3
    p = 0
    while p < 4 and p < len(a) and p < len(b) and a[p] == b[p]:
        p += 1
    return jaro + p * 0.1 * (1 - jaro)


def _anio(p: dict) -> int | None:
    if p.get("nacimiento"):
        return int(p["nacimiento"][:4])
    if p.get("edad") is not None:
        return date.today().year - int(p["edad"])
    return None


def comparar(a: dict, b: dict) -> tuple[float, list[str]]:
    """Score 0..1 that a and b are the same woman, with the reasons."""
    f = lambda s: " ".join(fonetica(w) for w in normalizar(s or "").split())  # noqa: E731
    razones = []
    s_nom = jaro_winkler(f(a.get("nombre")), f(b.get("nombre")))
    s_pat = jaro_winkler(f(a.get("apellidoPaterno")), f(b.get("apellidoPaterno")))
    if a.get("apellidoMaterno") and b.get("apellidoMaterno"):
        s_mat = jaro_winkler(f(a["apellidoMaterno"]), f(b["apellidoMaterno"]))
        puntaje = s_nom * 0.35 + s_pat * 0.35 + s_mat * 0.15
    else:
        puntaje = (s_nom + s_pat) / 2 * 0.85
    if s_nom > 0.9:
        razones.append("nombre parecido")
    if s_pat > 0.9:
        razones.append("apellido paterno parecido")
    ya, yb = _anio(a), _anio(b)
    if a.get("nacimiento") and a.get("nacimiento") == b.get("nacimiento"):
        puntaje += 0.15
        razones.append("misma fecha de nacimiento")
    elif ya and yb and abs(ya - yb) <= 1:
        puntaje += 0.10
        razones.append("misma edad (±1 año)")
    elif ya and yb:
        puntaje -= 0.15
        razones.append(f"edades distintas ({ya} vs {yb})")
    if a.get("comunidad") and b.get("comunidad") and normalizar(a["comunidad"]) == normalizar(b["comunidad"]):
        puntaje += 0.05
        razones.append("misma comunidad")
    return max(0.0, min(1.0, puntaje)), razones
