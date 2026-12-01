"""Prueba local.

uv run run_local.py demo/hojas/x.jpg   -> mismo camino que la notificación de S3, leyendo el archivo local
uv run run_local.py "tu pregunta"      -> texto, como antes
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "agent"))
from handler import HojaInvalida, _formato, bloques_hoja, ejecutar, handler, tipo_de  # noqa: E402

args = sys.argv[1:]
archivo = Path(args[0]) if len(args) == 1 else None
if archivo and archivo.is_file():
    try:
        tipo = tipo_de(archivo.name)
        out = ejecutar(bloques_hoja(archivo.name, _formato(archivo.name), archivo.read_bytes(), tipo),
                       hoja=archivo.name, tipo=tipo)
    except HojaInvalida as e:
        out = {"hoja": archivo.name, "error": str(e)}
else:
    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()):  # el handler ya imprime la línea de CloudWatch
        out = handler({"prompt": " ".join(args) or "¿Quién tiene seguimiento pendiente en Metlatónoc?"}, None)
print(json.dumps(out, indent=2, ensure_ascii=False))
