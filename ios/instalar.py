"""
ASaver para iPhone · instalador (se ejecuta una sola vez dentro de a-Shell mini).

La web de ASaver te da el comando exacto, algo así:
    python3 -c "B='https://TU-USUARIO.github.io/asaver/';import urllib.request as u;exec(u.urlopen(B+'ios/instalar.py').read())"
"""

import importlib
import json
import os
import site
import sys
import time
import urllib.request

BASE = str(globals().get("B") or (sys.argv[1] if len(sys.argv) > 1 else "")).strip()
if BASE and not BASE.endswith("/"):
    BASE += "/"
CASA = os.path.join(os.path.expanduser("~"), "Documents", "ASaver")
DESCARGAS = os.path.join(CASA, "Descargas")
PARA_LARK = os.path.join(CASA, "Para Lark")  # carpeta fija para importar en Lark Player
CONFIG = os.path.join(CASA, "config.json")
PAQUETES = "yt-dlp yt-dlp-ejs yt-dlp-apple-webkit-jsi mutagen certifi"

print("\nASaver para iPhone · instalación")
print("--------------------------------")
if not BASE.startswith("https://") and not os.environ.get("ASAVER_PERMITIR_HTTP"):
    print("✖ Falta la dirección de la web. Copia el comando completo desde la web de ASaver.")
    raise SystemExit(1)

os.makedirs(DESCARGAS, exist_ok=True)
os.makedirs(PARA_LARK, exist_ok=True)

print("\n[1/3] Instalando el motor de descarga (yt-dlp). Puede tardar 1-3 minutos…")
if not os.environ.get("ASAVER_SIN_PIP"):
    os.system("pip install -U --disable-pip-version-check " + PAQUETES)

print("\n[2/3] Descargando ASaver…")
codigo = urllib.request.urlopen(BASE + "ios/asaver_ios.py", timeout=30).read()
if b"ASaver para iPhone" not in codigo:
    print("✖ No se pudo descargar ASaver. Comprueba la conexión y vuelve a pegar el comando.")
    raise SystemExit(1)
with open(os.path.join(CASA, "asaver_ios.py"), "wb") as f:
    f.write(codigo)

cfg = {}
try:
    with open(CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
except (OSError, ValueError):
    pass
cfg.update({"base": BASE, "ultima_actualizacion": time.time()})
for k, v in {"tipo": "video", "calidad": "max", "compatible": True,
             "formato_audio": "m4a", "destino": "compartir", "dias_conservar": 3}.items():
    cfg.setdefault(k, v)
with open(CONFIG, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, ensure_ascii=False)

print("\n[3/3] Comprobando…")
# pip instala en la carpeta de usuario; si no existía al arrancar Python, hay que añadirla
try:
    _ruta = site.getusersitepackages()
    if os.path.isdir(_ruta) and _ruta not in sys.path:
        site.addsitedir(_ruta)
except Exception:  # noqa: BLE001
    pass
importlib.invalidate_caches()
ok = True
try:
    import yt_dlp
    print("  ✓ Motor yt-dlp", yt_dlp.version.__version__)
except ImportError:
    ok = False
    print("  ✗ El motor no se ha instalado. Comprueba la conexión y vuelve a pegar el comando.")
try:
    from importlib.metadata import version
    print("  ✓ Complemento de YouTube para iPhone", version("yt-dlp-apple-webkit-jsi"))
except Exception:  # noqa: BLE001
    print("  ! Falta el complemento de YouTube; se reintentará en la primera descarga.")
    cfg["ultima_actualizacion"] = 0  # fuerza la actualización en la primera descarga
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)

if ok:
    print("\n✅ ASaver instalado (carpeta ASaver de a-Shell).")
    print("   Vuelve a la web de ASaver y sigue con el paso 3: crear los dos atajos.")
