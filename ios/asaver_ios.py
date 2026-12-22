"""
ASaver para iPhone · motor de descarga.

Se ejecuta dentro de la app a-Shell o a-Shell mini (gratuitas) en el propio iPhone; no hace
falta ningún ordenador. Lo lanza el atajo «ASaver» con:

    python3 ~/Documents/ASaver/asaver_ios.py '<entrada codificada>'

La entrada puede ser:
  · un enlace (al compartir desde YouTube, TikTok, Instagram…), o
  · «ASAVER1.<datos>» cuando viene de la web de ASaver (con tipo y calidad).

Al terminar abre, con el nombre del archivo, uno de estos atajos según el destino elegido:
  · «ASaver Guardar»: muestra el menú Compartir (Guardar vídeo, Guardar en Archivos, otras apps…).
  · «ASaver Lark»: abre el archivo directamente en Lark Player («Abrir en…»).
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import re
import shutil
import site
import sys
import time
import traceback
import urllib.parse
import urllib.request
import zipfile

VERSION = "1.6"
MAX_ENLACES = 50  # por tanda
CASA = os.path.join(os.path.expanduser("~"), "Documents", "ASaver")
DESCARGAS = os.path.join(CASA, "Descargas")
TEMPORAL = os.path.join(CASA, ".temporal")
CONFIG = os.path.join(CASA, "config.json")
ATAJO_GUARDAR = "ASaver Guardar"
ATAJOS = {"compartir": ATAJO_GUARDAR, "lark": "ASaver Lark"}  # destino → atajo que recibe el archivo
PAQUETES = "yt-dlp yt-dlp-ejs yt-dlp-apple-webkit-jsi mutagen certifi"
CALIDADES = {"max", "2160", "1440", "1080", "720", "480", "360"}
FORMATOS_AUDIO = {"mp3", "m4a", "opus", "flac", "wav", "original"}

DEFECTO = {
    # Opciones al compartir un enlace directamente con el atajo (sin pasar por la web)
    "tipo": "video",
    "calidad": "max",
    "compatible": True,      # MP4 H.264: se ve en Fotos y en cualquier app del iPhone
    "formato_audio": "m4a",
    "destino": "compartir",  # «compartir» o «lark»; la web lo cambia con la última opción elegida
    "dias_conservar": 3,     # días que se guarda la copia en a-Shell › ASaver › Descargas
    "base": "",              # dirección de la web (para buscar versiones nuevas de este archivo)
    "ultima_actualizacion": 0,
}


# --------------------------------------------------------------------------- #

def paso(texto: str) -> None:
    print("\n▸ " + texto, flush=True)


def cargar_config() -> dict:
    cfg = dict(DEFECTO)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def guardar_config(cfg: dict) -> None:
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except OSError:
        pass


def _pendientes() -> list | None:
    """Paquetes con una versión nueva en PyPI, comprobados a la vez (≈1 s).
    Devuelve None si no se ha podido comprobar (sin conexión, PyPI caído…)."""
    from concurrent.futures import ThreadPoolExecutor
    from importlib.metadata import PackageNotFoundError, version

    def uno(paquete: str):
        try:
            actual = version(paquete)
        except PackageNotFoundError:
            return paquete
        with urllib.request.urlopen(f"https://pypi.org/pypi/{paquete}/json", timeout=8) as r:
            ultima = json.load(r)["info"]["version"]
        return paquete if ultima != actual else None

    try:
        with ThreadPoolExecutor(max_workers=5) as ex:
            return [p for p in ex.map(uno, PAQUETES.split()) if p]
    except Exception:  # noqa: BLE001
        return None


def actualizar(cfg: dict, forzar: bool = False) -> bool:
    """Actualiza yt-dlp (y este archivo) como mucho una vez al día.
    Solo ejecuta pip (lo lento) si PyPI tiene versiones nuevas."""
    if os.environ.get("ASAVER_SIN_ACTUALIZAR"):
        return False
    if not forzar and time.time() - float(cfg.get("ultima_actualizacion") or 0) < 20 * 3600:
        return False
    pendientes = _pendientes()
    if pendientes is None:
        if not forzar:
            return False  # sin conexión con PyPI: se vuelve a intentar en la próxima descarga
        pendientes = PAQUETES.split()  # tras un fallo, que lo intente pip directamente
    if pendientes:
        paso("Actualizando el motor de descarga (" + ", ".join(pendientes) + ")…")
        os.system("pip install -U -q --disable-pip-version-check " + " ".join(pendientes))
    base = cfg.get("base") or ""
    if base:
        try:
            nuevo = urllib.request.urlopen(base + "ios/asaver_ios.py", timeout=20).read()
            with open(os.path.abspath(__file__), "rb") as f:
                actual = f.read()
            if b"ASaver para iPhone" in nuevo and nuevo != actual:
                tmp = os.path.abspath(__file__) + ".nuevo"
                with open(tmp, "wb") as f:
                    f.write(nuevo)
                os.replace(tmp, os.path.abspath(__file__))
                print("  ASaver actualizado: los cambios se aplican en la próxima descarga.")
        except Exception as e:  # noqa: BLE001
            print("  (No se pudo comprobar si hay una versión nueva de ASaver:", e, ")")
    cfg["ultima_actualizacion"] = time.time()
    guardar_config(cfg)
    _recargar_motor()
    return True


def _asegurar_sitio_usuario() -> None:
    """pip instala en la carpeta de usuario; si no existía al arrancar Python, la añade."""
    try:
        ruta = site.getusersitepackages()
        if os.path.isdir(ruta) and ruta not in sys.path:
            site.addsitedir(ruta)
    except Exception:  # noqa: BLE001
        pass


def _recargar_motor() -> None:
    """Olvida el yt-dlp ya cargado para usar el recién instalado."""
    _asegurar_sitio_usuario()
    for nombre in list(sys.modules):
        if nombre.startswith(("yt_dlp", "yt_dlp_plugins", "yt_dlp_ejs")):
            del sys.modules[nombre]
    importlib.invalidate_caches()


# --------------------------------------------------------------------------- #

def leer_entrada(arg: str, cfg: dict) -> dict:
    # Quita comillas sobrantes, también las curvas que pone el iPhone al escribir (‘ ’ “ ”)
    texto = urllib.parse.unquote((arg or "").strip().strip("'\"‘’“”")).strip().strip("'\"‘’“”").strip()
    p = {
        "url": "", "tipo": cfg["tipo"], "calidad": str(cfg["calidad"]),
        "compatible": bool(cfg["compatible"]), "formato_audio": cfg["formato_audio"],
        "destino": cfg.get("destino") if cfg.get("destino") in ATAJOS else "compartir",
        "destino_web": False, "lista": False, "prueba": False,
    }
    if texto.startswith("ASAVER1."):
        crudo = texto[len("ASAVER1."):]
        datos = json.loads(base64.urlsafe_b64decode(crudo + "=" * (-len(crudo) % 4)).decode("utf-8"))
        p.update({
            "url": str(datos.get("u") or ""),
            "tipo": "audio" if datos.get("t") == "audio" else "video",
            "calidad": str(datos.get("c") or p["calidad"]),
            "compatible": bool(datos.get("m", p["compatible"])),
            "formato_audio": str(datos.get("f") or p["formato_audio"]),
            "lista": bool(datos.get("l")),
            "prueba": bool(datos.get("prueba")),
        })
        if datos.get("d") in ATAJOS:
            p["destino"] = datos["d"]
            p["destino_web"] = True
        candidatos = datos.get("us") if isinstance(datos.get("us"), list) else [p["url"]]
    else:  # texto compartido: todos los enlaces que contenga, también varios seguidos
        candidatos = re.findall(r"https?://\S+", re.sub(r"(?<=\S)(?=https?://)", " ", texto))
    if p["prueba"]:
        return p
    urls = []
    for u in candidatos:
        u = str(u or "").strip().rstrip(").,;'\"»”’")
        if re.match(r"^https?://\S+$", u) and u not in urls:
            urls.append(u)
    p["urls"] = urls[:MAX_ENLACES]
    p["url"] = p["urls"][0] if p["urls"] else ""
    if not p["urls"]:
        raise ValueError("No he recibido ningún enlace. Usa la web de ASaver o comparte un enlace con el atajo «ASaver».")
    if p["calidad"] not in CALIDADES:
        p["calidad"] = "max"
    if p["formato_audio"] not in FORMATOS_AUDIO:
        p["formato_audio"] = "m4a"
    return p


def opciones(p: dict, carpeta: str) -> dict:
    o = {
        "windowsfilenames": True,
        "noplaylist": not p["lista"],
        "concurrent_fragment_downloads": 4,
        "progress_delta": 0.5,  # menos líneas de progreso: el terminal de a-Shell no frena la descarga
        "retries": 5,
        "fragment_retries": 10,
        "socket_timeout": 30,
        "outtmpl": os.path.join(
            carpeta,
            "%(playlist_index)03d - %(title).110B.%(ext)s" if p["lista"] else "%(title).120B.%(ext)s"),
    }
    pps: list[dict] = []
    if p["tipo"] == "audio":
        fmt = p["formato_audio"]
        o["format"] = "bestaudio/best"
        pps.append({"key": "FFmpegExtractAudio",
                    "preferredcodec": "best" if fmt == "original" else fmt,
                    "preferredquality": "0"})
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
        if fmt in {"mp3", "m4a"}:
            o["writethumbnail"] = True
            pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
            pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
    else:
        cal = p["calidad"]
        o["format"] = "bv*+ba/b" if cal == "max" else f"bv*[height<={cal}]+ba/b[height<={cal}]/bv*+ba/b"
        if p["compatible"]:
            # H.264 + AAC en MP4: se reproduce en el iPhone y se puede guardar en Fotos.
            o["format_sort"] = ["vcodec:h264", "res", "acodec:aac"]
            o["merge_output_format"] = "mp4"
        else:
            o["merge_output_format"] = "mp4/mkv"
        pps.append({"key": "FFmpegMetadata", "add_metadata": True})
    o["postprocessors"] = pps
    return o


def mensaje_error(e: BaseException) -> str:
    txt = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "").strip()
    bajo = txt.lower()
    if "unsupported url" in bajo:
        return "Esta página no es compatible o no contiene vídeo ni audio."
    if "drm" in bajo:
        return "Este contenido tiene protección DRM (Netflix, Spotify…) y no se puede descargar."
    if any(k in bajo for k in ("sign in", "login", "private", "cookies")):
        return "La plataforma exige iniciar sesión para este contenido (vídeo privado o con restricción de edad)."
    if any(k in bajo for k in ("unable to download webpage", "timed out", "name resolution",
                               "getaddrinfo", "connection", "network")):
        return "No hay conexión con la web. Comprueba que el iPhone tiene internet y vuelve a intentarlo."
    if "ffmpeg" in bajo:
        return "Falta ffmpeg. Asegúrate de usar a-Shell o a-Shell mini, que lo incluyen."
    return txt[:400] or "Error desconocido"


def _reintentable(e: BaseException) -> bool:
    bajo = str(e).lower()
    return not any(k in bajo for k in ("unsupported url", "drm", "private", "sign in", "login"))


def descargar(p: dict) -> str:
    import yt_dlp  # se importa aquí: así una actualización recién instalada se usa al momento

    trabajo = os.path.join(TEMPORAL, str(int(time.time() * 1000)))
    os.makedirs(trabajo, exist_ok=True)
    try:
        with yt_dlp.YoutubeDL(opciones(p, trabajo)) as ydl:
            info = ydl.extract_info(p["url"], download=True) or {}
        archivos = sorted(
            os.path.join(trabajo, f) for f in os.listdir(trabajo)
            if not f.endswith((".part", ".ytdl", ".jpg", ".webp", ".png")))
        if not archivos:
            raise RuntimeError("No se generó ningún archivo.")
        if len(archivos) == 1:
            origen = archivos[0]
        else:  # lista de reproducción: todo en un ZIP
            nombre_zip = re.sub(r'[\\/:*?"<>|]', "_", info.get("title") or "ASaver")[:110] + ".zip"
            origen = os.path.join(trabajo, nombre_zip)
            with zipfile.ZipFile(origen, "w", zipfile.ZIP_STORED) as z:
                for f in archivos:
                    z.write(f, os.path.basename(f))
        base, ext = os.path.splitext(os.path.basename(origen))
        base = base.lstrip(".") or "descarga"
        destino = os.path.join(DESCARGAS, base + ext)
        n = 2
        while os.path.exists(destino):
            destino = os.path.join(DESCARGAS, f"{base} ({n}){ext}")
            n += 1
        shutil.move(origen, destino)
        return os.path.basename(destino)
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)


def limpiar(cfg: dict) -> None:
    limite = time.time() - 86400 * float(cfg.get("dias_conservar") or 3)
    for carpeta in (DESCARGAS,):
        for f in os.listdir(carpeta):
            ruta = os.path.join(carpeta, f)
            try:
                if os.path.isfile(ruta) and os.path.getmtime(ruta) < limite:
                    os.remove(ruta)
            except OSError:
                pass
    shutil.rmtree(TEMPORAL, ignore_errors=True)


def abrir_guardar(nombre: str, atajo: str = ATAJO_GUARDAR) -> None:
    """Abre el atajo que recoge el archivo terminado («ASaver Guardar» o «ASaver Lark»)."""
    url = ("shortcuts://run-shortcut?name=" + urllib.parse.quote(atajo)
           + "&input=text&text=" + urllib.parse.quote(nombre, safe=""))
    if os.environ.get("ASAVER_SIN_ATAJOS"):  # pruebas fuera del iPhone
        print("ATAJO:", url)
        return
    os.system("open '" + url + "'")


def prueba() -> str:
    """Comprueba la instalación y deja un archivo de prueba para el atajo «ASaver Guardar»."""
    lineas = [f"ASaver para iPhone {VERSION}", time.strftime("%d/%m/%Y %H:%M"), ""]
    try:
        import yt_dlp
        lineas.append("✓ Motor yt-dlp " + yt_dlp.version.__version__)
        try:
            from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor
            lineas.append("✓ ffmpeg" if FFmpegPostProcessor().available else "✗ ffmpeg no encontrado")
        except Exception as e:  # noqa: BLE001
            lineas.append(f"? ffmpeg: {e}")
    except ImportError:
        lineas.append("✗ yt-dlp no está instalado: vuelve a pegar el comando de instalación")
    try:
        from importlib.metadata import version
        lineas.append("✓ Complemento de YouTube para iPhone " + version("yt-dlp-apple-webkit-jsi"))
    except Exception:  # noqa: BLE001
        lineas.append("✗ Falta el complemento de YouTube (yt-dlp-apple-webkit-jsi)")
    lineas += ["", "Si estás viendo este archivo en el menú Compartir, todo funciona. ¡Ya puedes descargar!"]
    nombre = "ASaver-prueba.txt"
    with open(os.path.join(DESCARGAS, nombre), "w", encoding="utf-8") as f:
        f.write("\n".join(lineas) + "\n")
    print("\n".join(lineas))
    return nombre


def main() -> int:
    _asegurar_sitio_usuario()
    os.makedirs(DESCARGAS, exist_ok=True)
    cfg = cargar_config()
    print(f"ASaver para iPhone {VERSION}")
    try:
        p = leer_entrada(sys.argv[1] if len(sys.argv) > 1 else "", cfg)
    except Exception as e:  # noqa: BLE001
        print("\n✖", e)
        return 1
    if p["destino_web"] and p["destino"] != cfg.get("destino"):
        # Lo que elijas en la web se usa también al compartir un enlace directamente con «ASaver»
        cfg["destino"] = p["destino"]
        guardar_config(cfg)

    if p["prueba"]:
        paso("Comprobando la instalación…")
        abrir_guardar(prueba())
        return 0

    actualizado = actualizar(cfg)
    try:
        import yt_dlp  # noqa: F401
        from importlib.metadata import version
        version("yt-dlp-apple-webkit-jsi")  # complemento de YouTube para iPhone
    except Exception:  # noqa: BLE001
        if not actualizado:
            actualizado = actualizar(cfg, forzar=True)
    limpiar(cfg)

    que = "el audio" if p["tipo"] == "audio" else "el vídeo"
    total = len(p["urls"])
    nombres, fallidos = [], []
    for i, url in enumerate(p["urls"], 1):  # varios enlaces: uno tras otro, con las mismas opciones
        q = dict(p, url=url)
        paso((f"[{i}/{total}] " if total > 1 else "") + f"Descargando {que} en la mejor calidad: {url}")
        try:
            nombres.append(descargar(q))
            continue
        except Exception as e:  # noqa: BLE001
            fallo = e
        if not actualizado and _reintentable(fallo):
            paso("Ha fallado. Actualizo el motor y lo intento otra vez…")
            actualizar(cfg, forzar=True)
            actualizado = True  # como mucho una vez por tanda
            try:
                nombres.append(descargar(q))
                continue
            except Exception as e2:  # noqa: BLE001
                fallo = e2
        print("\n✖ " + mensaje_error(fallo))
        if total == 1 and not type(fallo).__name__.endswith("DownloadError"):
            traceback.print_exc()
        fallidos.append(url)

    if not nombres:
        return 1
    if fallidos:
        paso(f"Descargados {len(nombres)} de {total}. Han fallado:")
        for url in fallidos:
            print("  · " + url)
        if not os.environ.get("ASAVER_SIN_ATAJOS"):
            print("  (Sigo en 5 segundos…)")
            time.sleep(5)  # tiempo para leer qué ha fallado antes de cambiar de app
    else:
        paso("¡Listo! " + (nombres[0] if len(nombres) == 1 else f"{len(nombres)} archivos"))
    entregar(nombres, p["destino"])
    return 0


def entregar(nombres: list, destino: str) -> None:
    """Pasa los archivos terminados (uno por línea) al atajo del destino."""
    para_lark = [n for n in nombres if not n.lower().endswith(".zip")] if destino == "lark" else []
    if para_lark:
        resto = [n for n in nombres if n not in para_lark]
        if resto:  # Lark Player no abre ZIP: las listas completas se quedan en Descargas
            print("  Las listas en ZIP se quedan en a-Shell › ASaver › Descargas: " + ", ".join(resto))
        print("  Abriendo el atajo «ASaver Lark» para abrirlo en Lark Player…")
        abrir_guardar("\n".join(para_lark), ATAJOS["lark"])
    else:
        print("  Abriendo el atajo «ASaver Guardar» para guardarlo o compartirlo…")
        abrir_guardar("\n".join(nombres))


if __name__ == "__main__":
    sys.exit(main())
