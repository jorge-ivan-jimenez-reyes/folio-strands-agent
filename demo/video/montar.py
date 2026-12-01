"""Arma folio-demo.mp4: tarjetas, la página grabada en tiempo real, capturas reales de la consola de AWS y la voz.

uv run --no-project --with pillow python demo/video/montar.py <frames_dir> <cards_dir> <segundos_reales_de_captura>
Cada bloque dura lo que su voz + un respiro; si la voz es más larga que la grabación, se sostiene el último cuadro.
"""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

AQUI = Path(__file__).resolve().parent
FR, CARDS, SEG = Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3])
TMP = CARDS / "consola"
TMP.mkdir(exist_ok=True)
W, H = 1280, 800
BG, INK, MUTED = (246, 243, 236), (31, 36, 48), (107, 111, 122)
HV = "/System/Library/Fonts/Helvetica.ttc"


def dura(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True).stdout)


def voz(id_):
    return AQUI / "voz" / "escenas" / f"{id_}.mp3"


def tarjeta_consola(src, titulo, nombre):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((48, 34), titulo, font=ImageFont.truetype(HV, 30, index=1), fill=INK)
    d.text((48, 74), "AWS console, this deployment, us-east-1", font=ImageFont.truetype(HV, 20), fill=MUTED)
    cap = Image.open(src).convert("RGB")
    k = min((W - 96) / cap.width, (H - 150) / cap.height)
    cap = cap.resize((int(cap.width * k), int(cap.height * k)), Image.LANCZOS)
    x, y = (W - cap.width) // 2, 120 + (H - 150 - cap.height) // 2
    d.rectangle([x - 2, y - 2, x + cap.width + 1, y + cap.height + 1], outline=(200, 194, 180), width=2)
    img.paste(cap, (x, y))
    out = TMP / nombre
    img.save(out, quality=92)
    return out


frames = sorted(FR.glob("f*.jpg"))
paso = SEG / len(frames)
# El bloque de facturas empieza cuando la pestaña "Small-business invoices" se pone blanca.
corte = next(i for i, f in enumerate(frames) if i > 20 and min(Image.open(f).getpixel((440, 180))[:3]) > 250)

C = AQUI / "consola"
consola = [tarjeta_consola(C / "1-dynamodb-tabla.png", "Amazon DynamoDB · brigada-resultados", "c1.jpg"),
           tarjeta_consola(C / "2-dynamodb-item.png", "One item per line: Berta Basquez, JUX-003, urgent", "c2.jpg"),
           tarjeta_consola(C / "3-cloudwatch-logs.png", "Amazon CloudWatch Logs · one event per sheet", "c3.jpg"),
           tarjeta_consola(C / "4-cloudwatch-traza.png", "The agent's tool trace for one sheet", "c4.jpg"),
           CARDS / "01-arq.jpg"]

bloques = [  # (id de voz, [(imagen, segundos)], es_grabacion)
    ("1-intro", [(CARDS / "00-intro.jpg", None)], False),
    ("2-diagrama", [(CARDS / "01-arq.jpg", None)], False),
    ("3-brigada", [(f, paso) for f in frames[:corte]], True),
    ("4-facturas", [(f, paso) for f in frames[corte:]], True),
    ("5-consola", [(c, None) for c in consola], False),
    ("6-cierre", [(CARDS / "03-cierre.jpg", None)], False),
]
lista, audios, t = [], [], 0.0
for id_, imgs, grabado in bloques:
    v = dura(voz(id_))
    necesita = v + 1.0
    if grabado:
        largo = sum(s for _, s in imgs)
        if largo < necesita:
            imgs[-1] = (imgs[-1][0], imgs[-1][1] + necesita - largo)
        else:  # la grabación es más larga que la voz: se acelera parejo (las esperas del agente) para no pasar de 2 min
            k = (necesita + 0.5) / largo
            imgs = [(i, s * k) for i, s in imgs]
    else:
        cada = max(necesita / len(imgs), 2.5)
        imgs = [(i, cada) for i, _ in imgs]
    audios.append((voz(id_), t + 0.4))
    lista += imgs
    t += sum(s for _, s in imgs)
    print(f"{id_}: voz {v:.1f} s, bloque {sum(s for _, s in imgs):.1f} s")

# Cada bloque se codifica aparte con su duración exacta y luego se pegan: así la voz no se desfasa.
SEGS = CARDS / "segmentos"
SEGS.mkdir(exist_ok=True)
partes = []
for n, (img, seg) in enumerate(lista):
    out_seg = SEGS / f"s{n:05d}.ts"
    partes.append((out_seg, seg))
txt = CARDS / "lista-final.txt"
txt.write_text("".join(f"file '{img}'\nduration {seg:.5f}\n" for img, seg in lista))
# fps=30 con duraciones de concat da redondeos; se calcula el total esperado y se fuerza con setpts por cuadro.
mudo = CARDS / "mudo.mp4"
cuadros, acum, hechos = [], 0.0, 0
for img, seg in lista:  # redondeo sobre el tiempo acumulado: el total y cada inicio de bloque quedan exactos
    acum += seg
    reps = round(acum * 30) - hechos
    if reps > 0:
        cuadros.append((img, reps))
        hechos += reps
seq = CARDS / "seq"
import shutil
shutil.rmtree(seq, ignore_errors=True)
seq.mkdir()
k = 0
for img, reps in cuadros:
    for _ in range(reps):
        (seq / f"{k:06d}.jpg").symlink_to(img)
        k += 1
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", "30", "-i", str(seq / "%06d.jpg"),
                "-vf", "scale=1280:800,format=yuv420p", "-c:v", "libx264", "-crf", "20", "-r", "30", str(mudo)], check=True)
print("video mudo:", f"{k / 30:.1f} s")
entradas, filtros = [], []
for i, (a, ini) in enumerate(audios):
    entradas += ["-i", str(a)]
    ms = int(ini * 1000)
    filtros.append(f"[{i + 1}:a]adelay={ms}|{ms}[a{i}]")
mezcla = ";".join(filtros) + ";" + "".join(f"[a{i}]" for i in range(len(audios))) + f"amix=inputs={len(audios)}:normalize=0,loudnorm=I=-16:TP=-1.5,aformat=channel_layouts=stereo,apad[voz]"
out = AQUI / "folio-demo.mp4"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mudo), *entradas, "-filter_complex", mezcla, "-map", "0:v", "-map", "[voz]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)], check=True)
print(out, f"{t:.1f} s")
