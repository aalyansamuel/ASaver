"""
ASaver para iPhone · instalador y actualizador (se ejecuta dentro de a-Shell o a-Shell mini).

La web de ASaver te da el comando exacto, algo así:
    python3 -c "B='https://TU-USUARIO.github.io/asaver/';import urllib.request as u;exec(u.urlopen(B+'ios/instalar.py').read())"

Puedes pegarlo otra vez cuando quieras: actualiza ASaver al momento y conserva tu configuración.
"""

import importlib.util
import os
import sys
import time
import urllib.request

BASE = str(globals().get("B") or (sys.argv[1] if len(sys.argv) > 1 else "")).strip()
if BASE and not BASE.endswith("/"):
    BASE += "/"
CASA = os.path.join(os.path.expanduser("~"), "Documents", "ASaver")
MOTOR = os.path.join(CASA, "asaver_ios.py")
PRIMERA_VEZ = not os.path.exists(os.path.join(CASA, "config.json"))

print("\nASaver para iPhone · " + ("instalación" if PRIMERA_VEZ else "actualización"))
print("--------------------------------")
if not BASE.startswith("https://") and not os.environ.get("ASAVER_PERMITIR_HTTP"):
    print("✖ Falta la dirección de la web. Copia el comando completo desde la web de ASaver.")
    raise SystemExit(1)

print("\n[1/3] Descargando ASaver…")
try:
    codigo = urllib.request.urlopen(f"{BASE}ios/asaver_ios.py?t={int(time.time())}", timeout=30).read()
    if b"ASaver para iPhone" not in codigo:
        raise ValueError("archivo incorrecto")
    compile(codigo, MOTOR, "exec")  # comprueba que ha llegado entero
except Exception as e:  # noqa: BLE001
    print("✖ No se pudo descargar ASaver. Comprueba la conexión y vuelve a pegar el comando.")
    print("  ", e)
    raise SystemExit(1)
os.makedirs(os.path.join(CASA, "Descargas"), exist_ok=True)
with open(MOTOR + ".nuevo", "wb") as f:
    f.write(codigo)
os.replace(MOTOR + ".nuevo", MOTOR)

# El propio motor sabe qué componentes necesita y en qué versión
_spec = importlib.util.spec_from_file_location("asaver_motor", MOTOR)
motor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(motor)
motor._asegurar_sitio_usuario()
cfg = motor.cargar_config()
cfg["base"] = BASE

print("\n[2/3] Motor de descarga (yt-dlp)…")
if not os.environ.get("ASAVER_SIN_PIP"):
    faltan = motor._pendientes()
    if faltan is None:  # no se pudo consultar: que lo resuelva pip
        faltan = motor.PAQUETES.split()
    if faltan:
        print("  Instalando " + ", ".join(x.split("==")[0] for x in faltan) + ". Puede tardar 1-3 minutos…", flush=True)
        os.system("pip install -U --disable-pip-version-check " + " ".join(faltan))
        motor._recargar_motor()
    else:
        print("  Ya lo tienes al día.")
    if not motor._motor_listo():  # quedó a medias en otro intento
        motor._instalar(motor.PAQUETES.split(), "--force-reinstall --no-deps ")
        motor._instalar(motor._pendientes() or [])

print("\n[3/3] Comprobando…")
ok = True
try:
    import yt_dlp
    print("  ✓ Motor yt-dlp", yt_dlp.version.__version__)
except ImportError:
    ok = False
    print("  ✗ El motor no se ha instalado. Comprueba la conexión y vuelve a pegar el comando.")
_v = motor._version(motor.COMPLEMENTO)
print("  ✓ Complemento de YouTube para iPhone " + _v if _v
      else "  ! Falta el complemento de YouTube; se reintentará en la primera descarga.")

cfg["pendientes"] = []
cfg["ultima_actualizacion"] = time.time() if ok and _v else 0
motor.guardar_config(cfg)
if ok:
    print(f"\n✅ ASaver instalado (versión {motor.VERSION}).")
    print("   Vuelve a la web de ASaver y sigue con el paso 3: crear los atajos." if PRIMERA_VEZ
          else "   Tu configuración sigue igual. Ya puedes volver a la web y descargar.")
