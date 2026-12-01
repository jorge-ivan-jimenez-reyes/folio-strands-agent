#!/usr/bin/env python3
"""Genera la voz en inglés de cada escena de guion.json con ElevenLabs.

   python3 demo/video/voz/generar.py            (todas las escenas)

La llave se lee de AWS Secrets Manager (cositas/elevenlabs) al correr; no se escribe ni se imprime.
Mismo esquema que marca/materiales/video-flow-soporte/voz/generar.py.
"""
import json, os, subprocess, sys, urllib.error, urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
VOZ = os.environ.get("VOZ_ID", "21m00Tcm4TlvDq8ikWAM")  # Rachel: voz premade de ElevenLabs, inglés americano, calmada
AJUSTES = {"stability": 0.5, "similarity_boost": 0.8, "style": 0.1, "speed": 1.05, "use_speaker_boost": True}


def llave():
    s = subprocess.run(["aws", "secretsmanager", "get-secret-value", "--secret-id", "cositas/elevenlabs", "--query", "SecretString",
                        "--output", "text"], capture_output=True, text=True, check=True).stdout.strip()
    try:
        d = json.loads(s)
        return next(v for k, v in d.items() if "key" in k.lower())
    except (ValueError, StopIteration):
        return s


def pide(url, cuerpo, cabeceras, k):
    r = urllib.request.Request(url, data=cuerpo, headers={"xi-api-key": k, "User-Agent": "faber-video/1.0", "Accept": "*/*", **cabeceras})
    try:
        with urllib.request.urlopen(r, timeout=180) as f:
            return f.read()
    except urllib.error.HTTPError as e:
        sys.exit(f"ElevenLabs contestó {e.code}: {e.read().decode('utf-8', 'replace')[:400]}")


def main():
    guion = json.load(open(os.path.join(AQUI, "..", "guion.json")))
    ids = sys.argv[1:] or [e["id"] for e in guion["escenas"]]
    escenas = {e["id"]: e for e in guion["escenas"]}
    os.makedirs(os.path.join(AQUI, "escenas"), exist_ok=True)
    k = llave()
    total = 0
    for id_ in ids:
        e = escenas[id_]
        mp3 = os.path.join(AQUI, "escenas", f"{id_}.mp3")
        audio = pide(f"https://api.elevenlabs.io/v1/text-to-speech/{VOZ}?output_format=mp3_44100_128",
                     json.dumps({"text": e["voz"], "model_id": "eleven_multilingual_v2", "language_code": "en",
                                 "voice_settings": AJUSTES}).encode(), {"Content-Type": "application/json"}, k)
        open(mp3, "wb").write(audio)
        total += len(e["voz"])
        dura = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", mp3],
                                    capture_output=True, text=True).stdout)
        print(f"{id_} · {dura:.2f} s")
    print(f"caracteres mandados: {total}")


if __name__ == "__main__":
    main()
